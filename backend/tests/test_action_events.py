from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.sync import action_events, action_queue  # noqa: E402


def memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def test_queue_event_writes_action_events_and_outbox() -> None:
    conn = memory_conn()
    event = action_queue.build_event(
        action_type="aichat-local-pull",
        lane="aichats",
        payload={"direct_action_id": "aichat-local-pull-test", "limit": 3},
        idempotency_key="unit:aichat",
        lock_scope="lane:aichats:action:aichat-local-pull",
    )

    requested = action_events.record_queue_event(event, event_name="action.requested", status="requested", conn=conn)
    queued = {
        **event,
        "status": "queued",
        "delivery": {"kafka": {"status": "producer_acknowledged"}, "local_jsonl": {"status": "written"}},
    }
    action_events.record_queue_event(queued, event_name="action.queued", status="queued", conn=conn)
    progress = action_events.fetch_action_progress(conn=conn)

    assert requested["transport"] == "postgres_outbox"
    assert progress[0]["action_id"] == event["action_id"]
    assert progress[0]["subject_action_id"] == "aichat-local-pull-test"
    assert progress[0]["total"] == 3
    assert progress[0]["orchestration"]["kafka_ready"] is True
    assert progress[0]["orchestration"]["full_kafka_executor"] is False
    assert progress[0]["orchestration"]["transport"] == "postgres_outbox"
    assert conn.execute("SELECT COUNT(*) AS c FROM suite_action_outbox").fetchone()["c"] == 2


def test_dead_letter_rows_and_terminal_dedupe() -> None:
    conn = memory_conn()
    event = action_queue.build_event(
        action_type="annotation.run",
        lane="x",
        payload={"run_id": "ann-unit", "limit": 1},
        idempotency_key="unit:ann",
        lock_scope="lane:x:action:annotation.run",
    )

    action_events.record_queue_event(event, event_name="action.requested", status="requested", conn=conn)
    failed = action_events.record_queue_event(
        {**event, "status": "dead_letter"},
        event_name="action.dead_lettered",
        status="dead_letter",
        error_summary="unit failure",
        conn=conn,
    )
    duplicate = action_events.record_queue_event(
        {**event, "status": "dead_letter"},
        event_name="action.dead_lettered",
        status="dead_letter",
        error_summary="unit failure again",
        conn=conn,
    )
    progress = action_events.fetch_action_progress(action_id=event["action_id"], conn=conn)

    assert failed["status"] == "recorded"
    assert duplicate["status"] == "duplicate_terminal_event"
    assert progress[0]["status"] == "dead_lettered"
    assert progress[0]["failed"] == 1
    assert progress[0]["failures"]["summary"] == "unit failure"
    assert conn.execute("SELECT COUNT(*) AS c FROM suite_action_dead_letter").fetchone()["c"] == 1
