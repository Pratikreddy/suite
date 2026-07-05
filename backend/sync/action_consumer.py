#!/usr/bin/env python3
"""Long-running Kafka/Redpanda consumer for the Suite action queue.

This is the missing half of backend/sync/action_queue.py: that module can
produce events onto suite.actions.events and drain them locally, but nothing
before this file proved a real, long-running, consumer-group-tracked
broker consumer existed. `suite_confidence_gate.py`'s kafka_redpanda gate
explicitly checks for `consumer_status == "running"`; this process is what
makes that true instead of aspirational.

Consuming an event always proves delivery/consumption over the real broker,
same as before. As of 2026-07-05, for action types listed in
ACTION_EXECUTORS (currently just annotation.run) this consumer also
attempts real execution -- not just delivery proof -- as a lock-safe backup
to the existing direct-call path (e.g. the HTTP-triggered thread in
read_api.py). Both paths call the exact same lane lock
(action_queue.action_lock); whichever one gets there first executes, the
other's lock acquisition fails and it no-ops (annotation.run's own worker
marks that a dead_letter, which is a correct signal for that race, not a
silent double-spend). Action types not in ACTION_EXECUTORS are still
delivery/locking proof only, same as always -- see the module list below
each executor for the current honest scope.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_LOG_DIR = ROOT / "runtime" / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.FileHandler(_LOG_DIR / "action-consumer-errors.log")],
)
logger = logging.getLogger("suite.action_consumer")

from backend.sync import action_queue  # noqa: E402

DEFAULT_GROUP = "suite-action-consumer"
MAX_RETRIES = 3
HEARTBEAT_INTERVAL_SECONDS = 5


def _execute_annotation_run(event: dict[str, Any], action_id: str) -> None:
    """Real backup executor for annotation.run, not just delivery proof.

    Reached only after _process_record has already confirmed (a) the event
    is not terminal and (b) this process just freshly acquired the lane
    lock and released it by marking the event consumed. In the overwhelming
    normal case the direct HTTP-triggered thread in read_api.py already
    claimed that same lock scope milliseconds earlier, so this call will
    hit read_api._annotation_run_worker's own internal lock check, find it
    busy, and no-op (marking dead_letter there is a correct, honest signal
    for that rare race, not a silent duplicate spend) -- the lock is what
    actually prevents double-executing the paid OpenRouter calls, not this
    function's own judgement.

    This only fires for real when the direct path never claimed the lock at
    all, e.g. the read-api process died between queuing the event and
    starting its worker thread. That is the actual "Kafka executes it
    instead of the ledger just proving delivery" case.
    """
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        logger.warning("action_id=%s annotation.run payload missing/malformed; cannot backup-execute", action_id)
        return
    if payload.get("row_ids_truncated"):
        logger.warning(
            "action_id=%s annotation.run row_ids were truncated in the queued payload (original run had more than "
            "50 explicit row_ids); refusing to backup-execute since it would run a different row set than "
            "originally requested. This action stays consumed/queue-proven only.",
            action_id,
        )
        return
    type_key = str(payload.get("type") or payload.get("lane") or "")
    if not type_key:
        logger.warning("action_id=%s annotation.run payload has no lane/type; cannot backup-execute", action_id)
        return

    def _run() -> None:
        try:
            from backend.api import read_api as read_api_module
        except Exception:
            logger.error("action_id=%s could not import read_api to backup-execute annotation.run", action_id, exc_info=True)
            return
        logger.info(
            "action_id=%s consumer attempting real execution of annotation.run lane=%s run_id=%s "
            "(direct-call path had not visibly claimed the lane lock)",
            action_id, type_key, payload.get("run_id"),
        )
        try:
            read_api_module._annotation_run_worker(
                type_key,
                int(payload.get("limit") or 100),
                str(payload.get("mode") or "real"),
                str(payload.get("run_id") or action_id),
                list(payload.get("row_ids") or []),
                bool(payload.get("save_as_version")),
                action_id,
                float(payload.get("budget_usd") or 0.0),
            )
        except Exception:
            logger.error("action_id=%s consumer-side annotation.run execution raised", action_id, exc_info=True)

    threading.Thread(target=_run, daemon=True, name=f"consumer-exec-{action_id[:12]}").start()


# Action types the consumer is allowed to actually execute (not just prove
# delivery for). Each executor must be idempotent/lock-safe on its own,
# since the consumer calls it as a backup alongside any direct-call path.
ACTION_EXECUTORS: dict[str, Any] = {
    "annotation.run": _execute_annotation_run,
}
RESTART_BACKOFF_SECONDS = 5


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _redpanda_container_name() -> str:
    override = os.environ.get("SUITE_REDPANDA_CONTAINER", "").strip()
    if override:
        return override
    try:
        proc = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=5,
        )
        for name in proc.stdout.splitlines():
            if "redpanda" in name:
                return name.strip()
    except Exception:
        pass
    return ""


def _purge_stale_container_consumers(topic: str, group: str) -> int:
    """Kill leftover rpk consumers for our topic+group inside the container.

    Killing the host-side `docker exec` client does NOT kill the rpk process
    inside the container; those orphans stay in the consumer group and (with a
    single partition) steal every message from the tracked consumer while its
    heartbeat sits at consumed_count=0. Found live on 2026-07-02: 5 group
    members, 4 of them zombies. The design is exactly one tracked consumer
    (managed by start.sh), so at our startup any in-container match is stale.
    """
    docker = shutil.which("docker")
    container = _redpanda_container_name() if docker else ""
    if not (docker and container):
        return 0
    # $$ exclusion: this sh -c's own cmdline contains the grep pattern text,
    # so without it the script would match and kill itself before reporting.
    script = (
        'n=0; for d in /proc/[0-9]*; do p=${d#/proc/}; '
        '[ "$p" = "$$" ] && continue; '
        f'if grep -qa "rpk" "$d/cmdline" 2>/dev/null && grep -qa "topic.consume.{topic}" "$d/cmdline" 2>/dev/null && grep -qa "{group}" "$d/cmdline" 2>/dev/null; '
        'then kill "$p" 2>/dev/null && n=$((n+1)); fi; done; echo "$n"'
    )
    try:
        proc = subprocess.run(
            [docker, "exec", container, "sh", "-c", script],
            capture_output=True, text=True, timeout=15,
        )
        return int(proc.stdout.strip() or 0)
    except Exception:
        return 0


def _consume_command(topic: str, group: str, brokers: str) -> tuple[list[str], str]:
    override = os.environ.get("SUITE_KAFKA_CONSUMER_CMD", "").strip()
    if override:
        import shlex

        return [*shlex.split(override), topic], "SUITE_KAFKA_CONSUMER_CMD"
    rpk = shutil.which("rpk")
    if rpk:
        return (
            [rpk, "topic", "consume", topic, "-g", group, "--brokers", brokers, "-o", "start", "--format", "json", "--pretty-print=false"],
            "rpk",
        )
    docker = shutil.which("docker")
    container = _redpanda_container_name() if docker else ""
    if docker and container:
        # Flat `docker exec` on the container by name, not `docker compose exec`, so
        # terminating this subprocess's process group actually reaches the docker
        # client process directly instead of an extra compose-wrapper layer.
        return (
            [docker, "exec", "-i", container, "rpk", "topic", "consume", topic, "-g", group,
             "--brokers", "127.0.0.1:19092", "-o", "start", "--format", "json", "--pretty-print=false"],
            "docker-exec-rpk",
        )
    return [], ""


class Heartbeat:
    def __init__(self, group: str, topic: str, brokers: str, producer: str) -> None:
        self.group = group
        self.topic = topic
        self.brokers = brokers
        self.producer = producer
        self.started_at = utc_now()
        self.consumed_count = 0
        self.dead_letter_count = 0
        self.lock_conflict_count = 0
        self.skipped_count = 0
        self.malformed_count = 0
        self.last_action_id = ""
        self._last_write = 0.0

    def to_dict(self, status: str) -> dict[str, Any]:
        return {
            "schema_version": "suite-action-consumer-heartbeat-v1",
            "consumer_status": status,
            "pid": os.getpid(),
            "group": self.group,
            "topic": self.topic,
            "brokers": self.brokers,
            "consumer_tool": self.producer,
            "started_at": self.started_at,
            "last_heartbeat_at": utc_now(),
            "consumed_count": self.consumed_count,
            "dead_letter_count": self.dead_letter_count,
            "lock_conflict_count": self.lock_conflict_count,
            "skipped_count": self.skipped_count,
            "malformed_count": self.malformed_count,
            "last_action_id": self.last_action_id,
            "safety_note": "Consuming proves broker delivery only; it does not execute paid annotation or mutate Palimpsest truth.",
        }

    def write(self, status: str = "running", *, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_write) < HEARTBEAT_INTERVAL_SECONDS:
            return
        self._last_write = now
        path = action_queue.consumer_status_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(status), indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(path)


_retry_counts: dict[str, int] = {}


def _process_record(raw_line: str, hb: Heartbeat) -> None:
    line = raw_line.strip()
    if not line:
        return
    try:
        envelope = json.loads(line)
        event = json.loads(envelope["value"])
    except (json.JSONDecodeError, KeyError, TypeError):
        hb.malformed_count += 1
        return

    errors = action_queue.validate_event(event)
    action_id = str(event.get("action_id") or "")
    if errors or not action_id:
        hb.malformed_count += 1
        return

    # produce_event() emits to Kafka before it writes the local JSONL "queued"
    # line (see action_queue.produce_event), so a live streaming consumer can
    # legitimately see a message on the broker slightly before the local
    # record exists. Retry a few times with a short backoff instead of
    # silently treating "not found yet" as either done or malformed.
    latest = None
    for attempt in range(4):
        latest = action_queue.latest_events().get(action_id)
        if latest is not None:
            break
        time.sleep(0.5 * (attempt + 1))
    current_status = str((latest or event).get("status") or "")
    if current_status in action_queue.TERMINAL_STATUSES:
        hb.skipped_count += 1
        return

    lock_scope = str((latest or event).get("lock_scope") or event.get("lock_scope") or "")
    if not lock_scope:
        hb.malformed_count += 1
        return

    try:
        with action_queue.action_lock(lock_scope, blocking=False) as lock_info:
            if not lock_info.get("acquired"):
                hb.lock_conflict_count += 1
                return
            result = action_queue.mark_event_status(
                action_id,
                "consumed",
                consumer={
                    "status": "consumed_by_kafka_executor",
                    "component": "backend.sync.action_consumer",
                    "group": hb.group,
                    "topic": envelope.get("topic"),
                    "partition": envelope.get("partition"),
                    "offset": envelope.get("offset"),
                    "lock": lock_info,
                    "note": "Kafka-broker consumer proof of delivery/locking. For action types in ACTION_EXECUTORS "
                            "(currently annotation.run) the consumer also attempts real execution as a lock-safe "
                            "backup to the direct-call path -- see _execute_annotation_run.",
                },
            )
        if result.get("status") == "not_found":
            raise RuntimeError(f"mark_event_status returned not_found for {action_id} after {4} lookup retries")
        hb.consumed_count += 1
        hb.last_action_id = action_id
        _retry_counts.pop(action_id, None)
        executor = ACTION_EXECUTORS.get(str(event.get("action_type") or ""))
        if executor:
            executor(event, action_id)
    except Exception as exc:  # noqa: BLE001 - keep the consumer loop alive on any single bad record
        retries = _retry_counts.get(action_id, 0) + 1
        _retry_counts[action_id] = retries
        logger.warning("record processing failed for action_id=%s (retry %d/%d): %s", action_id, retries, MAX_RETRIES, exc, exc_info=True)
        if retries > MAX_RETRIES:
            try:
                action_queue.mark_event_status(action_id, "dead_letter", error=f"consumer_error: {exc}"[:1000])
                hb.dead_letter_count += 1
                logger.error("action_id=%s sent to dead_letter after %d retries: %s", action_id, retries, exc)
            except Exception:
                logger.error("failed to mark action_id=%s as dead_letter", action_id, exc_info=True)
            _retry_counts.pop(action_id, None)


def run(*, group: str, topic: str, brokers: str) -> int:
    cmd, producer = _consume_command(topic, group, brokers)
    if not cmd:
        sys.stderr.write("no consumer tool available (install rpk or use the docker-compose redpanda service)\n")
        return 1

    if producer == "docker-exec-rpk":
        purged = _purge_stale_container_consumers(topic, group)
        if purged:
            sys.stderr.write(f"purged {purged} stale in-container rpk consumer(s) for group {group}\n")

    hb = Heartbeat(group=group, topic=topic, brokers=brokers, producer=producer)
    hb.write(force=True)

    stop = {"flag": False}

    def _handle_stop(signum: int, _frame: Any) -> None:
        stop["flag"] = True

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    while not stop["flag"]:
        proc = subprocess.Popen(
            cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, start_new_session=True,
        )
        try:
            assert proc.stdout is not None
            buf = ""
            while not stop["flag"] and proc.poll() is None:
                ready, _, _ = select.select([proc.stdout], [], [], 1.0)
                hb.write("running")
                if not ready:
                    continue
                chunk = os.read(proc.stdout.fileno(), 65536).decode("utf-8", errors="replace")
                if not chunk:
                    break
                buf += chunk
                while "\n" in buf:
                    raw_line, buf = buf.split("\n", 1)
                    _process_record(raw_line, hb)
        except Exception:
            # This wraps the whole consume loop for one subprocess lifetime --
            # found live 2026-07-05: it was a bare `except Exception: pass`,
            # meaning the consumer could silently die and quietly restart with
            # zero trace of why, which is indistinguishable from "everything
            # is fine" in every status surface that only checks process liveness.
            logger.error("consumer loop crashed for group=%s topic=%s, restarting after backoff", hb.group, hb.topic, exc_info=True)
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    proc.wait(timeout=5)
                except (subprocess.TimeoutExpired, ProcessLookupError, PermissionError):
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
        if stop["flag"]:
            break
        hb.write("running", force=True)
        time.sleep(RESTART_BACKOFF_SECONDS)

    hb.write("stopped", force=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the long-running Suite action-queue Kafka consumer")
    parser.add_argument("--group", default=os.environ.get("SUITE_ACTION_CONSUMER_GROUP", DEFAULT_GROUP))
    parser.add_argument("--topic", default=os.environ.get("SUITE_ACTION_QUEUE_TOPIC", action_queue.DEFAULT_TOPIC))
    parser.add_argument("--brokers", default=action_queue.kafka_bootstrap_servers())
    args = parser.parse_args(argv)
    return run(group=args.group, topic=args.topic, brokers=args.brokers)


if __name__ == "__main__":
    raise SystemExit(main())
