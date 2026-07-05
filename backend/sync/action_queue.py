#!/usr/bin/env python3
"""Small action event queue for Suite runtime orchestration.

This is not a source of truth. It records action intent and drain state so
operators can coordinate heavy writers without blocking unrelated lanes behind
one global lock. Postgres/Palimpsest remains the durable data store; the local
JSONL outbox is the durable fallback when no Kafka-compatible broker is usable.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

from backend.sync import action_events

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = "suite-action-event-v1"
DEFAULT_TOPIC = "suite.actions.events"
DEFAULT_QUEUE_PATH = ROOT / "runtime" / "events" / "action-queue.jsonl"
DEFAULT_LOCK_DIR = ROOT / "runtime" / "locks" / "actions"
KAFKA_TIMEOUT_SECONDS = 3

TERMINAL_STATUSES = {"consumed", "dead_letter", "duplicate"}
VALID_STATUSES = {"queued", "produced", "consumed", "dead_letter", "duplicate"}


class ActionQueueError(RuntimeError):
    """Raised for invalid action queue inputs."""


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def queue_path() -> Path:
    return Path(os.environ.get("SUITE_ACTION_QUEUE_PATH") or DEFAULT_QUEUE_PATH)


def lock_dir() -> Path:
    return Path(os.environ.get("SUITE_ACTION_LOCK_DIR") or DEFAULT_LOCK_DIR)


def queue_lock_path(path: Path | None = None) -> Path:
    target = path or queue_path()
    return target.with_suffix(target.suffix + ".lock")


def consumer_status_path() -> Path:
    return Path(os.environ.get("SUITE_ACTION_CONSUMER_STATUS_PATH") or (ROOT / "runtime" / "events" / "action-consumer-status.json"))


def read_consumer_status() -> dict[str, Any]:
    path = consumer_status_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"consumer_status": "not_running", "reason": "no heartbeat file", "path": str(path)}
    if not isinstance(raw, dict):
        return {"consumer_status": "not_running", "reason": "malformed heartbeat file", "path": str(path)}
    pid = raw.get("pid")
    heartbeat_at = str(raw.get("last_heartbeat_at") or "")
    stale = True
    try:
        age_seconds = (datetime.now(UTC) - datetime.fromisoformat(heartbeat_at.replace("Z", "+00:00"))).total_seconds()
        stale = age_seconds > 90
    except (ValueError, TypeError):
        age_seconds = None
    alive = False
    if isinstance(pid, int) and pid > 0:
        try:
            os.kill(pid, 0)
            alive = True
        except OSError:
            alive = False
    raw["consumer_status"] = "running" if (alive and not stale) else "not_running"
    raw["heartbeat_age_seconds"] = age_seconds
    raw["pid_alive"] = alive
    return raw


def kafka_bootstrap_servers() -> str:
    return (
        os.environ.get("SUITE_KAFKA_BOOTSTRAP_SERVERS")
        or os.environ.get("KAFKA_BOOTSTRAP_SERVERS")
        or os.environ.get("REDPANDA_BROKERS")
        or os.environ.get("KAFKA_BROKERS")
        or "127.0.0.1:9092"
    ).strip()


def _split_host_port(value: str, default_port: int = 9092) -> tuple[str, int]:
    first = str(value or "").split(",", 1)[0].strip() or f"127.0.0.1:{default_port}"
    if "://" in first:
        first = first.split("://", 1)[1]
    if ":" not in first:
        return first, default_port
    host, port_text = first.rsplit(":", 1)
    try:
        port = int(port_text)
    except ValueError:
        port = default_port
    return host or "127.0.0.1", port


def _tcp_reachable(host: str, port: int, timeout: float = 0.25) -> tuple[bool, str]:
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            return True, f"tcp reachable in {elapsed}ms"
    except OSError as exc:
        return False, str(exc)[:180]


def _kafka_producer_command(brokers: str, topic: str) -> tuple[list[str], str]:
    override = os.environ.get("SUITE_KAFKA_PRODUCER_CMD", "").strip()
    if override:
        return [*shlex.split(override), topic], "SUITE_KAFKA_PRODUCER_CMD"
    rpk = shutil.which("rpk")
    if rpk:
        return [rpk, "topic", "produce", topic, "--brokers", brokers], "rpk"
    kcat = shutil.which("kcat") or shutil.which("kafkacat")
    if kcat:
        return [kcat, "-P", "-b", brokers, "-t", topic], "kcat"
    console = shutil.which("kafka-console-producer")
    if console:
        return [console, "--bootstrap-server", brokers, "--topic", topic], "kafka-console-producer"
    docker = shutil.which("docker")
    compose_file = ROOT / "docker-compose.infra.yml"
    if docker and compose_file.exists():
        return [
            docker,
            "compose",
            "-p",
            "suite-infra",
            "-f",
            str(compose_file),
            "exec",
            "-T",
            "redpanda",
            "rpk",
            "topic",
            "produce",
            topic,
            "--brokers",
            "127.0.0.1:19092",
        ], "docker-compose-rpk"
    return [], ""


def _kafka_topic_create(topic: str) -> dict[str, Any]:
    docker = shutil.which("docker")
    compose_file = ROOT / "docker-compose.infra.yml"
    if not docker or not compose_file.exists():
        return {"status": "skipped", "reason": "docker_compose_unavailable"}
    cmd = [
        docker,
        "compose",
        "-p",
        "suite-infra",
        "-f",
        str(compose_file),
        "exec",
        "-T",
        "redpanda",
        "rpk",
        "topic",
        "create",
        topic,
        "--brokers",
        "127.0.0.1:19092",
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=KAFKA_TIMEOUT_SECONDS)
    if proc.returncode == 0:
        return {"status": "ok", "producer": "docker-compose-rpk", "stdout_tail": proc.stdout[-300:]}
    combined = f"{proc.stdout}\n{proc.stderr}".lower()
    if "already exists" in combined or "topic_already_exists" in combined:
        return {"status": "already_exists", "producer": "docker-compose-rpk"}
    return {"status": "error", "producer": "docker-compose-rpk", "returncode": proc.returncode, "stderr_tail": proc.stderr[-500:]}


def try_kafka_emit(event: Mapping[str, Any]) -> dict[str, Any]:
    topic = os.environ.get("SUITE_ACTION_QUEUE_TOPIC", DEFAULT_TOPIC).strip() or DEFAULT_TOPIC
    brokers = kafka_bootstrap_servers()
    host, port = _split_host_port(brokers)
    reachable, detail = _tcp_reachable(host, port)
    base = {
        "component": "kafka-compatible-action-queue",
        "bootstrap_servers": brokers,
        "topic": topic,
        "broker_label": "Kafka-compatible",
        "redpanda_note": "Local docker-compose producer uses Redpanda/rpk when present; this is Kafka-compatible, not hidden as full Kafka.",
    }
    if not reachable:
        return {**base, "status": "disabled", "reason": "broker_unreachable", "detail": detail}
    cmd, producer = _kafka_producer_command(brokers, topic)
    if not cmd:
        return {
            **base,
            "status": "disabled",
            "reason": "no_local_cli_producer",
            "detail": "install rpk, kcat, kafka-console-producer, or set SUITE_KAFKA_PRODUCER_CMD",
        }
    topic_create = _kafka_topic_create(topic) if producer == "docker-compose-rpk" else {"status": "not_needed"}
    if topic_create.get("status") == "error":
        return {**base, "status": "error", "reason": "topic_create_failed", "producer": producer, "topic_create": topic_create}
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n",
            text=True,
            capture_output=True,
            timeout=KAFKA_TIMEOUT_SECONDS,
            cwd=str(ROOT),
        )
    except Exception as exc:  # noqa: BLE001 - producer tooling is optional.
        return {**base, "status": "error", "reason": "producer_exception", "producer": producer, "detail": str(exc)[:300]}
    if proc.returncode != 0:
        return {
            **base,
            "status": "error",
            "reason": "producer_returncode",
            "producer": producer,
            "returncode": proc.returncode,
            "stderr_tail": proc.stderr[-500:],
        }
    return {
        **base,
        "status": "producer_acknowledged",
        "producer": producer,
        "topic_create": topic_create,
        "note": "producer accepted event; action execution/consumer delivery is not asserted",
    }


def stable_action_id(idempotency_key: str) -> str:
    digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:32]
    return f"act_{digest}"


def default_idempotency_key(action_type: str, lane: str, payload: Mapping[str, Any] | None = None) -> str:
    raw = json.dumps(
        {"action_type": action_type, "lane": lane, "payload": payload or {}},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def default_lock_scope(action_type: str, lane: str, run_id: str = "") -> str:
    lane_part = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(lane or "unknown"))[:80]
    type_part = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(action_type or "action"))[:80]
    run_part = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(run_id or ""))[:80]
    return f"lane:{lane_part}:action:{type_part}" + (f":run:{run_part}" if run_part else "")


def build_event(
    *,
    action_type: str,
    lane: str,
    payload: Mapping[str, Any] | None = None,
    idempotency_key: str = "",
    lock_scope: str = "",
    action_id: str = "",
    status: str = "queued",
    created_at: str = "",
) -> dict[str, Any]:
    action_type = str(action_type or "").strip()
    lane = str(lane or "").strip()
    if not action_type:
        raise ActionQueueError("action_type is required")
    if not lane:
        raise ActionQueueError("lane is required")
    body = dict(payload or {})
    key = str(idempotency_key or default_idempotency_key(action_type, lane, body)).strip()
    run_id = str(body.get("run_id") or "")
    scope = str(lock_scope or default_lock_scope(action_type, lane, run_id)).strip()
    event_status = str(status or "queued")
    if event_status not in VALID_STATUSES:
        raise ActionQueueError(f"invalid status: {event_status}")
    return {
        "schema_version": SCHEMA_VERSION,
        "action_id": action_id or stable_action_id(key),
        "action_type": action_type,
        "lane": lane,
        "type": lane,
        "idempotency_key": key,
        "lock_scope": scope,
        "status": event_status,
        "created_at": created_at or utc_now(),
        "updated_at": created_at or utc_now(),
        "payload": body,
    }


def validate_event(event: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    for field in ("schema_version", "action_id", "action_type", "lane", "idempotency_key", "lock_scope", "status", "created_at"):
        if not str(event.get(field) or "").strip():
            errors.append(f"missing {field}")
    if event.get("schema_version") != SCHEMA_VERSION:
        errors.append("unsupported schema_version")
    if str(event.get("status") or "") not in VALID_STATUSES:
        errors.append("invalid status")
    payload = event.get("payload")
    if payload is not None and not isinstance(payload, Mapping):
        errors.append("payload must be an object")
    return errors


def _append_jsonl(event: Mapping[str, Any], path: Path | None = None) -> dict[str, Any]:
    target = path or queue_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = queue_lock_path(target)
    lock.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event, ensure_ascii=False, sort_keys=True, default=str) + "\n"
    with lock.open("a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            with target.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    return {"status": "written", "path": str(target.relative_to(ROOT) if target.is_relative_to(ROOT) else target)}


def iter_events(path: Path | None = None) -> Iterator[dict[str, Any]]:
    target = path or queue_path()
    if not target.exists():
        return
    with target.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except json.JSONDecodeError as exc:
                yield {
                    "schema_version": SCHEMA_VERSION,
                    "action_id": f"invalid-line-{line_no}",
                    "action_type": "invalid",
                    "lane": "invalid",
                    "type": "invalid",
                    "idempotency_key": f"invalid-line-{line_no}",
                    "lock_scope": "invalid",
                    "status": "dead_letter",
                    "created_at": "",
                    "updated_at": utc_now(),
                    "error": f"invalid json line {line_no}: {exc}",
                    "payload": {},
                }
                continue
            if isinstance(event, dict):
                yield event


def latest_events(path: Path | None = None) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for event in iter_events(path):
        action_id = str(event.get("action_id") or "")
        if action_id:
            latest[action_id] = event
    return latest


def _intish(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _floatish(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def action_progress_from_event(event: Mapping[str, Any]) -> dict[str, Any]:
    """Return a UI-ready progress row for a queue/orchestration event.

    This intentionally reports queue progress only. A consumed event means the
    local drain/direct launcher accepted the action; it does not prove that a
    Kafka consumer executed the action or that Palimpsest truth changed.
    """
    payload = event.get("payload") if isinstance(event.get("payload"), Mapping) else {}
    delivery = event.get("delivery") if isinstance(event.get("delivery"), Mapping) else {}
    kafka = delivery.get("kafka") if isinstance(delivery.get("kafka"), Mapping) else {}
    local_jsonl = delivery.get("local_jsonl") if isinstance(delivery.get("local_jsonl"), Mapping) else {}
    status = str(event.get("status") or "")
    action_type = str(event.get("action_type") or "action")
    lane = str(event.get("lane") or event.get("type") or payload.get("lane") or payload.get("type") or "")
    source = str(payload.get("source") or payload.get("web_export_dir") or payload.get("tool_root") or "")
    failures = _intish(payload.get("failures") or payload.get("failed_items"))
    error_text = str(event.get("dead_letter_reason") or event.get("error") or "")
    if error_text and failures == 0:
        failures = 1
    if status == "queued":
        phase = "queued"
        pct = 0
    elif status == "produced":
        phase = "kafka_produced"
        pct = 10
    elif status == "consumed":
        phase = "local_consumer_accepted"
        pct = 100
    elif status == "duplicate":
        phase = "duplicate_suppressed"
        pct = 100
    elif status == "dead_letter":
        phase = "dead_letter"
        pct = 100
    else:
        phase = status or "unknown"
        pct = None
    counts = {
        "planned": _intish(payload.get("limit") or payload.get("planned") or payload.get("row_count")),
        "row_count": _intish(payload.get("row_count")),
        "selected": len(payload.get("row_ids") or []) if isinstance(payload.get("row_ids"), list) else 0,
        "failures": failures,
    }
    total = counts["planned"] or counts["row_count"] or counts["selected"]
    completed = total if status == "consumed" else 0
    retries = _intish(payload.get("retries") or payload.get("retry_count"))
    duplicates = 1 if status == "duplicate" else _intish(payload.get("duplicates") or payload.get("duplicate_count"))
    return {
        "schema_version": "suite-action-progress-v1",
        "action_id": str(event.get("action_id") or ""),
        "action_type": action_type,
        "lane": lane,
        "table": lane,
        "source": source,
        "status": status,
        "phase": phase,
        "stage": phase,
        "progress_pct": pct,
        "completed": completed,
        "total": total,
        "failed": failures,
        "retries": retries,
        "duplicates": duplicates,
        "counts": counts,
        "latency": {"ms": _intish(payload.get("latency_ms")), "source": "local_jsonl_action_queue"},
        "latency_ms": _intish(payload.get("latency_ms")),
        "cost_usd": _floatish(payload.get("cost_usd")),
        "tokens": _intish(payload.get("tokens")),
        "failures": {"count": failures, "summary": error_text[:300]},
        "current_item": str(payload.get("current_item") or payload.get("run_id") or ""),
        "resource_summary": {
            "sample_count": 0,
            "coverage": "none",
            "note": "Queue ledger events do not sample process resources; direct action rows may include resource samples.",
        },
        "queued_at": str(event.get("created_at") or ""),
        "started_at": str(event.get("updated_at") or "") if status == "consumed" else "",
        "updated_at": str(event.get("updated_at") or event.get("created_at") or ""),
        "finished_at": str(event.get("updated_at") or "") if status in TERMINAL_STATUSES else "",
        "result_summary": "queue event recorded" if status not in {"dead_letter", "duplicate"} else phase,
        "error_summary": error_text[:500],
        "orchestration": {
            "transport": "local_jsonl",
            "kafka_ready": True,
            "full_kafka_executor": False,
            "scope": "legacy_local_jsonl_outbox_plus_optional_kafka_producer",
            "queue_status": status,
            "kafka_status": kafka.get("status"),
            "kafka_reason": kafka.get("reason"),
            "local_jsonl_status": local_jsonl.get("status"),
            "local_jsonl_path": local_jsonl.get("path"),
            "consumer": event.get("consumer") if isinstance(event.get("consumer"), Mapping) else {},
            "note": "Kafka/Redpanda delivery is an orchestration/progress ledger; Postgres/Palimpsest remains durable truth.",
        },
        "truth_scope": "orchestration_event_only_not_palimpsest_truth",
    }


def _existing_by_idempotency(path: Path | None = None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for event in iter_events(path):
        key = str(event.get("idempotency_key") or "")
        if key and str(event.get("status") or "") != "duplicate":
            out[key] = event
    return out


def produce_event(
    *,
    action_type: str,
    lane: str,
    payload: Mapping[str, Any] | None = None,
    idempotency_key: str = "",
    lock_scope: str = "",
    path: Path | None = None,
    emit_kafka: bool = True,
) -> dict[str, Any]:
    event = build_event(
        action_type=action_type,
        lane=lane,
        payload=payload,
        idempotency_key=idempotency_key,
        lock_scope=lock_scope,
    )
    errors = validate_event(event)
    if errors:
        raise ActionQueueError("; ".join(errors))
    existing = action_events.find_action_by_idempotency(str(event["idempotency_key"]))
    if existing is None:
        existing = _existing_by_idempotency(path).get(event["idempotency_key"])
    if existing and str(existing.get("status") or "") not in {"dead_letter", "dead_lettered", "failed"}:
        duplicate = {
            **event,
            "action_id": f"dup_{uuid.uuid4().hex}",
            # The marker row must NOT claim the idempotency key: the original
            # queued action already holds it under ux_suite_action_idempotency_key
            # (partial unique, ignores ''), so re-claiming it crashes on Postgres.
            "idempotency_key": "",
            "status": "duplicate",
            "duplicate_of": str(existing.get("action_id") or ""),
            "updated_at": utc_now(),
            "delivery": {
                "kafka": {"status": "skipped", "reason": "duplicate_idempotency_key"},
                "local_jsonl": {"status": "write_pending"},
            },
        }
        duplicate["delivery"]["postgres"] = action_events.record_queue_event(
            duplicate,
            event_name="action.duplicate_suppressed",
            status="duplicate",
            metadata={
                "duplicate_of": str(existing.get("action_id") or ""),
                "suppressed_idempotency_key": str(event.get("idempotency_key") or ""),
            },
        )
        duplicate["delivery"]["local_jsonl"] = _append_jsonl(duplicate, path)
        return {
            "status": "duplicate",
            "action_id": str(existing.get("action_id") or event["action_id"]),
            "duplicate_event_id": duplicate["action_id"],
            "event": duplicate,
            "delivery": duplicate["delivery"],
            "note": "idempotency key already exists; no new queued action was created",
        }
    requested_record = action_events.record_queue_event(event, event_name="action.requested", status="requested")
    kafka_delivery = try_kafka_emit(event) if emit_kafka else {"status": "skipped", "reason": "emit_kafka_false"}
    queued = {
        **event,
        "status": "queued",
        "updated_at": utc_now(),
        "delivery": {
            "kafka": kafka_delivery,
            "local_jsonl": {"status": "write_pending"},
        },
    }
    queued["delivery"]["postgres_requested"] = requested_record
    queued["delivery"]["postgres"] = action_events.record_queue_event(queued, event_name="action.queued", status="queued")
    queued["delivery"]["local_jsonl"] = _append_jsonl(queued, path)
    return {"status": "queued", "action_id": queued["action_id"], "event": queued, "delivery": queued["delivery"]}


def _lock_file_name(lock_scope: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(lock_scope or "unknown"))[:120]
    digest = hashlib.sha256(str(lock_scope or "unknown").encode("utf-8")).hexdigest()[:12]
    return f"{safe}-{digest}.lock"


@contextmanager
def action_lock(lock_scope: str, *, blocking: bool = False) -> Iterator[dict[str, Any]]:
    directory = lock_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / _lock_file_name(lock_scope)
    started = time.perf_counter()
    with path.open("a+", encoding="utf-8") as handle:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        try:
            fcntl.flock(handle.fileno(), flags)
        except BlockingIOError:
            yield {
                "acquired": False,
                "backend": "local_fcntl_lock_file",
                "lock_scope": lock_scope,
                "path": str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path),
                "wait_ms": round((time.perf_counter() - started) * 1000, 2),
            }
            return
        try:
            yield {
                "acquired": True,
                "backend": "local_fcntl_lock_file",
                "lock_scope": lock_scope,
                "path": str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path),
                "wait_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def queue_status(path: Path | None = None) -> dict[str, Any]:
    target = path or queue_path()
    all_events = list(iter_events(target))
    latest = latest_events(target)
    counts = {name: 0 for name in ("produced", "queued", "consumed", "dead_letter", "duplicate")}
    by_type: dict[str, dict[str, int]] = {}
    latest_consumed: dict[str, Any] | None = None
    latest_dead_letter: dict[str, Any] | None = None
    for event in latest.values():
        status = str(event.get("status") or "")
        action_type = str(event.get("action_type") or "action")
        type_counts = by_type.setdefault(action_type, {name: 0 for name in counts})
        kafka = (event.get("delivery") or {}).get("kafka") if isinstance(event.get("delivery"), Mapping) else {}
        if isinstance(kafka, Mapping) and kafka.get("status") == "producer_acknowledged":
            counts["produced"] += 1
            type_counts["produced"] += 1
        if status in counts and status != "produced":
            counts[status] += 1
            type_counts[status] += 1
        if status == "consumed" and (
            latest_consumed is None or str(event.get("updated_at") or "") > str(latest_consumed.get("updated_at") or "")
        ):
            latest_consumed = event
        if status == "dead_letter" and (
            latest_dead_letter is None or str(event.get("updated_at") or "") > str(latest_dead_letter.get("updated_at") or "")
        ):
            latest_dead_letter = event
    by_lane: dict[str, dict[str, int]] = {}
    for event in latest.values():
        lane = str(event.get("lane") or "unknown")
        lane_counts = by_lane.setdefault(lane, {name: 0 for name in counts})
        status = str(event.get("status") or "")
        kafka = (event.get("delivery") or {}).get("kafka") if isinstance(event.get("delivery"), Mapping) else {}
        if isinstance(kafka, Mapping) and kafka.get("status") == "producer_acknowledged":
            lane_counts["produced"] += 1
        if status in lane_counts and status != "produced":
            lane_counts[status] += 1
    return {
        "schema_version": "suite-action-queue-status-v1",
        "status": "ok",
        "generated_at": utc_now(),
        "queue_path": str(target.relative_to(ROOT) if target.is_relative_to(ROOT) else target),
        "events_seen": len(all_events),
        "actions_tracked": len(latest),
        "counts": counts,
        "by_lane": by_lane,
        "by_action_type": dict(sorted(by_type.items())),
        "actions": sorted(
            (action_progress_from_event(event) for event in latest.values()),
            key=lambda item: str(item.get("updated_at") or ""),
            reverse=True,
        )[:50],
        "consumer_progress": {
            "local_drain_consumed_count": counts["consumed"],
            "local_drain_proven": counts["consumed"] > 0,
            "latest_consumed_at": str((latest_consumed or {}).get("updated_at") or ""),
            "latest_consumed_action_id": str((latest_consumed or {}).get("action_id") or ""),
            "latest_consumer": (latest_consumed or {}).get("consumer") if isinstance((latest_consumed or {}).get("consumer"), Mapping) else {},
            "dead_letter_count": counts["dead_letter"],
            "latest_dead_letter_at": str((latest_dead_letter or {}).get("updated_at") or ""),
            "latest_dead_letter_action_id": str((latest_dead_letter or {}).get("action_id") or ""),
            "executor_scope": "local drain records consumption/locking for every action type. As of 2026-07-05, "
                              "annotation.run is also really executed by backend/sync/action_consumer.py as a "
                              "lock-safe backup to its direct-call path (verified live: a queued annotation.run "
                              "event with no direct caller was picked up and run for real by the consumer, "
                              "spend_usd=0.0, correctly stopped by the live provider-limit guard). Other action "
                              "types are still consumption/locking proof only; see ACTION_EXECUTORS in "
                              "action_consumer.py for the current, honest, non-annotation-run boundary.",
        },
        "kafka_compatibility": {
            "label": "Kafka-compatible action events",
            "bootstrap_servers": kafka_bootstrap_servers(),
            "note": "A producer acknowledgement is not full Kafka action execution; local drain status is reported separately.",
        },
        "orchestration_gate": {
            "status": "partial",
            "full_kafka_executor": False,
            "local_jsonl_outbox": target.exists(),
            "producer_acknowledged_count": counts["produced"],
            "missing_for_full_gate": [
                "external Kafka/Redpanda consumer execution is not proven here",
                "queue consumption does not mutate Palimpsest truth by itself",
                "direct process actions may still be launched by the read API while recording queue events",
            ],
        },
    }


def mark_event_status(
    action_id: str,
    status: str,
    *,
    path: Path | None = None,
    consumer: Mapping[str, Any] | None = None,
    result: Mapping[str, Any] | None = None,
    error: str = "",
    event_name: str = "",
) -> dict[str, Any]:
    """Append a status update for an existing action event.

    The queue is append-only JSONL, so lifecycle changes are recorded as a new
    line with the same action_id. latest_events() then treats the last row as
    current state while preserving the history.
    """
    target = path or queue_path()
    event_id = str(action_id or "").strip()
    new_status = str(status or "").strip()
    if not event_id:
        raise ActionQueueError("action_id is required")
    if new_status not in VALID_STATUSES:
        raise ActionQueueError(f"invalid status: {new_status}")
    current = latest_events(target).get(event_id)
    if not current:
        return {"status": "not_found", "action_id": event_id}
    updated: dict[str, Any] = {
        **current,
        "status": new_status,
        "updated_at": utc_now(),
    }
    if consumer is not None:
        updated["consumer"] = dict(consumer)
    if result is not None:
        updated["result"] = dict(result)
    if error:
        updated["dead_letter_reason" if new_status == "dead_letter" else "error"] = str(error)[:1000]
    delivery = updated.get("delivery")
    if isinstance(delivery, dict):
        delivery["local_jsonl_status_update"] = {"status": "write_pending"}
        updated["delivery"] = delivery
    write = _append_jsonl(updated, target)
    if isinstance(updated.get("delivery"), dict):
        updated["delivery"]["local_jsonl_status_update"] = write
    mapped_event = event_name or {
        "queued": "action.queued",
        "produced": "action.queued",
        "consumed": "action.started",
        "dead_letter": "action.dead_lettered",
        "duplicate": "action.duplicate_suppressed",
    }.get(new_status, "action.heartbeat")
    try:
        canonical = action_events.record_queue_event(
            updated,
            event_name=mapped_event,
            status=new_status,
            metadata={
                "consumer": dict(consumer or {}),
                "result": dict(result or {}),
                "status_update_source": "action_queue.mark_event_status",
            },
            error_summary=error,
        )
    except Exception as exc:  # noqa: BLE001 - legacy JSONL lifecycle remains the fallback.
        canonical = {"status": "error", "error_summary": str(exc)[:500]}
    return {"status": "updated", "action_id": event_id, "event_status": new_status, "write": write, "canonical": canonical}


def record_progress_event(
    action_id: str,
    event_name: str,
    *,
    status: str = "",
    path: Path | None = None,
    metadata: Mapping[str, Any] | None = None,
    error_summary: str = "",
) -> dict[str, Any]:
    """Record a canonical progress event without changing legacy JSONL state."""
    event_id = str(action_id or "").strip()
    if not event_id:
        raise ActionQueueError("action_id is required")
    current = latest_events(path or queue_path()).get(event_id)
    if not current:
        return {"status": "not_found", "action_id": event_id}
    event = {**current, "status": status or str(current.get("status") or "")}
    try:
        return action_events.record_queue_event(
            event,
            event_name=event_name,
            status=status or str(event.get("status") or ""),
            metadata={
                "status_update_source": "action_queue.record_progress_event",
                **dict(metadata or {}),
            },
            error_summary=error_summary,
        )
    except Exception as exc:  # noqa: BLE001 - callers should keep their legacy progress fallback.
        return {"status": "error", "action_id": event_id, "error_summary": str(exc)[:500]}


def drain_local(*, limit: int = 10, path: Path | None = None) -> dict[str, Any]:
    target = path or queue_path()
    drained: list[dict[str, Any]] = []
    lock_conflicts: list[dict[str, Any]] = []
    dead_letters: list[dict[str, Any]] = []
    latest = latest_events(target)
    queued = [event for event in latest.values() if str(event.get("status") or "") == "queued"]
    for event in queued[: max(0, int(limit))]:
        errors = validate_event(event)
        if errors:
            dead = {
                **event,
                "status": "dead_letter",
                "updated_at": utc_now(),
                "dead_letter_reason": "; ".join(errors),
            }
            _append_jsonl(dead, target)
            dead_letters.append({"action_id": dead.get("action_id"), "reason": dead["dead_letter_reason"]})
            continue
        with action_lock(str(event["lock_scope"]), blocking=False) as lock_info:
            if not lock_info.get("acquired"):
                lock_conflicts.append({"action_id": event["action_id"], "lock": lock_info})
                continue
            consumed = {
                **event,
                "status": "consumed",
                "updated_at": utc_now(),
                "consumer": {
                    "status": "consumed_no_executor",
                    "lock": lock_info,
                    "note": "local drain records consumer progress only; it does not run paid annotation or mutate Palimpsest truth",
                },
            }
            _append_jsonl(consumed, target)
            try:
                action_events.record_queue_event(
                    consumed,
                    event_name="action.lock_acquired",
                    status="consumed",
                    metadata={"consumer": consumed.get("consumer"), "source": "action_queue.drain_local"},
                )
            except Exception:
                pass
            drained.append({"action_id": consumed["action_id"], "lane": consumed["lane"], "lock_scope": consumed["lock_scope"]})
    return {
        "schema_version": "suite-action-queue-drain-v1",
        "status": "ok",
        "generated_at": utc_now(),
        "queue_path": str(target.relative_to(ROOT) if target.is_relative_to(ROOT) else target),
        "requested_limit": int(limit),
        "consumed": len(drained),
        "dead_lettered": len(dead_letters),
        "lock_conflicts": len(lock_conflicts),
        "drained": drained,
        "dead_letters": dead_letters,
        "lock_conflict_details": lock_conflicts,
        "safety": "No action executor was invoked; paid annotation was not run.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    status_p = sub.add_parser("status")
    status_p.add_argument("--json", action="store_true")
    drain_p = sub.add_parser("drain")
    drain_p.add_argument("--limit", type=int, default=10)
    drain_p.add_argument("--json", action="store_true")
    produce_p = sub.add_parser("produce")
    produce_p.add_argument("--action-type", required=True)
    produce_p.add_argument("--lane", required=True)
    produce_p.add_argument("--idempotency-key", default="")
    produce_p.add_argument("--lock-scope", default="")
    produce_p.add_argument("--payload-json", default="{}")
    produce_p.add_argument("--no-kafka", action="store_true")
    produce_p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    command = args.command or "status"
    try:
        if command == "status":
            result = queue_status()
        elif command == "drain":
            result = drain_local(limit=args.limit)
        elif command == "produce":
            payload = json.loads(args.payload_json or "{}")
            if not isinstance(payload, dict):
                raise ActionQueueError("--payload-json must be a JSON object")
            result = produce_event(
                action_type=args.action_type,
                lane=args.lane,
                payload=payload,
                idempotency_key=args.idempotency_key,
                lock_scope=args.lock_scope,
                emit_kafka=not args.no_kafka,
            )
        else:
            result = {"status": "error", "error_summary": f"unknown command {command}"}
    except Exception as exc:  # noqa: BLE001 - CLI must report structured failures.
        result = {"status": "error", "error_summary": str(exc)[:500]}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result.get("status") == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
