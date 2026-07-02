"""Unit tests for the Suite action queue.

Run:  python3 backend/tests/test_action_queue.py
"""
from __future__ import annotations

import contextlib
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.sync import action_queue  # noqa: E402

PASS, FAIL = 0, 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {label}")
    else:
        FAIL += 1
        print(f"FAIL  {label}  {detail}")


@contextlib.contextmanager
def temp_queue():
    old_queue = os.environ.get("SUITE_ACTION_QUEUE_PATH")
    old_locks = os.environ.get("SUITE_ACTION_LOCK_DIR")
    old_postgres = os.environ.get("SUITE_ACTION_EVENTS_DISABLE_POSTGRES")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.environ["SUITE_ACTION_QUEUE_PATH"] = str(root / "queue.jsonl")
        os.environ["SUITE_ACTION_LOCK_DIR"] = str(root / "locks")
        os.environ["SUITE_ACTION_EVENTS_DISABLE_POSTGRES"] = "1"
        try:
            yield root / "queue.jsonl"
        finally:
            if old_queue is None:
                os.environ.pop("SUITE_ACTION_QUEUE_PATH", None)
            else:
                os.environ["SUITE_ACTION_QUEUE_PATH"] = old_queue
            if old_locks is None:
                os.environ.pop("SUITE_ACTION_LOCK_DIR", None)
            else:
                os.environ["SUITE_ACTION_LOCK_DIR"] = old_locks
            if old_postgres is None:
                os.environ.pop("SUITE_ACTION_EVENTS_DISABLE_POSTGRES", None)
            else:
                os.environ["SUITE_ACTION_EVENTS_DISABLE_POSTGRES"] = old_postgres


@contextlib.contextmanager
def patched_kafka(status: str = "disabled"):
    old = action_queue.try_kafka_emit
    action_queue.try_kafka_emit = lambda event: {"status": status, "reason": "unit_test"}  # type: ignore[assignment]
    try:
        yield
    finally:
        action_queue.try_kafka_emit = old  # type: ignore[assignment]


def test_event_schema_defaults() -> None:
    event = action_queue.build_event(
        action_type="annotation.run",
        lane="x",
        payload={"run_id": "r1", "limit": 2},
    )
    errors = action_queue.validate_event(event)
    check("event schema validates", errors == [], str(errors))
    check("event has action id", str(event["action_id"]).startswith("act_"), str(event))
    check("event has lane lock scope", event["lock_scope"] == "lane:x:action:annotation.run:run:r1", str(event))
    check("event carries type alias", event["type"] == "x", str(event))
    progress = action_queue.action_progress_from_event(event)
    check("event progress contract labels queue scope", progress["schema_version"] == "suite-action-progress-v1", str(progress))
    check("event progress carries planned count", progress["counts"]["planned"] == 2, str(progress))


def test_produce_idempotency_and_status() -> None:
    with temp_queue(), patched_kafka("producer_acknowledged"):
        first = action_queue.produce_event(
            action_type="annotation.run",
            lane="x",
            payload={"run_id": "r1", "limit": 1},
            idempotency_key="ann:x:r1",
        )
        second = action_queue.produce_event(
            action_type="annotation.run",
            lane="x",
            payload={"run_id": "r1", "limit": 1},
            idempotency_key="ann:x:r1",
        )
        third = action_queue.produce_event(
            action_type="annotation.run",
            lane="x",
            payload={"run_id": "r1", "limit": 1},
            idempotency_key="ann:x:r1",
        )
        status = action_queue.queue_status()
        check("first produce queues action", first["status"] == "queued", str(first))
        check("duplicate idempotency is suppressed", second["status"] == "duplicate", str(second))
        check("repeated duplicate points at original action", third["action_id"] == first["action_id"], str(third))
        check("status tracks duplicate terminal actions", status["counts"]["duplicate"] == 2, str(status))
        check("status keeps original queued once", status["counts"]["queued"] == 1, str(status))


def test_drain_consumes_without_executor() -> None:
    with temp_queue(), patched_kafka():
        queued = action_queue.produce_event(
            action_type="sync.table",
            lane="media",
            payload={"table": "media"},
            idempotency_key="sync:media:1",
        )
        drain = action_queue.drain_local(limit=5)
        status = action_queue.queue_status()
        check("drain consumes one queued action", drain["consumed"] == 1, str(drain))
        check("drain is executor-safe", "paid annotation was not run" in drain["safety"], str(drain))
        check("status marks consumed", status["counts"]["consumed"] == 1 and status["counts"]["queued"] == 0, str(status))
        check("drained action id matches", drain["drained"][0]["action_id"] == queued["action_id"], str(drain))


def test_lock_conflict_leaves_action_queued() -> None:
    with temp_queue(), patched_kafka():
        action_queue.produce_event(
            action_type="sync.table",
            lane="media",
            payload={"table": "media"},
            idempotency_key="sync:media:locked",
            lock_scope="lane:media:locked",
        )
        with action_queue.action_lock("lane:media:locked", blocking=False) as lock:
            check("test lock acquired", bool(lock.get("acquired")), str(lock))
            drain = action_queue.drain_local(limit=1)
        status = action_queue.queue_status()
        check("drain reports lock conflict", drain["lock_conflicts"] == 1 and drain["consumed"] == 0, str(drain))
        check("locked action remains queued", status["counts"]["queued"] == 1, str(status))


def test_mark_event_status_appends_lifecycle_update() -> None:
    with temp_queue(), patched_kafka():
        queued = action_queue.produce_event(
            action_type="annotation.run",
            lane="x",
            payload={"run_id": "r2", "limit": 1},
            idempotency_key="ann:x:r2",
        )
        marked = action_queue.mark_event_status(
            str(queued["action_id"]),
            "consumed",
            consumer={"component": "unit-test"},
            result={"ok": True},
        )
        status = action_queue.queue_status()
        latest = action_queue.latest_events().get(str(queued["action_id"]), {})
        check("mark_event_status updates existing action", marked["status"] == "updated", str(marked))
        check("latest event is consumed", latest.get("status") == "consumed", str(latest))
        check("queue status sees consumed not queued", status["counts"]["consumed"] == 1 and status["counts"]["queued"] == 0, str(status))
        check("queue status exposes action progress rows", status["actions"][0]["action_id"] == queued["action_id"], str(status))


def test_duplicate_suppression_on_live_postgres() -> None:
    """Regression: the dup_* marker row must not re-claim the idempotency key.

    The other tests here set SUITE_ACTION_EVENTS_DISABLE_POSTGRES=1, which is
    exactly how the live crash (ux_suite_action_idempotency_key violation on
    the duplicate-suppressed marker) slipped past 22 green checks. This one
    keeps Postgres enabled and uses a unique key so reruns stay idempotent.
    """
    import uuid as _uuid

    key = f"unit:dup-pg:{_uuid.uuid4().hex[:12]}"
    with patched_kafka("skipped"):
        first = action_queue.produce_event(
            action_type="proof.noop", lane="suite_system",
            payload={"run_id": key}, idempotency_key=key,
        )
        second = action_queue.produce_event(
            action_type="proof.noop", lane="suite_system",
            payload={"run_id": key}, idempotency_key=key,
        )
    check("pg first produce queues", first["status"] == "queued", str(first["status"]))
    check("pg duplicate is suppressed not crashed", second["status"] == "duplicate", str(second["status"]))
    check("pg duplicate points at original", second["action_id"] == first["action_id"], str(second["action_id"]))
    marker = second.get("event", {})
    check("pg marker does not claim idempotency key", marker.get("idempotency_key") == "", str(marker.get("idempotency_key")))


if __name__ == "__main__":
    test_event_schema_defaults()
    test_produce_idempotency_and_status()
    test_drain_consumes_without_executor()
    test_lock_conflict_leaves_action_queued()
    test_mark_event_status_appends_lifecycle_update()
    test_duplicate_suppression_on_live_postgres()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
