"""Regression checks for stale annotation run ledgers.

Run:  python3 backend/tests/test_annotation_run_stale_status.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "children" / "_shared"))

import annotation  # type: ignore  # noqa: E402


FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"PASS  {label}")
    else:
        print(f"FAIL  {label}: {detail}")
        FAILURES.append(label)


def write_events(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text("\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n", encoding="utf-8")


def with_temp_ledger(rows: list[dict[str, object]]) -> dict[str, object]:
    old_path = annotation.RUN_LEDGER_PATH
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run-ledger.jsonl"
            write_events(path, rows)
            annotation.RUN_LEDGER_PATH = path
            return annotation.run_status("ann-test")
    finally:
        annotation.RUN_LEDGER_PATH = old_path


def test_old_incomplete_run_is_stale() -> None:
    old_ts = (datetime.now(UTC) - timedelta(hours=3)).isoformat(timespec="seconds")
    status = with_temp_ledger([
        {"run_id": "ann-test", "type": "x", "mode": "real", "event": "run_start", "planned_rows": 2, "ts": old_ts},
        {"run_id": "ann-test", "type": "x", "mode": "real", "event": "row_start", "row_id": "item:1", "ts": old_ts},
    ])
    check("old incomplete run is stale", status.get("stale") is True, str(status))
    check("old incomplete run is terminal for UI", status.get("complete") is True, str(status))
    check("old incomplete run has blocked reason", "stale run log" in str(status.get("blocked_reason") or ""), str(status))


def test_recent_incomplete_run_stays_running() -> None:
    recent_ts = (datetime.now(UTC) - timedelta(minutes=5)).isoformat(timespec="seconds")
    status = with_temp_ledger([
        {"run_id": "ann-test", "type": "x", "mode": "real", "event": "run_start", "planned_rows": 2, "ts": recent_ts},
        {"run_id": "ann-test", "type": "x", "mode": "real", "event": "row_start", "row_id": "item:1", "ts": recent_ts},
    ])
    check("recent incomplete run is not stale", status.get("stale") is False, str(status))
    check("recent incomplete run is not terminal", status.get("complete") is False, str(status))


def test_complete_run_is_not_stale() -> None:
    old_ts = (datetime.now(UTC) - timedelta(hours=3)).isoformat(timespec="seconds")
    status = with_temp_ledger([
        {"run_id": "ann-test", "type": "x", "mode": "real", "event": "run_start", "planned_rows": 1, "ts": old_ts},
        {"run_id": "ann-test", "type": "x", "mode": "real", "event": "run_complete", "annotated": 1, "failed": 0, "spend_usd": 0.1, "ts": old_ts},
    ])
    check("complete run is not stale", status.get("stale") is False, str(status))
    check("complete run remains terminal", status.get("complete") is True, str(status))


if __name__ == "__main__":
    test_old_incomplete_run_is_stale()
    test_recent_incomplete_run_stays_running()
    test_complete_run_is_not_stale()
    if FAILURES:
        raise SystemExit(1)
