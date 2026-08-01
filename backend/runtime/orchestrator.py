"""One owned process for Suite jobs, outbox delivery, collectors, and broker intake."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import time
from types import SimpleNamespace
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from decimal import Decimal
from queue import SimpleQueue
from threading import Event, Lock, Thread
from typing import Any, Callable, Mapping
from uuid import UUID

from backend.collectors.providers import LocalJsonProvider
from backend.collectors.service import run_collector
from backend.aichats.importer import run_historical_import
from backend.x.jobs import (
    backfill_latest_media as backfill_x_media,
    cleanup_unrelated_comment_media as cleanup_x_unrelated_comment_media,
    collect_fresh as collect_x_fresh,
    recapture_recent as recapture_recent_x,
)
from backend.meetings.jobs import extract as extract_meeting
from backend.meetings.paid import run_paid_transcription
from backend.finances.jobs import extract_document as extract_finance_document
from backend.db.connection import connect
from backend.jobs.repository import accept_broker_message, dispatch_outbox, submit_job
from backend.jobs.worker import BUILTIN_HANDLERS, JobContext, run_one
from backend.api_v2.read_cache import invalidate_aichat_reads, invalidate_calendar_days, invalidate_father_browse_reads, invalidate_meeting_reads, invalidate_x_reads, invalidate_read_namespace
from backend.website_events.jobs import pull as pull_website_events
from backend.communications.jobs import sync as sync_communications
from backend.children.communications import matrix_rag_bot
from backend.gmail.jobs import import_local as import_local_gmail
from backend.annotations.jobs import run as run_annotation
from backend.annotations.campaigns import run as run_annotation_campaign
from backend.annotations.quotes import run as run_annotation_quote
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


def _enabled(name: str, default: bool = False) -> bool:
    value = os.environ.get(name, "1" if default else "0").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _whis_args() -> SimpleNamespace:
    return SimpleNamespace(
        homeserver="",
        username="",
        password="",
        k=max(1, min(int(os.environ.get("SUITE_MATRIX_WHIS_RAG_RESULTS", "3")), 8)),
        kind=os.environ.get("SUITE_MATRIX_WHIS_RAG_KIND", "tweet").strip(),
        name="Whis",
        limit=max(1, min(int(os.environ.get("SUITE_MATRIX_WHIS_SYNC_LIMIT", "20")), 100)),
        offline=False,
        send=True,
        update_state=True,
        own_user_id="",
        reply_mode=os.environ.get("MATRIX_WHIS_RAG_REPLY_MODE", "plain").strip() or "plain",
        room_id=[],
        address_keyword=[],
        start_from_now=False,
        debounce_seconds=max(
            0.0,
            float(os.environ.get("MATRIX_WHIS_RAG_DEBOUNCE_SECONDS", "8")),
        ),
    )


def _whis_reply_event_ids(result: Mapping[str, Any]) -> tuple[str, ...]:
    found: set[str] = set()
    for reply in result.get("replies") or []:
        if not isinstance(reply, Mapping):
            continue
        event_id = str(reply.get("event_id") or "").strip()
        if event_id:
            found.add(event_id)
        for item in reply.get("trigger_event_ids") or []:
            value = str(item or "").strip()
            if value:
                found.add(value)
    return tuple(sorted(found))


def _queue_whis_sync(result: Mapping[str, Any]) -> tuple[str, bool]:
    event_ids = _whis_reply_event_ids(result)
    if not event_ids:
        return "", False
    digest = hashlib.sha256("\n".join(event_ids).encode("utf-8")).hexdigest()[:32]
    connection = None
    try:
        connection = connect(_required("SUITE_POSTGRES_DSN"), connect_timeout=3)
        job, created = submit_job(
            connection,
            {
                "idempotency_key": f"runtime:whis-sync:{digest}",
                "job_type": "communications.sync",
                "lane": "whis",
                "lock_scope": "lane:whis:sync",
                "payload": {"limit": 500},
                "priority": 50,
                "timeout_seconds": 1200,
            },
            topic=_required("SUITE_BROKER_TOPIC"),
        )
        return str(job.get("job_id") or ""), created
    finally:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
            connection.close()


def _whis_loop(stop: Event, heartbeat: "Heartbeat", poll_seconds: float) -> int:
    if not _enabled("SUITE_MATRIX_WHIS_ENABLED"):
        heartbeat.update(
            "whis_responder",
            {"ready": True, "status": "unconfigured", "send_enabled": False},
        )
        stop.wait()
        return 0
    args = _whis_args()
    replies_sent = 0
    sync_jobs = 0
    consecutive_errors = 0
    while not stop.is_set():
        try:
            result = matrix_rag_bot.reply_once(args)
            reply_count = int(result.get("reply_count") or 0)
            job_id, created = _queue_whis_sync(result) if reply_count else ("", False)
            replies_sent += reply_count
            sync_jobs += int(created)
            consecutive_errors = 0
            heartbeat.update(
                "whis_responder",
                {
                    "ready": True,
                    "status": "listening",
                    "send_enabled": True,
                    "reply_count": reply_count,
                    "replies_sent": replies_sent,
                    "sync_jobs": sync_jobs,
                    "last_sync_job_id": job_id,
                    "last_error": "",
                },
            )
        except Exception as exc:
            consecutive_errors += 1
            root = str(Path(os.environ.get("SUITE_ROOT") or ".").resolve())
            error = f"{type(exc).__name__}: {exc}".replace(root, "<suite>")[:600]
            heartbeat.update(
                "whis_responder",
                {
                    "ready": False,
                    "status": "retrying",
                    "send_enabled": True,
                    "replies_sent": replies_sent,
                    "sync_jobs": sync_jobs,
                    "consecutive_errors": consecutive_errors,
                    "last_error": error,
                },
            )
        stop.wait(max(1.0, poll_seconds))
    return 0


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


def _annotation_read_namespaces(result: Mapping[str, Any]) -> tuple[str, ...]:
    """Return only the Annotation cache lanes changed by one completed job."""

    namespaces: list[str] = []
    father_ids = result.get("father_ids")
    if isinstance(father_ids, (list, tuple)) and father_ids:
        namespaces.append("annotations.dynamic")
    if result.get("cache_namespace") == "annotations":
        namespaces.append("annotations.dynamic")
        lane = str(result.get("lane") or "").strip().lower()
        if lane:
            # Keep this exactly aligned with routes/annotations.py.  The old
            # annotations.versions.<lane> value did not match the v2 cache key,
            # leaving the finished-row viewer stale for up to five minutes.
            namespaces.extend(
                (
                    f"annotations.versions.v2.{lane}",
                    f"annotations.estimate.{lane}",
                    "wallet.openrouter",
                )
            )
    return tuple(dict.fromkeys(namespaces))


def _invalidate_job_result_reads(
    redis_client: RedisClient | None,
    connection: Any,
    result: Mapping[str, Any],
) -> dict[str, Any]:
    """Invalidate only reads affected by one durable PostgreSQL job result.

    The worker calls this immediately after committing a successful job so the
    UI cannot win a race against the Kafka receipt.  The sole Kafka consumer
    calls it again when it receives ``job.succeeded``; that replay is the
    durable repair path if Redis or the consumer was temporarily unavailable.
    """

    father_ids = result.get("father_ids")
    normalized_fathers = father_ids if isinstance(father_ids, (list, tuple)) else ()
    report: dict[str, Any] = {
        "calendar": invalidate_calendar_days(redis_client, connection, normalized_fathers),
        "annotation_namespaces": {},
    }
    for namespace in _annotation_read_namespaces(result):
        report["annotation_namespaces"][namespace] = invalidate_read_namespace(
            redis_client, namespace
        )
    cache_namespace = str(result.get("cache_namespace") or "")
    if cache_namespace == "aichats":
        report["aichats"] = invalidate_aichat_reads(redis_client)
    if cache_namespace == "meetings":
        report["meetings"] = invalidate_meeting_reads(redis_client)
    if cache_namespace == "x":
        report["father"] = invalidate_father_browse_reads(redis_client)
        report["x"] = invalidate_x_reads(redis_client)
    if cache_namespace == "website_events":
        report["father"] = invalidate_father_browse_reads(redis_client)
        report["website_events"] = invalidate_read_namespace(
            redis_client, "website_events.overview"
        )
    if cache_namespace == "communications":
        report["father"] = invalidate_father_browse_reads(redis_client)
        report["communications"] = invalidate_read_namespace(
            redis_client, "communications.overview"
        )
    if cache_namespace.startswith("tool_page:"):
        report["father"] = invalidate_father_browse_reads(redis_client)
        report["tool_page"] = invalidate_read_namespace(redis_client, "tool_page")
    return report


def _worker_loop(
    stop: Event,
    heartbeat: Heartbeat,
    poll_seconds: float,
    schedules: tuple[CollectorSchedule, ...],
    worker_slot: int = 1,
) -> int:
    dsn = _required("SUITE_POSTGRES_DSN")
    topic = _required("SUITE_BROKER_TOPIC")
    redis_client = RedisClient(
        host=_required("SUITE_REDIS_HOST"),
        port=int(os.environ.get("SUITE_REDIS_PORT", "6379")),
        password=os.environ.get("SUITE_REDIS_PASSWORD", ""),
        timeout_seconds=0.5,
    )
    # These are database workers inside the one owned orchestrator process.
    # They are not extra Kafka consumers. A slow local import must not hold up
    # independent X, Website Events, or Meeting jobs behind it.
    worker_id = f"suite-orchestrator-worker-{os.getpid()}-{max(1, worker_slot)}"
    handlers = dict(BUILTIN_HANDLERS)
    handlers["collector.execute"] = _collector_handler({item.name: item for item in schedules})
    handlers["aichat.historical_import"] = (
        lambda payload, context: run_historical_import(
            context.connection, str(payload.get("source_label") or ""), context
        )
    )
    handlers["x.collect_fresh"] = (
        lambda payload, context: collect_x_fresh(context.connection, payload, context)
    )
    handlers["x.media_backfill"] = (
        lambda payload, context: backfill_x_media(context.connection, payload, context)
    )
    handlers["x.recapture_recent"] = (
        lambda payload, context: recapture_recent_x(context.connection, payload, context)
    )
    handlers["x.comment_media_cleanup"] = (
        lambda payload, context: cleanup_x_unrelated_comment_media(context.connection, payload, context)
    )
    handlers["meeting.extract"] = extract_meeting
    handlers["finance.extract_document"] = extract_finance_document
    handlers["website_events.pull"] = pull_website_events
    handlers["communications.sync"] = sync_communications
    handlers["gmail.import_local"] = import_local_gmail
    handlers["annotation.run"] = lambda payload, context: run_annotation(context.connection, payload, context)
    handlers["annotation.quote"] = lambda payload, context: run_annotation_quote(context.connection, payload, context)
    handlers["annotation.campaign"] = lambda payload, context: run_annotation_campaign(context.connection, payload, context)
    handlers["meeting.paid_transcription"] = (
        lambda payload, context: run_paid_transcription(
            context.connection,
            root=Path(_required("SUITE_ROOT")).resolve(),
            meeting_id=UUID(str(payload.get("meeting_id") or "")),
            provider_model_id=str(payload.get("provider_model_id") or ""),
            max_cost_usd=Decimal(os.environ.get("SUITE_MEETING_PAID_MAX_USD", "0.50")),
        )
    )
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
                    # Imports can spend longer than thirty seconds parsing one large
                    # local export before they have a database row to write.  The
                    # handler heartbeats while parsing; this wider lease prevents a
                    # healthy import being reclaimed between those heartbeats.
                    lease_seconds=3600,
                    topic=topic,
                    require_broker_receipt=True,
                )
                job = result.get("job") if isinstance(result, Mapping) else None
                job_result = job.get("result") if isinstance(job, Mapping) else None
                if result.get("status") == "succeeded" and isinstance(job_result, Mapping):
                    try:
                        result["cache_invalidation"] = _invalidate_job_result_reads(
                            redis_client, connection, job_result
                        )
                    except Exception as exc:
                        # The PostgreSQL job is already durable.  Cache repair is
                        # retried by the Kafka job.succeeded receipt, so never
                        # rewrite a successful job as failed here.
                        result["cache_invalidation"] = {
                            "status": "deferred_to_kafka",
                            "error": f"{type(exc).__name__}: {exc}"[:400],
                        }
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
            # Admin/group probes can briefly stall while Redpanda recovers.
            # Workers execute jobs on separate threads, so a wider poll guard
            # prevents librdkafka from aborting the sole consumer during a
            # temporary broker pause without slowing any annotation call.
            "max.poll.interval.ms": 900_000,
        }
    )
    processed = 0
    duplicates = 0
    last_error = ""
    last_calendar_invalidation: dict[str, Any] = {"status": "not_needed", "keys": 0}
    last_aichat_invalidation: dict[str, Any] = {"status": "not_needed", "keys": 0}
    last_meeting_invalidation: dict[str, Any] = {"status": "not_needed", "keys": 0}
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
                        if isinstance(result, Mapping):
                            invalidation = _invalidate_job_result_reads(
                                redis_client, connection, result
                            )
                            last_calendar_invalidation = dict(
                                invalidation.get("calendar") or last_calendar_invalidation
                            )
                            last_aichat_invalidation = dict(
                                invalidation.get("aichats") or last_aichat_invalidation
                            )
                            last_meeting_invalidation = dict(
                                invalidation.get("meetings") or last_meeting_invalidation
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
                        "aichat_cache": last_aichat_invalidation,
                        "meeting_cache": last_meeting_invalidation,
                        # A successful ownership check proves the broker is
                        # reachable again. Do not keep displaying a stale
                        # downtime error after recovery.
                        "last_error": "",
                        "ownership_state": "sole" if sole else "rebalance_grace",
                    },
                )
                last_error = ""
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
    whis_seconds = float(os.environ.get("SUITE_MATRIX_WHIS_POLL_SECONDS", "3"))
    try:
        job_worker_count = max(1, min(int(os.environ.get("SUITE_JOB_WORKERS", "3")), 4))
    except ValueError as exc:
        raise RuntimeError("SUITE_JOB_WORKERS must be a whole number from 1 to 4") from exc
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
        "whis_responder",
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
    targets: list[tuple[str, Callable[[], int]]] = [
        ("broker_consumer", lambda: _consumer_loop(stop, heartbeat)),
        ("outbox", lambda: _outbox_loop(stop, heartbeat, outbox_seconds)),
        ("collector_scheduler", lambda: _scheduler_loop(stop, heartbeat, schedules)),
        ("whis_responder", lambda: _whis_loop(stop, heartbeat, whis_seconds)),
    ]
    targets.extend(
        (
            f"job_worker_{slot}",
            lambda slot=slot: _worker_loop(stop, heartbeat, poll_seconds, schedules, worker_slot=slot),
        )
        for slot in range(1, job_worker_count + 1)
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
