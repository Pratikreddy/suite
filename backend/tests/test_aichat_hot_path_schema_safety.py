#!/usr/bin/env python3
"""Regression checks for AI-chat pull schema safety.

These tests protect the incident where a normal AI-chat pull tried to run
schema DDL and deadlocked with another writer. Explicit schema repair is still
allowed, but only through the operator path.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def check(name: str, condition: bool, detail: str = "") -> None:
    if not condition:
        raise AssertionError(f"FAIL {name}: {detail}")
    print(f"PASS  {name}")


def manager_pull_block() -> str:
    text = read("backend/sync/manager.py")
    start = text.index("def aichat_pull_sync")
    end = text.index("\ndef main", start)
    return text[start:end]


def test_normal_aichat_sync_uses_read_only_schema_validation() -> None:
    text = read("backend/children/aichats/sync.py")
    check(
        "run_sync validates schema with repair false",
        "ensure_aichat_schema(conn, repair=False)" in text,
    )
    check(
        "repair schema flag is operator-only",
        "if args.repair_schema and not args.typed_ready" in text,
    )
    check(
        "repair schema message tells operator to run while idle",
        "--typed-ready --repair-schema --json` while writers are idle" in text,
    )


def test_action_pull_command_cannot_request_schema_repair() -> None:
    block = manager_pull_block()
    check("aichat action invokes child sync script", "backend\" / \"children\" / \"aichats\" / \"sync.py" in block)
    check("aichat action does not pass typed-ready", "--typed-ready" not in block)
    check("aichat action does not pass repair-schema", "--repair-schema" not in block)


def test_live_confidence_gate_contains_schema_safety_gate() -> None:
    text = read("backend/tools/suite_confidence_gate.py")
    check("confidence gate has aichat schema safety gate", "aichat_hot_path_schema_gate()" in text)
    check("confidence gate checks repair false", "run_sync_uses_repair_false" in text)
    check("confidence gate checks latest success after deadlock", "post_deadlock_success_exists" in text)


if __name__ == "__main__":
    test_normal_aichat_sync_uses_read_only_schema_validation()
    test_action_pull_command_cannot_request_schema_repair()
    test_live_confidence_gate_contains_schema_safety_gate()
