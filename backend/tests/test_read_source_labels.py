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
    check(f"{label} has child source_kind", payload.get("source_kind") == m.CHILD_SOURCE_KIND, str(payload.get("source_kind")))
    check(f"{label} has surface_kind", bool(payload.get("surface_kind")), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} has source_contract", bool(contract), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} contract has child source_kind", contract.get("source_kind") == m.CHILD_SOURCE_KIND, str(contract))
    check(f"{label} contract names father", contract.get("father_table") == "palimpsest", str(contract))
    check(f"{label} contract names mother", contract.get("mother_table") == "suite_data_registry", str(contract))
    check(f"{label} has exception_reason", bool(payload.get("exception_reason")), json.dumps(payload, sort_keys=True)[:240])


def require_product_contract(label: str, payload: dict[str, Any]) -> None:
    contract = payload.get("source_contract") if isinstance(payload.get("source_contract"), dict) else {}
    check(f"{label} has product source_label", payload.get("source_label") == m.PRODUCT_SOURCE_LABEL, str(payload.get("source_label")))
    check(f"{label} has product source_kind", payload.get("source_kind") == m.PRODUCT_SOURCE_KIND, str(payload.get("source_kind")))
    check(f"{label} has product surface_kind", bool(payload.get("surface_kind")), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} has product source_contract", bool(contract), json.dumps(payload, sort_keys=True)[:240])
    check(f"{label} contract has product source_kind", contract.get("source_kind") == m.PRODUCT_SOURCE_KIND, str(contract))
    check(f"{label} product contract names father", contract.get("father_table") == "palimpsest", str(contract))
    check(f"{label} product contract names mother", contract.get("mother_table") == "suite_data_registry", str(contract))


def require_product_with_child_detail_contract(label: str, payload: dict[str, Any]) -> None:
    require_product_contract(label, payload)
    check(f"{label} has child detail source_label", payload.get("detail_source_label") == m.CHILD_SOURCE_LABEL, str(payload.get("detail_source_label")))
    check(f"{label} has child detail exception", bool(payload.get("detail_exception_reason")), json.dumps(payload, sort_keys=True)[:240])


def require_local_contract(label: str, payload: dict[str, Any]) -> None:
    contract = payload.get("source_contract") if isinstance(payload.get("source_contract"), dict) else {}
    check(f"{label} has local source_kind", payload.get("source_kind") == m.LOCAL_LEDGER_SOURCE_KIND, str(payload.get("source_kind")))
    check(f"{label} contract has local source_kind", contract.get("source_kind") == m.LOCAL_LEDGER_SOURCE_KIND, str(contract))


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
            cache_creation_input_tokens INTEGER,
            cache_read_input_tokens INTEGER,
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
    require_product_with_child_detail_contract("aichat recent threads", recent)
    check("aichat recent keeps threads", bool(recent.get("threads")), json.dumps(recent, sort_keys=True)[:240])
    require_product_with_child_detail_contract("aichat thread", thread)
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


def test_aichat_daily_scope_includes_newer_synced_rows() -> None:
    conn = make_aichat_conn()
    patches: list[tuple[Any, str, Any]] = []
    try:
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
                "v2-old",
                "p-old",
                "Old v2",
                "",
                "msg-old",
                "2026-06-23T01:00:00+00:00",
                "message",
                "codex_local",
                "codex",
                "chat-old",
                "chat-old",
                "m-old",
                1,
                "user",
                "gpt-test",
                "old v2 row",
                1,
                1,
                2,
                "assistant_usage_v2_synced",
            ),
        )
        patch_attr(patches, m.suite_db, "is_postgres", lambda: False)
        patch_attr(patches, m, "_AICHAT_HAS_V2_CACHE", None)
        patch_attr(patches, m, "_AICHAT_DAILY_SCOPE_CACHE", None)
        rows = m._aichat_daily_usage_from_db(conn, limit_days=30)
    finally:
        restore(patches)
        conn.close()
    latest = max((str(row.get("day") or "") for row in rows), default="")
    check("aichat daily scope includes newer synced rows", latest == "2026-06-30", json.dumps(rows, sort_keys=True)[:300])


def test_annotation_runs_payload_local_source_contract() -> None:
    patches: list[tuple[Any, str, Any]] = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "annotation-runs.jsonl"
            ledger.write_text(
                "\n".join(
                    [
                        json.dumps({"ts": "2026-06-30T01:00:00", "event": "run_start", "run_id": "ann-test", "type": "x", "mode": "real", "planned_rows": 2}),
                        json.dumps({"ts": "2026-06-30T01:00:01", "event": "row_written", "run_id": "ann-test", "type": "x", "row_id": "p1", "usd": 0.001}),
                        json.dumps({"ts": "2026-06-30T01:00:02", "event": "run_complete", "run_id": "ann-test", "type": "x", "annotated": 1, "failed": 0, "spend_usd": 0.001}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            patch_attr(patches, m.ann, "RUN_LEDGER_PATH", ledger)
            status, payload = m.annotation_runs_payload({"limit": ["5"]})
    finally:
        restore(patches)
    check("annotation runs status ok", status == 200, str(status))
    check("annotation runs local source label", payload.get("source_label") == m.LOCAL_ANNOTATION_LEDGER_SOURCE_LABEL, str(payload.get("source_label")))
    require_local_contract("annotation runs", payload)
    check("annotation runs returns row", payload.get("rows", [{}])[0].get("run_id") == "ann-test", json.dumps(payload, sort_keys=True)[:300])


def test_openrouter_wallet_provider_source_contract() -> None:
    patches: list[tuple[Any, str, Any]] = []
    try:
        patch_attr(patches, m, "_openrouter_api_key", lambda: "")
        payload = m.openrouter_wallet_payload()
    finally:
        restore(patches)
    contract = payload.get("source_contract") if isinstance(payload.get("source_contract"), dict) else {}
    check("wallet has provider source label", payload.get("source_label") == m.PROVIDER_LIVE_SOURCE_LABEL, str(payload.get("source_label")))
    check("wallet has provider source_kind", payload.get("source_kind") == m.PROVIDER_LIVE_SOURCE_KIND, str(payload.get("source_kind")))
    check("wallet contract has provider source_kind", contract.get("source_kind") == m.PROVIDER_LIVE_SOURCE_KIND, str(contract))


if __name__ == "__main__":
    test_ai_usage_source_contract()
    test_aichat_thread_source_contracts()
    test_tool_source_contract()
    test_activity_limit_metadata()
    test_finance_preview_limit_metadata()
    test_meeting_source_contract()
    test_annotation_overview_product_contract()
    test_aichat_daily_scope_includes_newer_synced_rows()
    test_annotation_runs_payload_local_source_contract()
    test_openrouter_wallet_provider_source_contract()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
