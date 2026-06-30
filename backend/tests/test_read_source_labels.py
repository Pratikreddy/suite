"""Source-label contract tests for child-detail read API endpoints.

Run:  python3 backend/tests/test_read_source_labels.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.api import read_api as m  # noqa: E402

PASS, FAIL = 0, 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {label}")
    else:
        FAIL += 1
        print(f"FAIL  {label}  {detail}")


def require_child_contract(label: str, payload: dict[str, Any]) -> None:
    contract = payload.get("source_contract") if isinstance(payload.get("source_contract"), dict) else {}
    check(f"{label} has child source_label", payload.get("source_label") == m.CHILD_SOURCE_LABEL, str(payload.get("source_label")))
    check(f"{label} has surface_kind", bool(payload.get("surface_kind")), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} has source_contract", bool(contract), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} contract names father", contract.get("father_table") == "palimpsest", str(contract))
    check(f"{label} contract names mother", contract.get("mother_table") == "suite_data_registry", str(contract))
    check(f"{label} has exception_reason", bool(payload.get("exception_reason")), json.dumps(payload, sort_keys=True)[:240])


def require_product_contract(label: str, payload: dict[str, Any]) -> None:
    contract = payload.get("source_contract") if isinstance(payload.get("source_contract"), dict) else {}
    check(f"{label} has product source_label", payload.get("source_label") == m.PRODUCT_SOURCE_LABEL, str(payload.get("source_label")))
    check(f"{label} has product surface_kind", bool(payload.get("surface_kind")), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} has product source_contract", bool(contract), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} product contract names father", contract.get("father_table") == "palimpsest", str(contract))
    check(f"{label} product contract names mother", contract.get("mother_table") == "suite_data_registry", str(contract))


def patch_attr(patches: list[tuple[Any, str, Any]], obj: Any, name: str, value: Any) -> None:
    patches.append((obj, name, getattr(obj, name)))
    setattr(obj, name, value)


def restore(patches: list[tuple[Any, str, Any]]) -> None:
    for obj, name, value in reversed(patches):
        setattr(obj, name, value)


def make_aichat_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE aichats(
            aichat_id TEXT,
            palimpsest_id TEXT,
            title TEXT,
            summary TEXT,
            source_record_id TEXT,
            event_at TEXT,
            happened_at TEXT,
            created_at TEXT,
            row_type TEXT,
            source_lane_id TEXT,
            source_provider TEXT,
            aichat_chat_id TEXT,
            source_chat_id TEXT,
            source_conversation_id TEXT,
            source_session_id TEXT,
            source_thread_id TEXT,
            source_message_id TEXT,
            source_parent_message_id TEXT,
            source_turn_id TEXT,
            source_row_number INTEGER,
            role TEXT,
            model TEXT,
            content_text TEXT,
            conversation_text TEXT,
            tool_name TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            reasoning_tokens INTEGER,
            cached_input_tokens INTEGER,
            tool_tokens INTEGER,
            total_tokens INTEGER,
            sync_status TEXT
        )
        """
    )
    conn.execute(
        """
        INSERT INTO aichats(
            aichat_id, palimpsest_id, title, summary, source_record_id, event_at,
            row_type, source_lane_id, source_provider, aichat_chat_id, source_chat_id,
            source_message_id, source_row_number, role, model, content_text,
            input_tokens, output_tokens, total_tokens, sync_status
        )
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            "a1",
            "p1",
            "Thread title",
            "Thread summary",
            "msg-1",
            "2026-06-30T01:00:00+00:00",
            "message",
            "codex_local",
            "codex",
            "chat-1",
            "chat-1",
            "m1",
            1,
            "user",
            "gpt-test",
            "hello from a child detail row",
            3,
            4,
            7,
            "active",
        ),
    )
    conn.execute(
        """
        INSERT INTO aichats(
            aichat_id, palimpsest_id, title, summary, source_record_id, event_at,
            row_type, source_lane_id, source_provider, aichat_chat_id, source_chat_id,
            source_message_id, source_row_number, role, model, total_tokens, sync_status
        )
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            "a2",
            "p1",
            "Thread title",
            "Thread summary",
            "usage-1",
            "2026-06-30T01:00:01+00:00",
            "token_receipt",
            "codex_local",
            "codex",
            "chat-1",
            "chat-1",
            "m1",
            2,
            "assistant",
            "gpt-test",
            7,
            "active",
        ),
    )
    return conn


def test_ai_usage_source_contract() -> None:
    conn = make_aichat_conn()
    patches: list[tuple[Any, str, Any]] = []
    try:
        patch_attr(patches, m.suite_db, "is_postgres", lambda: True)
        patch_attr(patches, m.suite_db, "connect_postgres", lambda: conn)
        payload = m.ai_period_usage_payload({})
    finally:
        restore(patches)
        conn.close()
    require_child_contract("ai usage", payload)
    check("ai usage keeps totals", payload.get("totals", {}).get("records") == 2, json.dumps(payload.get("totals", {})))


def test_aichat_thread_source_contracts() -> None:
    conn = make_aichat_conn()
    patches: list[tuple[Any, str, Any]] = []
    try:
        patch_attr(patches, m, "db_connect", lambda: conn)
        recent = m.aichat_recent_threads_payload({"limit": ["5"]})
        status, thread = m.aichat_thread_payload("chat-1", {"limit": ["10"]})
    finally:
        restore(patches)
        conn.close()
    require_child_contract("aichat recent threads", recent)
    check("aichat recent keeps threads", bool(recent.get("threads")), json.dumps(recent, sort_keys=True)[:240])
    require_child_contract("aichat thread", thread)
    check("aichat thread status ok", status == 200, str(status))
    check("aichat thread keeps messages", bool(thread.get("messages")), json.dumps(thread, sort_keys=True)[:240])


def test_tool_source_contract() -> None:
    patches: list[tuple[Any, str, Any]] = []
    try:
        patch_attr(patches, m.suite_db, "is_postgres", lambda: True)
        patch_attr(
            patches,
            m,
            "_tool_payload_postgres",
            lambda tool, requested_tool=None, *, detail=False, params=None: {
                "tool": requested_tool or tool,
                "plain_what": "test tool payload",
                "latency": {"source": "fake"},
            },
        )
        payload = m.tool_payload("aichat")
    finally:
        restore(patches)
    require_child_contract("tool payload", payload)
    check("tool payload keeps tool key", payload.get("tool") == "aichat", json.dumps(payload, sort_keys=True)[:240])


class FakeRows:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows


class FakePostgresConn:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def __enter__(self) -> "FakePostgresConn":
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def execute(self, _sql: str, _values: Any = None) -> FakeRows:
        return FakeRows(self.rows)


def make_activity_row(idx: int) -> dict[str, Any]:
    return {
        "item_id": f"p{idx}",
        "item_type": "meeting",
        "item_title": f"Meeting {idx}",
        "item_summary": "summary",
        "item_status": "active",
        "source_name": "meeting",
        "source_path": "",
        "source_id": f"s{idx}",
        "happened_at": f"2026-06-30T0{idx}:00:00+00:00",
        "captured_at": "",
        "body_preview": "",
        "word_count": 0,
        "tags_json": "[]",
        "links_json": "[]",
    }


def test_activity_limit_metadata() -> None:
    patches: list[tuple[Any, str, Any]] = []
    rows = [make_activity_row(1), make_activity_row(2), make_activity_row(3)]
    try:
        patch_attr(patches, m.suite_db, "is_postgres", lambda: True)
        patch_attr(patches, m.suite_db, "connect_postgres", lambda: FakePostgresConn(rows))
        payload = m.activities_payload({"limit": ["2"]})
    finally:
        restore(patches)
    require_product_contract("activities", payload)
    check("activities applies requested limit", len(payload.get("activities") or []) == 2, json.dumps(payload, sort_keys=True)[:240])
    check("activities reports has_more", payload.get("has_more") is True, json.dumps(payload, sort_keys=True)[:240])
    check("activities reports cap metadata", payload.get("requested_limit") == 2 and payload.get("max_limit") == m.ACTIVITY_QUERY_LIMIT_MAX, json.dumps(payload, sort_keys=True)[:240])


def test_finance_preview_limit_metadata() -> None:
    patches: list[tuple[Any, str, Any]] = []
    try:
        patch_attr(
            patches,
            m,
            "_finance_source_payload",
            lambda preview_limit=m.FINANCE_PREVIEW_LIMIT_DEFAULT: {
                "counts": {"transactions": 3, "liteparse_transactions": 3, "timed_transactions": 1},
                "provider_db_exists": True,
                "preview_transactions": [{"source_record_id": "finance:1"}],
                "preview_count": 1,
                "preview_transactions_omitted": 2,
            },
        )
        payload = m._finance_tool_payload(preview_limit_info=m._bounded_limit(
            {"limit": ["50000"]},
            default=m.FINANCE_PREVIEW_LIMIT_DEFAULT,
            max_limit=m.FINANCE_PREVIEW_LIMIT_MAX,
            detail_max_limit=m.FINANCE_PREVIEW_DETAIL_LIMIT_MAX,
            detail=False,
        ))
    finally:
        restore(patches)
    preview = payload.get("breakdown", {}).get("preview", {})
    check("finance preview caps default request", preview.get("limit") == m.FINANCE_PREVIEW_LIMIT_MAX, json.dumps(preview, sort_keys=True))
    check("finance preview reports cap", preview.get("cap_applied") is True, json.dumps(preview, sort_keys=True))
    check("finance preview reports has_more", preview.get("has_more") is True, json.dumps(preview, sort_keys=True))


def test_meeting_source_contract() -> None:
    patches: list[tuple[Any, str, Any]] = []
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        with tempfile.TemporaryDirectory() as tmp:
            meeting_root = Path(tmp)
            meeting_dir = meeting_root / "library" / "meeting-1"
            meeting_dir.mkdir(parents=True)
            (meeting_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "status": "ready",
                        "updated_at_utc": "2026-06-30T00:00:00+00:00",
                        "source": {"path": "/tmp/source.mov", "metadata": {"duration_sec": 1}, "archive": {}, "raw_archived": False},
                        "artifacts": {},
                        "parallel_context": [],
                    }
                ),
                encoding="utf-8",
            )
            patch_attr(patches, m, "db_connect", lambda: conn)
            patch_attr(patches, m, "MEETING_EXTRACTOR_ROOT", meeting_root)
            status, payload = m.meeting_detail_payload("meeting-1")
    finally:
        restore(patches)
        conn.close()
    require_child_contract("meeting detail", payload)
    check("meeting detail status ok", status == 200, str(status))
    check("meeting detail keeps meeting_id", payload.get("meeting_id") == "meeting-1", json.dumps(payload, sort_keys=True)[:240])


def test_annotation_overview_product_contract() -> None:
    patches: list[tuple[Any, str, Any]] = []
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        patch_attr(patches, m, "db_connect", lambda: conn)
        patch_attr(
            patches,
            m.ann,
            "overview",
            lambda _conn: {
                "schema_version": "suite-annotation-overview-test",
                "types": [],
            },
        )
        payload = m.annotation_overview_payload()
    finally:
        restore(patches)
        conn.close()
    require_product_contract("annotation overview", payload)
    check("annotation overview keeps schema", payload.get("schema_version") == "suite-annotation-overview-test", json.dumps(payload, sort_keys=True)[:240])


if __name__ == "__main__":
    test_ai_usage_source_contract()
    test_aichat_thread_source_contracts()
    test_tool_source_contract()
    test_activity_limit_metadata()
    test_finance_preview_limit_metadata()
    test_meeting_source_contract()
    test_annotation_overview_product_contract()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
