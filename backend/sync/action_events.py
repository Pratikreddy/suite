#!/usr/bin/env python3
"""Postgres-first action progress and outbox records.

These tables are the canonical action polling foundation. They do not execute
actions and they do not assert Kafka consumer delivery; they give direct
launchers and future Kafka-compatible workers the same ordered action/event
shape.
"""

from __future__ import annotations

import json
import os
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

from backend.api import db as suite_db

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = "suite-action-events-v1"
PROGRESS_SCHEMA_VERSION = "suite-action-progress-v2"
DEFAULT_TOPIC = "suite.actions.events"

ACTION_EVENT_NAMES = (
    "action.requested",
    "action.queued",
    "action.lock_acquired",
    "action.started",
    "action.stage_started",
    "action.item_started",
    "action.item_succeeded",
    "action.item_failed",
    "action.retry_scheduled",
    "action.heartbeat",
    "action.completed",
    "action.failed",
    "action.dead_lettered",
    "action.duplicate_suppressed",
)
REQUIRED_ACTION_EVENT_NAMES = ACTION_EVENT_NAMES[:13]
CANONICAL_STAGE_MODEL = (
    "queued",
    "source_scan",
    "source_fetch",
    "parse",
    "mother_register",
    "father_projection",
    "child_sync",
    "cache_refresh",
    "done",
    "failed",
)


class ActionEventError(RuntimeError):
    """Raised when the canonical action event schema cannot be used safely."""


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def _json_loads(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    text = str(value or "").strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return default


def postgres_enabled() -> bool:
    if os.environ.get("SUITE_ACTION_EVENTS_DISABLE_POSTGRES"):
        return False
    try:
        return suite_db.is_postgres()
    except Exception:
        return False


@contextmanager
def _postgres_conn() -> Iterator[Any]:
    if not postgres_enabled():
        yield None
        return
    with suite_db.connect_postgres() as conn:
        yield conn


def _row_dict(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    try:
        return dict(row)
    except Exception:
        return {str(i): value for i, value in enumerate(row)}


def _table_columns(conn: Any, table: str) -> set[str]:
    columns: set[str] = set()
    for row in conn.execute(f'PRAGMA table_info("{table}")').fetchall():
        try:
            columns.add(str(row["name"]))
        except Exception:
            columns.add(str(row[1]))
    return columns


def ensure_schema(conn: Any) -> None:
    """Create or validate the canonical action event tables."""
    if conn is None:
        return
    ddls = [
        """
        CREATE TABLE IF NOT EXISTS suite_action(
            action_id TEXT PRIMARY KEY,
            action_type TEXT NOT NULL,
            lane TEXT NOT NULL DEFAULT '',
            tool_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            idempotency_key TEXT NOT NULL DEFAULT '',
            lock_scope TEXT NOT NULL DEFAULT '',
            requested_by TEXT NOT NULL DEFAULT '',
            requested_at TEXT NOT NULL DEFAULT '',
            started_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            finished_at TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}'
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS suite_action_event(
            event_id TEXT PRIMARY KEY,
            action_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            event_name TEXT NOT NULL,
            stage_key TEXT NOT NULL DEFAULT '',
            current_item TEXT NOT NULL DEFAULT '',
            completed_count INTEGER NOT NULL DEFAULT 0,
            total_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            retry_count INTEGER NOT NULL DEFAULT 0,
            duplicate_count INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL DEFAULT 0,
            tokens INTEGER NOT NULL DEFAULT 0,
            error_summary TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS suite_action_outbox(
            outbox_id TEXT PRIMARY KEY,
            topic TEXT NOT NULL,
            key TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TEXT NOT NULL DEFAULT '',
            producer_detail TEXT NOT NULL DEFAULT '{}',
            action_id TEXT NOT NULL DEFAULT '',
            event_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS suite_action_dead_letter(
            dead_letter_id TEXT PRIMARY KEY,
            original_topic TEXT NOT NULL DEFAULT '',
            original_key TEXT NOT NULL DEFAULT '',
            action_id TEXT NOT NULL DEFAULT '',
            event_id TEXT NOT NULL DEFAULT '',
            failure_stage TEXT NOT NULL DEFAULT '',
            error_class TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT '',
            error_context_json TEXT NOT NULL DEFAULT '{}',
            attempts INTEGER NOT NULL DEFAULT 0,
            replay_status TEXT NOT NULL DEFAULT '',
            resolution_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            resolved_at TEXT NOT NULL DEFAULT ''
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS suite_action_lock(
            lock_scope TEXT PRIMARY KEY,
            holder_action_id TEXT NOT NULL DEFAULT '',
            lease_expires_at TEXT NOT NULL DEFAULT '',
            heartbeat_at TEXT NOT NULL DEFAULT '',
            fenced_token INTEGER NOT NULL DEFAULT 0,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        )
        """,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_suite_action_idempotency_key ON suite_action(idempotency_key) WHERE idempotency_key <> ''",
        "CREATE INDEX IF NOT EXISTS ix_suite_action_status_updated ON suite_action(status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_suite_action_lane_updated ON suite_action(lane, updated_at)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_suite_action_event_sequence ON suite_action_event(action_id, sequence)",
        "CREATE INDEX IF NOT EXISTS ix_suite_action_event_created ON suite_action_event(action_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_suite_action_outbox_status ON suite_action_outbox(status, next_attempt_at)",
        "CREATE INDEX IF NOT EXISTS ix_suite_action_dead_letter_action ON suite_action_dead_letter(action_id, created_at)",
    ]
    for ddl in ddls:
        conn.execute(ddl)
    required = {
        "suite_action": {
            "action_id", "action_type", "lane", "tool_id", "status", "idempotency_key", "lock_scope",
            "requested_by", "requested_at", "started_at", "updated_at", "finished_at", "payload_json",
        },
        "suite_action_event": {
            "event_id", "action_id", "sequence", "event_name", "stage_key", "current_item",
            "completed_count", "total_count", "failed_count", "retry_count", "duplicate_count",
            "latency_ms", "cost_usd", "tokens", "error_summary", "metadata_json", "created_at",
        },
        "suite_action_outbox": {
            "outbox_id", "topic", "key", "payload_json", "status", "attempts", "next_attempt_at",
            "producer_detail", "action_id", "event_id", "created_at", "updated_at",
        },
        "suite_action_dead_letter": {
            "dead_letter_id", "original_topic", "original_key", "action_id", "event_id",
            "failure_stage", "error_class", "error_message", "error_context_json", "attempts",
            "replay_status", "resolution_json", "created_at", "resolved_at",
        },
        "suite_action_lock": {
            "lock_scope", "holder_action_id", "lease_expires_at", "heartbeat_at", "fenced_token", "metadata_json",
        },
    }
    for table, expected in required.items():
        missing = expected - _table_columns(conn, table)
        if missing:
            raise ActionEventError(f"{table} exists but is missing required columns: {', '.join(sorted(missing))}")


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


def _event_status(event_name: str, status: str = "") -> str:
    explicit = str(status or "").strip()
    if explicit:
        return {"consumed": "running", "dead_letter": "dead_lettered", "produced": "queued"}.get(explicit, explicit)
    if event_name == "action.requested":
        return "requested"
    if event_name in {"action.queued", "action.retry_scheduled"}:
        return "queued"
    if event_name in {
        "action.lock_acquired",
        "action.started",
        "action.stage_started",
        "action.item_started",
        "action.item_succeeded",
        "action.item_failed",
        "action.heartbeat",
    }:
        return "running"
    if event_name == "action.completed":
        return "completed"
    if event_name == "action.failed":
        return "failed"
    if event_name == "action.dead_lettered":
        return "dead_lettered"
    if event_name == "action.duplicate_suppressed":
        return "duplicate"
    return "running"


def _canonical_stage_key(value: Any, event_name: str = "") -> str:
    raw_value = str(value or "").strip()
    text = str(raw_value or event_name or "").strip().lower().replace("-", "_").replace(" ", "_")
    event = str(event_name or "").strip()
    aliases = {
        "action.requested": "queued",
        "action.queued": "queued",
        "action.lock_acquired": "queued",
        "action.started": "source_scan",
        "sync_child_aichats": "child_sync",
        "child_sync_failed": "child_sync",
        "sync_child": "child_sync",
        "index_append": "father_projection",
        "cost_refresh": "cache_refresh",
        "complete": "done",
        "index_failed": "failed",
        "action.completed": "done",
        "action.failed": "failed",
        "action.dead_lettered": "failed",
    }
    if text in aliases:
        return aliases[text]
    if text in CANONICAL_STAGE_MODEL:
        return text
    if "fetch" in text or "collect" in text or "download" in text:
        return "source_fetch"
    if "scan" in text:
        return "source_scan"
    if "parse" in text or "extract" in text or "index" in text:
        return "parse"
    if "mother" in text or "registry" in text:
        return "mother_register"
    if "father" in text or "projection" in text or "palimpsest" in text:
        return "father_projection"
    if "child" in text or "sync" in text:
        return "child_sync"
    if "cache" in text or "refresh" in text:
        return "cache_refresh"
    if "fail" in text or "dead_letter" in text:
        return "failed"
    if "done" in text or "complete" in text:
        return "done"
    if not raw_value and event in aliases:
        return aliases[event]
    return text or "queued"


def _stage_breakdown(events: list[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    by_stage: dict[str, dict[str, Any]] = {
        stage: {
            "stage": stage,
            "status": "not_started",
            "completed": 0,
            "total": 0,
            "failed": 0,
            "retries": 0,
            "duplicates": 0,
            "event_count": 0,
            "latest_event_name": "",
            "latest_at": "",
            "current_item": "",
            "latency_ms": 0,
            "error_summary": "",
        }
        for stage in CANONICAL_STAGE_MODEL
    }
    for event in events:
        event_name = str(event.get("event_name") or "")
        stage = _canonical_stage_key(event.get("stage_key"), event_name)
        row = by_stage.setdefault(
            stage,
            {
                "stage": stage,
                "status": "not_started",
                "completed": 0,
                "total": 0,
                "failed": 0,
                "retries": 0,
                "duplicates": 0,
                "event_count": 0,
                "latest_event_name": "",
                "latest_at": "",
                "current_item": "",
                "latency_ms": 0,
                "error_summary": "",
            },
        )
        failed = _intish(event.get("failed_count"))
        error_summary = str(event.get("error_summary") or "")
        if event_name in {"action.failed", "action.dead_lettered"} or failed or error_summary:
            status = "failed"
        elif event_name == "action.completed":
            status = "done"
        elif event_name in {"action.requested", "action.queued", "action.lock_acquired"}:
            status = "queued"
        elif event_name in {"action.stage_started", "action.item_started", "action.started", "action.heartbeat"}:
            status = "running"
        else:
            status = "done" if event_name in {"action.item_succeeded"} else "seen"
        row.update({
            "status": status,
            "completed": max(_intish(row.get("completed")), _intish(event.get("completed_count"))),
            "total": max(_intish(row.get("total")), _intish(event.get("total_count"))),
            "failed": max(_intish(row.get("failed")), failed),
            "retries": max(_intish(row.get("retries")), _intish(event.get("retry_count"))),
            "duplicates": max(_intish(row.get("duplicates")), _intish(event.get("duplicate_count"))),
            "latency_ms": max(_intish(row.get("latency_ms")), _intish(event.get("latency_ms"))),
            "event_count": _intish(row.get("event_count")) + 1,
            "latest_event_name": event_name,
            "latest_at": str(event.get("created_at") or row.get("latest_at") or ""),
        })
        if event.get("current_item"):
            row["current_item"] = str(event.get("current_item") or "")[:500]
        if error_summary:
            row["error_summary"] = error_summary[:500]
    stages = list(by_stage.values())
    counts = Counter(str(row.get("status") or "unknown") for row in stages)
    return stages, dict(sorted(counts.items()))


def _latest_event_name(conn: Any, action_id: str) -> str:
    row = conn.execute(
        "SELECT event_name FROM suite_action_event WHERE action_id = ? ORDER BY sequence DESC LIMIT 1",
        (action_id,),
    ).fetchone()
    return str(row["event_name"] if row else "")


def _next_sequence(conn: Any, action_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(sequence), 0) AS seq FROM suite_action_event WHERE action_id = ?",
        (action_id,),
    ).fetchone()
    return int(row["seq"] or 0) + 1


def _outbox_status(producer_detail: Mapping[str, Any] | None) -> str:
    detail = producer_detail if isinstance(producer_detail, Mapping) else {}
    return "produced" if str(detail.get("status") or "") == "producer_acknowledged" else "pending"


def _insert_outbox(
    conn: Any,
    *,
    action_id: str,
    event_id: str,
    event_name: str,
    topic: str,
    key: str,
    payload: Mapping[str, Any],
    producer_detail: Mapping[str, Any] | None,
    created_at: str,
) -> None:
    body = {
        "schema_version": SCHEMA_VERSION,
        "event_name": event_name,
        "action_id": action_id,
        "event_id": event_id,
        "payload": dict(payload),
        "orchestration": {"transport": "postgres_outbox", "kafka_ready": True, "full_kafka_executor": False},
    }
    conn.execute(
        """
        INSERT INTO suite_action_outbox(
            outbox_id, topic, key, payload_json, status, attempts, next_attempt_at,
            producer_detail, action_id, event_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"out_{uuid.uuid4().hex}",
            topic,
            key,
            _json_dumps(body),
            _outbox_status(producer_detail),
            0,
            "",
            _json_dumps(producer_detail or {}),
            action_id,
            event_id,
            created_at,
            created_at,
        ),
    )


def _insert_dead_letter(
    conn: Any,
    *,
    action_id: str,
    event_id: str,
    topic: str,
    key: str,
    stage_key: str,
    error_summary: str,
    metadata: Mapping[str, Any],
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO suite_action_dead_letter(
            dead_letter_id, original_topic, original_key, action_id, event_id,
            failure_stage, error_class, error_message, error_context_json,
            attempts, replay_status, resolution_json, created_at, resolved_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"dlq_{uuid.uuid4().hex}",
            topic,
            key,
            action_id,
            event_id,
            stage_key,
            str(metadata.get("error_class") or ""),
            error_summary[:2000],
            _json_dumps(metadata),
            _intish(metadata.get("attempts")),
            "unresolved",
            "{}",
            created_at,
            "",
        ),
    )


def record_action_event(
    *,
    action_id: str,
    action_type: str,
    lane: str,
    event_name: str,
    status: str = "",
    idempotency_key: str = "",
    lock_scope: str = "",
    tool_id: str = "",
    requested_by: str = "",
    payload: Mapping[str, Any] | None = None,
    stage_key: str = "",
    current_item: str = "",
    completed_count: int = 0,
    total_count: int = 0,
    failed_count: int = 0,
    retry_count: int = 0,
    duplicate_count: int = 0,
    latency_ms: int = 0,
    cost_usd: float = 0.0,
    tokens: int = 0,
    error_summary: str = "",
    metadata: Mapping[str, Any] | None = None,
    topic: str = DEFAULT_TOPIC,
    key: str = "",
    producer_detail: Mapping[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    event_name = str(event_name or "").strip()
    if event_name not in ACTION_EVENT_NAMES:
        raise ActionEventError(f"unsupported action event name: {event_name}")
    action_id = str(action_id or "").strip()
    action_type = str(action_type or "action").strip()
    lane = str(lane or "").strip()
    if not action_id:
        raise ActionEventError("action_id is required")
    body = dict(payload or {})
    meta = dict(metadata or {})
    created_at = utc_now()
    action_status = _event_status(event_name, status)
    started_at = created_at if action_status == "running" or event_name in {"action.lock_acquired", "action.started"} else ""
    finished_at = created_at if action_status in {"completed", "failed", "dead_lettered", "duplicate"} else ""

    def write(target_conn: Any) -> dict[str, Any]:
        ensure_schema(target_conn)
        if event_name in {"action.completed", "action.failed", "action.dead_lettered"}:
            if _latest_event_name(target_conn, action_id) == event_name:
                return {"status": "duplicate_terminal_event", "action_id": action_id, "event_name": event_name}
        target_conn.execute(
            """
            INSERT INTO suite_action(
                action_id, action_type, lane, tool_id, status, idempotency_key, lock_scope,
                requested_by, requested_at, started_at, updated_at, finished_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(action_id) DO UPDATE SET
                action_type = excluded.action_type,
                lane = excluded.lane,
                tool_id = CASE WHEN excluded.tool_id <> '' THEN excluded.tool_id ELSE suite_action.tool_id END,
                status = excluded.status,
                idempotency_key = CASE WHEN excluded.idempotency_key <> '' THEN excluded.idempotency_key ELSE suite_action.idempotency_key END,
                lock_scope = CASE WHEN excluded.lock_scope <> '' THEN excluded.lock_scope ELSE suite_action.lock_scope END,
                requested_by = CASE WHEN excluded.requested_by <> '' THEN excluded.requested_by ELSE suite_action.requested_by END,
                requested_at = COALESCE(NULLIF(suite_action.requested_at, ''), excluded.requested_at),
                started_at = COALESCE(NULLIF(suite_action.started_at, ''), excluded.started_at),
                updated_at = excluded.updated_at,
                finished_at = CASE WHEN excluded.finished_at <> '' THEN excluded.finished_at ELSE suite_action.finished_at END,
                payload_json = CASE WHEN excluded.payload_json <> '{}' THEN excluded.payload_json ELSE suite_action.payload_json END
            """,
            (
                action_id,
                action_type,
                lane,
                tool_id,
                action_status,
                idempotency_key,
                lock_scope,
                requested_by,
                created_at if event_name == "action.requested" else "",
                started_at,
                created_at,
                finished_at,
                _json_dumps(body),
            ),
        )
        sequence = _next_sequence(target_conn, action_id)
        event_id = f"evt_{uuid.uuid4().hex}"
        target_conn.execute(
            """
            INSERT INTO suite_action_event(
                event_id, action_id, sequence, event_name, stage_key, current_item,
                completed_count, total_count, failed_count, retry_count, duplicate_count,
                latency_ms, cost_usd, tokens, error_summary, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                action_id,
                sequence,
                event_name,
                stage_key or event_name,
                current_item,
                _intish(completed_count),
                _intish(total_count),
                _intish(failed_count),
                _intish(retry_count),
                _intish(duplicate_count),
                _intish(latency_ms),
                _floatish(cost_usd),
                _intish(tokens),
                error_summary[:2000],
                _json_dumps(meta),
                created_at,
            ),
        )
        outbox_topic = topic or DEFAULT_TOPIC
        outbox_key = key or action_id
        _insert_outbox(
            target_conn,
            action_id=action_id,
            event_id=event_id,
            event_name=event_name,
            topic=outbox_topic,
            key=outbox_key,
            payload=body,
            producer_detail=producer_detail,
            created_at=created_at,
        )
        if event_name == "action.dead_lettered" or action_status == "dead_lettered":
            _insert_dead_letter(
                target_conn,
                action_id=action_id,
                event_id=event_id,
                topic=outbox_topic,
                key=outbox_key,
                stage_key=stage_key or event_name,
                error_summary=error_summary,
                metadata=meta,
                created_at=created_at,
            )
        return {
            "status": "recorded",
            "action_id": action_id,
            "event_id": event_id,
            "event_name": event_name,
            "sequence": sequence,
            "transport": "postgres_outbox",
            "kafka_ready": True,
            "full_kafka_executor": False,
        }

    if conn is not None:
        return write(conn)
    with _postgres_conn() as target_conn:
        if target_conn is None:
            return {"status": "skipped", "reason": "postgres_disabled_or_not_configured"}
        return write(target_conn)


def _queue_event_counts(event: Mapping[str, Any]) -> dict[str, int]:
    payload = event.get("payload") if isinstance(event.get("payload"), Mapping) else {}
    duplicates = _intish(payload.get("duplicate_count") or payload.get("duplicates"))
    if str(event.get("status") or "") == "duplicate" and duplicates == 0:
        duplicates = 1
    return {
        "completed_count": _intish(payload.get("completed_count") or payload.get("completed") or payload.get("done")),
        "total_count": _intish(payload.get("total_count") or payload.get("total") or payload.get("limit") or payload.get("row_count")),
        "failed_count": _intish(payload.get("failed_count") or payload.get("failures") or payload.get("failed_items")),
        "retry_count": _intish(payload.get("retry_count") or payload.get("retries")),
        "duplicate_count": duplicates,
    }


def record_queue_event(
    event: Mapping[str, Any],
    *,
    event_name: str,
    status: str = "",
    metadata: Mapping[str, Any] | None = None,
    error_summary: str = "",
    conn: Any | None = None,
) -> dict[str, Any]:
    payload = event.get("payload") if isinstance(event.get("payload"), Mapping) else {}
    delivery = event.get("delivery") if isinstance(event.get("delivery"), Mapping) else {}
    kafka = delivery.get("kafka") if isinstance(delivery.get("kafka"), Mapping) else {}
    meta = {
        "schema_version": SCHEMA_VERSION,
        "queue_event_status": event.get("status"),
        "delivery": delivery,
        **dict(metadata or {}),
    }
    return record_action_event(
        action_id=str(event.get("action_id") or ""),
        action_type=str(event.get("action_type") or "action"),
        lane=str(event.get("lane") or event.get("type") or payload.get("lane") or payload.get("type") or ""),
        event_name=event_name,
        status=status or str(event.get("status") or ""),
        idempotency_key=str(event.get("idempotency_key") or ""),
        lock_scope=str(event.get("lock_scope") or ""),
        requested_by=str(payload.get("requested_by") or "read_api"),
        payload=payload,
        stage_key=str(payload.get("stage_key") or event_name),
        current_item=str(payload.get("current_item") or payload.get("run_id") or payload.get("direct_action_id") or ""),
        error_summary=error_summary or str(event.get("dead_letter_reason") or event.get("error") or ""),
        metadata=meta,
        topic=str(os.environ.get("SUITE_ACTION_QUEUE_TOPIC") or DEFAULT_TOPIC),
        key=str(event.get("action_id") or ""),
        producer_detail=kafka,
        conn=conn,
        **_queue_event_counts(event),
    )


def find_action_by_idempotency(idempotency_key: str, *, conn: Any | None = None) -> dict[str, Any] | None:
    key = str(idempotency_key or "").strip()
    if not key:
        return None

    def query(target_conn: Any) -> dict[str, Any] | None:
        ensure_schema(target_conn)
        row = target_conn.execute(
            "SELECT * FROM suite_action WHERE idempotency_key = ? ORDER BY updated_at DESC LIMIT 1",
            (key,),
        ).fetchone()
        return _row_dict(row) if row else None

    if conn is not None:
        return query(conn)
    with _postgres_conn() as target_conn:
        if target_conn is None:
            return None
        return query(target_conn)


def _progress_from_action(action: Mapping[str, Any], events: list[Mapping[str, Any]]) -> dict[str, Any]:
    payload = _json_loads(action.get("payload_json"), {})
    if not isinstance(payload, dict):
        payload = {}
    latest = dict(events[-1]) if events else {}
    status = str(action.get("status") or "")
    action_id = str(action.get("action_id") or "")
    subject_action_id = str(payload.get("direct_action_id") or payload.get("action_json_id") or action_id)
    completed = _intish(latest.get("completed_count") or payload.get("completed_count") or payload.get("completed"))
    total = _intish(latest.get("total_count") or payload.get("total_count") or payload.get("total") or payload.get("limit") or payload.get("row_count"))
    failed = _intish(latest.get("failed_count") or payload.get("failed_count") or payload.get("failures") or payload.get("failed_items"))
    retries = _intish(latest.get("retry_count") or payload.get("retry_count") or payload.get("retries"))
    duplicates = _intish(latest.get("duplicate_count") or payload.get("duplicate_count") or payload.get("duplicates"))
    error_summary = str(latest.get("error_summary") or payload.get("error_summary") or payload.get("error") or "")
    if error_summary and failed == 0:
        failed = 1
    event_names = [str(row.get("event_name") or "") for row in events]
    stages, stage_counts = _stage_breakdown(events)
    raw_stage_key = str(latest.get("stage_key") or latest.get("event_name") or status)
    stage = _canonical_stage_key(raw_stage_key, str(latest.get("event_name") or ""))
    updated_at = str(action.get("updated_at") or latest.get("created_at") or action.get("requested_at") or "")
    return {
        "schema_version": PROGRESS_SCHEMA_VERSION,
        "action_id": action_id,
        "subject_action_id": subject_action_id,
        "action_type": str(action.get("action_type") or "action"),
        "lane": str(action.get("lane") or payload.get("lane") or payload.get("type") or ""),
        "tool_id": str(action.get("tool_id") or payload.get("tool_id") or ""),
        "status": status,
        "stage": stage,
        "stage_key": stage,
        "raw_stage_key": raw_stage_key,
        "current_item": str(latest.get("current_item") or payload.get("current_item") or payload.get("run_id") or subject_action_id),
        "completed": completed,
        "total": total,
        "failed": failed,
        "retries": retries,
        "duplicates": duplicates,
        "counts": {"completed": completed, "total": total, "failed": failed, "retries": retries, "duplicates": duplicates},
        "latency": {"ms": _intish(latest.get("latency_ms")), "source": "suite_action_event"},
        "latency_ms": _intish(latest.get("latency_ms")),
        "cost_usd": _floatish(latest.get("cost_usd")),
        "tokens": _intish(latest.get("tokens")),
        "failures": {"count": failed, "summary": error_summary[:500]},
        "requested_at": str(action.get("requested_at") or ""),
        "started_at": str(action.get("started_at") or ""),
        "updated_at": updated_at,
        "finished_at": str(action.get("finished_at") or ""),
        "payload": payload,
        "event_count": len(events),
        "event_names": event_names,
        "canonical_stage_model": list(CANONICAL_STAGE_MODEL),
        "stages": stages,
        "stage_counts": stage_counts,
        "latest_event_id": str(latest.get("event_id") or ""),
        "latest_event_name": str(latest.get("event_name") or ""),
        "orchestration": {
            "transport": "postgres_outbox",
            "kafka_ready": True,
            "full_kafka_executor": False,
            "source": "suite_action/suite_action_event/suite_action_outbox",
            "note": "Canonical Postgres action event/outbox rows are ready for Kafka-compatible replay; no Kafka executor is asserted.",
        },
    }


def fetch_action_progress(*, action_id: str = "", limit: int = 50, conn: Any | None = None) -> list[dict[str, Any]]:
    requested = str(action_id or "").strip()
    max_rows = max(1, min(int(limit or 50), 500))

    def query(target_conn: Any) -> list[dict[str, Any]]:
        ensure_schema(target_conn)
        if requested:
            rows = target_conn.execute(
                """
                SELECT * FROM suite_action
                WHERE action_id = ? OR payload_json LIKE ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (requested, f"%{requested}%", max_rows),
            ).fetchall()
        else:
            rows = target_conn.execute("SELECT * FROM suite_action ORDER BY updated_at DESC LIMIT ?", (max_rows,)).fetchall()
        actions = [_row_dict(row) for row in rows]
        if not actions:
            return []
        events_by_action: dict[str, list[dict[str, Any]]] = {}
        for action in actions:
            action_id_value = str(action.get("action_id") or "")
            event_rows = target_conn.execute(
                "SELECT * FROM suite_action_event WHERE action_id = ? ORDER BY sequence ASC",
                (action_id_value,),
            ).fetchall()
            events_by_action[action_id_value] = [_row_dict(row) for row in event_rows]
        progress = [_progress_from_action(action, events_by_action.get(str(action.get("action_id") or ""), [])) for action in actions]
        if requested:
            progress = [
                row for row in progress
                if row.get("action_id") == requested or row.get("subject_action_id") == requested
            ]
        return progress

    if conn is not None:
        return query(conn)
    with _postgres_conn() as target_conn:
        if target_conn is None:
            return []
        return query(target_conn)


def status_payload() -> dict[str, Any]:
    if not postgres_enabled():
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "disabled",
            "reason": "postgres_disabled_or_not_configured",
            "required_event_names": list(REQUIRED_ACTION_EVENT_NAMES),
        }
    with _postgres_conn() as conn:
        if conn is None:
            return {"schema_version": SCHEMA_VERSION, "status": "disabled"}
        ensure_schema(conn)
        counts: dict[str, int] = {}
        for row in conn.execute("SELECT status, COUNT(*) AS count FROM suite_action GROUP BY status").fetchall():
            counts[str(row["status"])] = int(row["count"] or 0)
        outbox_counts: dict[str, int] = {}
        for row in conn.execute("SELECT status, COUNT(*) AS count FROM suite_action_outbox GROUP BY status").fetchall():
            outbox_counts[str(row["status"])] = int(row["count"] or 0)
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "ok",
            "transport": "postgres_outbox",
            "kafka_ready": True,
            "full_kafka_executor": False,
            "action_counts": counts,
            "outbox_counts": outbox_counts,
            "required_event_names": list(REQUIRED_ACTION_EVENT_NAMES),
        }
