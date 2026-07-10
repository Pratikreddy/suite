"""One owned process for Suite jobs, outbox delivery, collectors, and broker intake."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Lock, Thread
from typing import Any, Callable, Mapping

from backend.collectors.providers import LocalJsonProvider
from backend.collectors.service import run_collector
from backend.db.connection import connect
from backend.jobs.repository import accept_broker_message, dispatch_outbox, submit_job
from backend.jobs.worker import BUILTIN_HANDLERS, JobContext, run_one
from backend.api_v2.read_cache import invalidate_calendar_days
from backend.search.cache import RedisClient

from .native_broker import (
    NativeBrokerError,
    NativeProducer,
    decode_message,
    group_snapshot,
)
from .probes import atomic_json, broker_probe, now_iso, postgres_probe


class ConsumerOwnershipError(RuntimeError):
    pass


@dataclass(frozen=True)
class CollectorSchedule:
    name: str
    lane: str
    provider: str
    configuration_key: str
    input_path: Path
    interval_seconds: int
    limit: int


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def _collector_schedules() -> tuple[CollectorSchedule, ...]:
    raw = os.environ.get("SUITE_RUNTIME_COLLECTORS_JSON", "[]")
    try:
        rows = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("SUITE_RUNTIME_COLLECTORS_JSON is invalid") from exc
    if not isinstance(rows, list):
        raise RuntimeError("SUITE_RUNTIME_COLLECTORS_JSON must be an array")
    schedules: list[CollectorSchedule] = []
    names: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("collector schedule must be an object")
        schedule = CollectorSchedule(
            name=str(row.get("name", "")),
            lane=str(row.get("lane", "")),
            provider=str(row.get("provider", "")),
            configuration_key=str(row.get("configuration_key", "")),
            input_path=Path(str(row.get("input_path", ""))).expanduser().resolve(),
            interval_seconds=int(row.get("interval_seconds", 0)),
            limit=int(row.get("limit", 0)),
        )
        if (
            not schedule.name
            or schedule.name in names
            or not schedule.input_path.is_file()
            or not 5 <= schedule.interval_seconds <= 86_400
            or not 1 <= schedule.limit <= 1_000
        ):
            raise RuntimeError(f"invalid collector schedule: {schedule.name!r}")
        names.add(schedule.name)
        schedules.append(schedule)
    return tuple(schedules)


def legacy_consumer_pids() -> tuple[int, ...]:
    """Report legacy/ad-hoc consumers without ever signalling them."""

    result = subprocess.run(
        ["ps", "-axo", "pid=,command="],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=3,
        check=False,
    )
    found: list[int] = []
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        pid_text, _, command = stripped.partition(" ")
        if not pid_text.isdigit() or int(pid_text) == os.getpid():
            continue
        normalized = " ".join(command.split())
        if (
            "backend/sync/action_consumer.py" in normalized
            or "backend.sync.action_consumer" in normalized
        ):
            found.append(int(pid_text))
    return tuple(sorted(set(found)))


def assert_group_unowned(
    *, bootstrap: str, group: str, client_id: str, environment: str
) -> None:
    if environment == "production":
        legacy = legacy_consumer_pids()
        if legacy:
            raise ConsumerOwnershipError(
                "legacy/ad-hoc action consumer is still running; stop it explicitly before cutover "
                f"(PIDs: {', '.join(str(pid) for pid in legacy)})"
            )
    snapshot = group_snapshot(bootstrap, group, client_id=f"{client_id}-preflight")
    if snapshot.members:
        members = ", ".join(member.client_id or "unknown" for member in snapshot.members)
        raise ConsumerOwnershipError(
            f"consumer group {group} already has {len(snapshot.members)} member(s): {members}"
        )


class Heartbeat:
    def __init__(self, path: Path, components: tuple[str, ...]) -> None:
        self.path = path
        self.lock = Lock()
        self.components: dict[str, dict[str, Any]] = {
            name: {"ready": False, "status": "starting"} for name in components
        }

    def update(self, component: str, payload: Mapping[str, Any]) -> None:
        with self.lock:
            self.components[component] = dict(payload)
            ready = all(bool(item.get("ready")) for item in self.components.values())
            atomic_json(
                self.path,
                {
                    "schema_version": "suite-orchestrator-heartbeat-v1",
                    "service": "orchestrator",
                    "pid": os.getpid(),
                    "observed_at": now_iso(),
                    "ready": ready,
                    "components": self.components,
                },
            )

    def stopped(self, errors: list[str]) -> None:
        with self.lock:
            atomic_json(
                self.path,
                {
                    "schema_version": "suite-orchestrator-heartbeat-v1",
                    "service": "orchestrator",
                    "pid": os.getpid(),
                    "observed_at": now_iso(),
                    "ready": False,
                    "status": "stopped",
                    "errors": errors,
                    "components": self.components,
                },
            )


def _collector_handler(
    schedules: Mapping[str, CollectorSchedule],
) -> Callable[[Mapping[str, Any], JobContext], Mapping[str, Any]]:
    def execute(payload: Mapping[str, Any], context: JobContext) -> Mapping[str, Any]:
        name = str(payload.get("name", ""))
        schedule = schedules.get(name)
        if schedule is None:
            raise ValueError(f"collector schedule is not allowlisted: {name!r}")
        context.raise_if_cancelled()
        digest = hashlib.sha256(schedule.input_path.read_bytes()).hexdigest()
        result = run_collector(
            context.connection,
            schedule.lane,
            LocalJsonProvider(
                schedule.input_path,
                provider_name=schedule.provider,
                configuration_key=schedule.configuration_key,
            ),
            idempotency_key=f"runtime:{schedule.name}:{digest[:48]}",
            limit=schedule.limit,
            observed_at=datetime.now(UTC),
        )
        return asdict(result)

    return execute


def _worker_loop(
    stop: Event, heartbeat: Heartbeat, poll_seconds: float, schedules: tuple[CollectorSchedule, ...]
) -> int:
    dsn = _required("SUITE_POSTGRES_DSN")
    topic = _required("SUITE_BROKER_TOPIC")
    worker_id = f"suite-orchestrator-worker-{os.getpid()}"
    handlers = dict(BUILTIN_HANDLERS)
    handlers["collector.execute"] = _collector_handler({item.name: item for item in schedules})
    while not stop.is_set():
        db_ready, db_detail = postgres_probe(dsn)
        result: dict[str, Any] = {"status": "database_unavailable"}
        error = ""
        if db_ready:
            connection = None
            try:
                connection = connect(dsn, connect_timeout=3)
                result = run_one(
                    connection,
                    handlers=handlers,
                    worker_id=worker_id,
                    lease_seconds=30,
                    topic=topic,
                )
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:1000]
            finally:
                if connection is not None:
                    try:
                        connection.rollback()
                    except Exception:
                        pass
                    connection.close()
        heartbeat.update(
            "job_worker",
            {
                "ready": db_ready,
                "database": db_detail,
                "last_result": result,
                "last_error": error,
            },
        )
        stop.wait(poll_seconds)
    return 0


def _outbox_loop(stop: Event, heartbeat: Heartbeat, poll_seconds: float) -> int:
    dsn = _required("SUITE_POSTGRES_DSN")
    bootstrap = _required("SUITE_BROKER_BOOTSTRAP")
    producer = NativeProducer(
        bootstrap,
        client_id=_required("SUITE_BROKER_CLIENT_ID") + "-producer",
        timeout_seconds=5,
    )
    try:
        while not stop.is_set():
            db_ready, db_detail = postgres_probe(dsn)
            broker_ready, broker_detail = broker_probe(bootstrap)
            result: dict[str, Any] = {"status": "database_unavailable"}
            error = ""
            if db_ready:
                connection = None
                try:
                    connection = connect(dsn, connect_timeout=3)
                    result = dispatch_outbox(connection, producer, limit=100, retry_base_ms=1000)
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"[:1000]
                finally:
                    if connection is not None:
                        try:
                            connection.rollback()
                        except Exception:
                            pass
                        connection.close()
            heartbeat.update(
                "outbox",
                {
                    "ready": db_ready and broker_ready,
                    "database": db_detail,
                    "broker": broker_detail,
                    "last_result": result,
                    "last_error": error,
                },
            )
            stop.wait(poll_seconds)
    finally:
        producer.close()
    return 0


def _scheduler_loop(
    stop: Event, heartbeat: Heartbeat, schedules: tuple[CollectorSchedule, ...]
) -> int:
    if not schedules:
        heartbeat.update(
            "collector_scheduler",
            {"ready": True, "status": "idle", "configured": 0, "last_error": ""},
        )
        stop.wait()
        return 0
    dsn = _required("SUITE_POSTGRES_DSN")
    topic = _required("SUITE_BROKER_TOPIC")
    due = {item.name: 0.0 for item in schedules}
    last_error = ""
    submitted = 0
    while not stop.is_set():
        now = time.time()
        db_ready, db_detail = postgres_probe(dsn)
        if db_ready:
            for schedule in schedules:
                if now < due[schedule.name]:
                    continue
                bucket = int(now // schedule.interval_seconds)
                connection = None
                try:
                    connection = connect(dsn, connect_timeout=3)
                    _job, created = submit_job(
                        connection,
                        {
                            "idempotency_key": f"runtime:collector:{schedule.name}:{bucket}",
                            "job_type": "collector.execute",
                            "lane": schedule.lane,
                            "lock_scope": f"collector:{schedule.name}",
                            "payload": {"name": schedule.name, "scheduled_bucket": bucket},
                            "timeout_seconds": 3600,
                        },
                        topic=topic,
                    )
                    submitted += int(created)
                    last_error = ""
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"[:1000]
                finally:
                    if connection is not None:
                        try:
                            connection.rollback()
                        except Exception:
                            pass
                        connection.close()
                due[schedule.name] = (bucket + 1) * schedule.interval_seconds
        heartbeat.update(
            "collector_scheduler",
            {
                "ready": db_ready,
                "database": db_detail,
                "configured": len(schedules),
                "submitted": submitted,
                "last_error": last_error,
            },
        )
        stop.wait(0.5)
    return 0


def _consumer_loop(stop: Event, heartbeat: Heartbeat) -> int:
    try:
        from confluent_kafka import Consumer, KafkaError
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("confluent-kafka is required") from exc
    environment = _required("SUITE_ENV")
    bootstrap = _required("SUITE_BROKER_BOOTSTRAP")
    topic = _required("SUITE_BROKER_TOPIC")
    group = _required("SUITE_BROKER_GROUP")
    client_id = _required("SUITE_BROKER_CLIENT_ID") + f"-consumer-pid-{os.getpid()}"
    dsn = _required("SUITE_POSTGRES_DSN")
    redis_client = RedisClient(
        host=_required("SUITE_REDIS_HOST"),
        port=int(os.environ.get("SUITE_REDIS_PORT", "6379")),
        password=os.environ.get("SUITE_REDIS_PASSWORD", ""),
        timeout_seconds=0.5,
    )
    assert_group_unowned(
        bootstrap=bootstrap,
        group=group,
        client_id=client_id,
        environment=environment,
    )
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": group,
            "client.id": client_id,
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "auto.offset.reset": "earliest",
            "isolation.level": "read_committed",
            "partition.assignment.strategy": "cooperative-sticky",
            "session.timeout.ms": 10_000,
            "max.poll.interval.ms": 60_000,
        }
    )
    processed = 0
    duplicates = 0
    last_error = ""
    last_calendar_invalidation: dict[str, Any] = {"status": "not_needed", "keys": 0}
    next_ownership_check = 0.0
    duplicate_since = 0.0
    consumer.subscribe([topic])
    try:
        while not stop.is_set():
            message = consumer.poll(0.5)
            if message is not None and message.error():
                if message.error().code() != KafkaError._PARTITION_EOF:
                    last_error = str(message.error())[:1000]
            elif message is not None:
                connection = None
                try:
                    envelope = decode_message(message.value())
                    connection = connect(dsn, connect_timeout=3)
                    inserted = accept_broker_message(
                        connection,
                        envelope=envelope,
                        topic=message.topic(),
                        consumer_group=group,
                        partition=message.partition(),
                        offset=message.offset(),
                    )
                    if inserted and str(envelope.get("event_type") or "") == "job.succeeded":
                        payload = envelope.get("payload")
                        result = payload.get("result") if isinstance(payload, Mapping) else None
                        father_ids = result.get("father_ids") if isinstance(result, Mapping) else None
                        last_calendar_invalidation = invalidate_calendar_days(
                            redis_client,
                            connection,
                            father_ids if isinstance(father_ids, (list, tuple)) else (),
                        )
                    consumer.commit(message=message, asynchronous=False)
                    processed += int(inserted)
                    duplicates += int(not inserted)
                    last_error = ""
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"[:1000]
                    stop.wait(0.25)
                finally:
                    if connection is not None:
                        try:
                            connection.rollback()
                        except Exception:
                            pass
                        connection.close()

            now = time.monotonic()
            if now < next_ownership_check:
                continue
            next_ownership_check = now + 2
            try:
                if environment == "production" and legacy_consumer_pids():
                    raise ConsumerOwnershipError(
                        "a legacy/ad-hoc consumer appeared after cutover"
                    )
                snapshot = group_snapshot(bootstrap, group, client_id=client_id)
                member_ids = [member.client_id for member in snapshot.members]
                foreign = [member for member in snapshot.members if member.client_id != client_id]
                sole = len(snapshot.members) == 1 and not foreign
                if foreign:
                    raise ConsumerOwnershipError(
                        f"sole consumer contract violated: members={member_ids}"
                    )
                if len(snapshot.members) > 1:
                    duplicate_since = duplicate_since or now
                    if now - duplicate_since > 20:
                        raise ConsumerOwnershipError(
                            f"same process remained duplicated after rebalance grace: members={member_ids}"
                        )
                else:
                    duplicate_since = 0.0
                heartbeat.update(
                    "broker_consumer",
                    {
                        "ready": sole,
                        "group": group,
                        "topic": topic,
                        "client_id": client_id,
                        "group_state": snapshot.state,
                        "member_count": len(snapshot.members),
                        "processed": processed,
                        "duplicates": duplicates,
                        "calendar_cache": last_calendar_invalidation,
                        "last_error": last_error,
                        "ownership_state": "sole" if sole else "rebalance_grace",
                    },
                )
            except ConsumerOwnershipError:
                raise
            except NativeBrokerError as exc:
                last_error = str(exc)[:1000]
                heartbeat.update(
                    "broker_consumer",
                    {
                        "ready": False,
                        "status": "broker_unavailable",
                        "group": group,
                        "topic": topic,
                        "processed": processed,
                        "duplicates": duplicates,
                        "last_error": last_error,
                    },
                )
    finally:
        consumer.close()
    return 0


def _guarded_thread(
    name: str,
    target: Callable[[], int],
    stop: Event,
    errors: SimpleQueue[str],
) -> None:
    try:
        code = target()
        if code and not stop.is_set():
            raise RuntimeError(f"{name} exited with code {code}")
        if not stop.is_set():
            raise RuntimeError(f"{name} exited unexpectedly")
    except Exception as exc:
        errors.put(f"{name}: {type(exc).__name__}: {exc}"[:1500])
        stop.set()


def main() -> int:
    poll_seconds = float(os.environ.get("SUITE_JOB_POLL_SECONDS", "1"))
    outbox_seconds = float(os.environ.get("SUITE_OUTBOX_POLL_SECONDS", "1"))
    heartbeat_dir = Path(_required("SUITE_HEARTBEAT_DIR")).resolve()
    schedules = _collector_schedules()
    assert_group_unowned(
        bootstrap=_required("SUITE_BROKER_BOOTSTRAP"),
        group=_required("SUITE_BROKER_GROUP"),
        client_id=_required("SUITE_BROKER_CLIENT_ID") + f"-consumer-pid-{os.getpid()}",
        environment=_required("SUITE_ENV"),
    )
    components = (
        "job_worker",
        "outbox",
        "broker_consumer",
        "collector_scheduler",
    )
    heartbeat = Heartbeat(heartbeat_dir / "orchestrator.json", components)
    stop = Event()
    errors: SimpleQueue[str] = SimpleQueue()
    requested_stop = Event()

    def request_stop(*_args: object) -> None:
        requested_stop.set()
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    targets: tuple[tuple[str, Callable[[], int]], ...] = (
        ("broker_consumer", lambda: _consumer_loop(stop, heartbeat)),
        ("outbox", lambda: _outbox_loop(stop, heartbeat, outbox_seconds)),
        ("job_worker", lambda: _worker_loop(stop, heartbeat, poll_seconds, schedules)),
        ("collector_scheduler", lambda: _scheduler_loop(stop, heartbeat, schedules)),
    )
    threads = [
        Thread(
            target=_guarded_thread,
            args=(name, target, stop, errors),
            name=f"suite-{name}",
            daemon=False,
        )
        for name, target in targets
    ]
    for thread in threads:
        thread.start()
    while not stop.wait(0.25):
        if any(not thread.is_alive() for thread in threads):
            errors.put("orchestrator component thread stopped without shutdown")
            stop.set()
    for thread in threads:
        thread.join(timeout=15)
    failures: list[str] = []
    while not errors.empty():
        failures.append(errors.get())
    hanging = [thread.name for thread in threads if thread.is_alive()]
    if hanging:
        failures.append(f"threads did not stop: {', '.join(hanging)}")
    heartbeat.stopped(failures)
    if failures and not requested_stop.is_set():
        for error in failures:
            print(error, flush=True)
        return 3
    return 0 if not hanging else 3


if __name__ == "__main__":
    raise SystemExit(main())
