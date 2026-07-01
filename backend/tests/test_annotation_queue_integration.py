"""Smoke test for annotation run queue integration without paid annotation.

Run:  python3 backend/tests/test_annotation_queue_integration.py
"""
from __future__ import annotations

import contextlib
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.api import read_api  # noqa: E402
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
def patched_queue_and_thread():
    old_kafka = action_queue.try_kafka_emit
    old_thread = read_api.threading.Thread
    old_threads = dict(read_api.ANNOTATION_THREADS)
    started: list[dict[str, Any]] = []

    class FakeThread:
        def __init__(self, *, target, args, daemon: bool, name: str):  # noqa: ANN001
            self.target = target
            self.args = args
            self.daemon = daemon
            self.name = name
            self._alive = False

        def start(self) -> None:
            self._alive = True
            started.append({"name": self.name, "args": self.args})

        def is_alive(self) -> bool:
            return self._alive

    action_queue.try_kafka_emit = lambda event: {"status": "disabled", "reason": "unit_test"}  # type: ignore[assignment]
    read_api.threading.Thread = FakeThread  # type: ignore[assignment]
    read_api.ANNOTATION_THREADS.clear()
    try:
        yield started
    finally:
        action_queue.try_kafka_emit = old_kafka  # type: ignore[assignment]
        read_api.threading.Thread = old_thread  # type: ignore[assignment]
        read_api.ANNOTATION_THREADS.clear()
        read_api.ANNOTATION_THREADS.update(old_threads)


def test_annotation_run_writes_action_event_without_running_worker() -> None:
    with temp_queue(), patched_queue_and_thread() as started:
        status, payload = read_api.annotation_run_post(
            {"type": "x", "mode": "real", "limit": 2, "run_id": "unit-annotation-queue"}
        )
        queue_status = action_queue.queue_status()
        latest = list(action_queue.latest_events().values())
        check("annotation run accepted", status == 202 and payload["status"] == "started", str(payload))
        check("fake worker was scheduled once", len(started) == 1 and started[0]["name"] == "suite-annotation-x", str(started))
        check("queue status has one queued action", queue_status["counts"]["queued"] == 1, str(queue_status))
        check("queue event is annotation.run", len(latest) == 1 and latest[0]["action_type"] == "annotation.run", str(latest))
        check("queue event carries local cap target", latest[0]["payload"]["limit"] == 2 and latest[0]["payload"]["paid_calls_planned"] is True, str(latest[0]))


def test_duplicate_active_lane_does_not_enqueue_second_event() -> None:
    with temp_queue(), patched_queue_and_thread():
        first_status, first_payload = read_api.annotation_run_post(
            {"type": "x", "mode": "real", "limit": 1, "run_id": "unit-annotation-queue-a"}
        )
        second_status, second_payload = read_api.annotation_run_post(
            {"type": "x", "mode": "real", "limit": 1, "run_id": "unit-annotation-queue-b"}
        )
        queue_status = action_queue.queue_status()
        check("first active lane starts", first_status == 202, str(first_payload))
        check("second active lane is rejected before queue", second_status == 200 and second_payload["status"] == "already_running", str(second_payload))
        check("only one queued action exists", queue_status["counts"]["queued"] == 1, str(queue_status))


if __name__ == "__main__":
    test_annotation_run_writes_action_event_without_running_worker()
    test_duplicate_active_lane_does_not_enqueue_second_event()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
