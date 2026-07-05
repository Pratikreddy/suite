#!/usr/bin/env python3
"""One-shot AI Chat typed-row sync for the Suite Palimpsest store."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import uuid
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import db as suite_db
from backend.sync import manager as sync_manager
from backend.mother.schema import (
    AICHATS_TYPED_COLUMNS,
    CHILD_TABLE_ID_COLUMNS,
    CHILD_TABLE_NAMES,
    CHILD_TYPED_COLUMNS,
    SUITE_DATA_REGISTRY_INDEXES,
    create_palimpsest_schema,
)


AI_SOURCE_LANES = {
    "codex_local": {
        "provider": "codex_session_jsonl",
        "family": "ai_chat",
        "root": Path.home() / ".codex" / "sessions",
    },
    "claude_local": {
        "provider": "claude_code_jsonl",
        "family": "ai_chat",
        "root": Path.home() / ".claude" / "projects",
    },
    "chatgpt_web": {
        "provider": "chatgpt_web_export",
        "family": "ai_chat",
        "root": Path.home() / "Downloads",
    },
    "claude_web": {
        "provider": "claude_web_export",
        "family": "ai_chat",
        "root": Path.home() / "Downloads",
    },
    "llm_enrichment": {
        "provider": "openrouter_or_local_llm_usage",
        "family": "ai_chat",
        "root": ROOT / "data" / "children" / "aichats" / "runtime",
    },
}

CHILD_ROW_TYPES = {
    "aichats": ["source", "sync_run", "artifact", "chat", "message", "token_receipt", "tool_call", "model_usage"],
    "x": [
        "source", "sync_run", "post", "comment", "thread_context", "image", "video",
        "github_repo", "repo_snapshot", "external_page", "page_snapshot", "screenshot",
        "media_ref", "author", "metric",
    ],
    "meetings": ["source", "sync_run", "meeting", "transcript_segment", "speaker", "media_artifact", "summary", "action_item"],
    "switchboard": ["task", "project", "service", "pull_bundle", "branch", "commit", "agent_assignment", "status_event"],
    "agentops": ["note", "mistake", "research", "instruction", "decision", "evidence", "approval", "timestamp"],
    "maps": ["map", "marker", "region", "annotation", "source_artifact"],
    "charts": ["chart", "datapoint", "annotation", "source_artifact"],
    "articles": ["article", "section", "source_artifact", "annotation"],
    "youtube": ["video", "channel", "transcript_segment", "source_artifact"],
    "notes": ["note", "image", "ocr_text", "source_artifact"],
    "media": ["media", "derivative", "compression_event", "source_artifact"],
    "communications": ["source", "sync_run", "room", "conversation", "message", "media_ref", "sender", "event"],
    "finances": ["source", "sync_run", "transaction", "account", "counterparty", "category", "statement_artifact"],
}

DEFAULT_ROW_TYPES = {
    "aichats": "chat",
    "x": "post",
    "meetings": "meeting",
    "switchboard": "task",
    "agentops": "note",
    "maps": "map",
    "charts": "chart",
    "articles": "article",
    "youtube": "video",
    "notes": "note",
    "media": "media",
    "communications": "message",
    "finances": "transaction",
}

SOURCE_LANES = {
    "aichats": list(AI_SOURCE_LANES),
    "x": ["x_scraper", "twit_db", "screenshot_store"],
    "meetings": ["meeting_bric", "screen_recordings", "transcripts"],
    "switchboard": ["switchboard_task_ledger", "git", "actions"],
    "agentops": ["canonical_editor", "reports", "plans"],
    "maps": ["pratikr_public_data", "map_assets"],
    "charts": ["pratikr_public_data", "chart_assets"],
    "articles": ["pratikr_public_data", "articles_ts"],
    "youtube": ["youtube", "public_data"],
    "notes": ["notes_ocr", "image_scan"],
    "media": ["media_library", "media_compressor"],
    "communications": ["matrix_element", "media_refs"],
    "finances": ["unionbank_liteparse", "statement_import"],
}

CONSUMPTION_LANES = {
    "aichats": ["usage_summary", "activity_heatmap", "model_usage", "tool_usage", "chat_browser", "message_browser", "token_receipts", "cost_meter", "palimpsest_timeline"],
    "x": ["timeline", "post_browser", "media_viewer", "newspaper", "search"],
    "meetings": ["meeting_library", "transcript_viewer", "status", "search"],
    "switchboard": ["task_ledger", "status", "branch_view"],
    "agentops": ["manager", "evidence", "audit"],
    "maps": ["map_browser", "search"],
    "charts": ["chart_browser", "search"],
    "articles": ["article_browser", "search"],
    "youtube": ["video_browser", "search"],
    "notes": ["note_browser", "ocr_search"],
    "media": ["media_browser", "file_view"],
    "communications": ["conversation_browser", "search"],
    "finances": ["finance_tool", "statement_browser", "search"],
}

DEFAULT_CONSUMPTION_LANE = {
    table: lanes[0]
    for table, lanes in CONSUMPTION_LANES.items()
    if lanes
}

AICHAT_COLUMNS = [
    "aichat_id", "palimpsest_id", "kind", "title", "summary", "source_system",
    "source_record_id", "source_path", "happened_at", "captured_at", "privacy_level",
    "metadata_json", "conversation_text",
    *AICHATS_TYPED_COLUMNS.keys(),
]

INTEGER_COLUMNS = {
    "source_artifact_size_bytes",
    "machine_accessible",
    "source_row_number",
    "input_tokens",
    "output_tokens",
    "reasoning_tokens",
    "cached_input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "tool_tokens",
    "total_tokens",
}


def stable(prefix: str, *parts: Any) -> str:
    digest = hashlib.sha256("|".join(str(part or "") for part in parts).encode("utf-8")).hexdigest()[:32]
    return prefix + digest


def item_id(*parts: Any) -> str:
    return "item:" + uuid.uuid5(uuid.NAMESPACE_URL, "|".join(str(part or "") for part in parts)).hex


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def progress_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def write_action_progress(stage: str, percent: int, **extra: Any) -> None:
    path = os.environ.get("SUITE_ACTION_PROGRESS", "")
    if not path:
        return
    payload = {
        "lane": "aichats",
        "stage": stage,
        "percent": max(0, min(100, progress_int(percent))),
        "tool": "aichats_child_sync",
        "updated_at": now_iso(),
        **extra,
    }
    try:
        Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass


def json_text(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def db_text(value: Any) -> str:
    return str(value or "").replace("\x00", "")


def sha_text(value: Any) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_time(value: Any, fallback: str = "") -> str:
    if value not in (None, ""):
        try:
            if isinstance(value, (int, float)):
                number = float(value)
                if number > 10_000_000_000:
                    number /= 1000
                return datetime.fromtimestamp(number, UTC).isoformat().replace("+00:00", "Z")
            text = str(value).strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
        except Exception:
            pass
    return fallback or now_iso()


def path_mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat().replace("+00:00", "Z")
    except OSError:
        return now_iso()


def content_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(part for part in (content_text(item) for item in value) if part)
    if isinstance(value, Mapping):
        if isinstance(value.get("parts"), list):
            return content_text(value.get("parts"))
        for key in ("text", "content", "result", "output", "name"):
            if value.get(key):
                return content_text(value.get(key))
        return ""
    return str(value)


def role_norm(value: Any) -> str:
    role = str(value or "").lower()
    if role == "human":
        return "user"
    return role if role in {"user", "assistant", "tool", "system"} else "unknown"


def usage_fields(usage: Any) -> dict[str, Any]:
    data = usage if isinstance(usage, Mapping) else {}
    input_tokens = int(data.get("input_tokens") or data.get("prompt_tokens") or 0)
    output_tokens = int(data.get("output_tokens") or data.get("completion_tokens") or 0)
    reasoning_tokens = int(data.get("reasoning_output_tokens") or data.get("reasoning_tokens") or 0)
    cached_input_tokens = int(data.get("cached_input_tokens") or 0)
    cache_creation = int(data.get("cache_creation_input_tokens") or 0)
    cache_read = int(data.get("cache_read_input_tokens") or 0)
    tool_tokens = int(data.get("tool_tokens") or 0)
    total = int(data.get("total_tokens") or 0)
    if not total:
        total = input_tokens + output_tokens + reasoning_tokens + cached_input_tokens + cache_creation + cache_read + tool_tokens
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "reasoning_tokens": reasoning_tokens,
        "cached_input_tokens": cached_input_tokens,
        "cache_creation_input_tokens": cache_creation,
        "cache_read_input_tokens": cache_read,
        "tool_tokens": tool_tokens,
        "total_tokens": total,
        "metadata_json": {"provider_total_reported": bool(data.get("total_tokens"))},
    }


def source_lane_from_provider(provider: str) -> str:
    return {
        "codex_session_jsonl": "codex_local",
        "codex_session": "codex_local",
        "codex_usage_event": "codex_local",
        "claude_code_jsonl": "claude_local",
        "chatgpt_web_export": "chatgpt_web",
        "claude_web_export": "claude_web",
    }.get(provider, provider or "unknown")


def ensure_columns(conn: Any, table: str, columns: Mapping[str, str], *, repair: bool = False) -> None:
    present = {row["name"] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    missing = [name for name in columns if name not in present]
    if missing and not repair:
        raise RuntimeError(
            f"{table} missing typed column(s): {', '.join(missing)}; "
            "run `backend/children/aichats/sync.py --typed-ready --repair-schema --json` while writers are idle"
        )
    for name, declaration in columns.items():
        if name not in present:
            conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {declaration}')


def ensure_registry_constraint(conn: Any, *, repair: bool = True) -> None:
    if not suite_db.is_postgres():
        return
    if not repair:
        return
    conn.execute("ALTER TABLE suite_data_registry DROP CONSTRAINT IF EXISTS suite_data_registry_registry_level_check")
    conn.execute(
        """
        ALTER TABLE suite_data_registry
        ADD CONSTRAINT suite_data_registry_registry_level_check
        CHECK (registry_level IN (
            'system','table','row_type','source_lane','consumption_lane',
            'id_rule','index_rule','privacy_rule','cardinality'
        ))
        """
    )


def _pg_constraint_exists(conn: Any, table: str, constraint_name: str) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = to_regclass(?)
          AND conname = ?
        LIMIT 1
        """,
        (f"public.{table}", constraint_name),
    ).fetchone()
    return row is not None


def _sqlite_unique_palimpsest_indexes(conn: sqlite3.Connection, table: str) -> list[str]:
    names: list[str] = []
    for row in conn.execute(f'PRAGMA index_list("{table}")'):
        if not int(row["unique"] or 0):
            continue
        index_name = str(row["name"] or "")
        indexed_cols = [str(info["name"] or "") for info in conn.execute(f'PRAGMA index_info("{index_name}")')]
        if indexed_cols == ["palimpsest_id"]:
            names.append(index_name)
    return names


def drop_child_palimpsest_unique(conn: Any, table: str, *, repair: bool = False) -> None:
    if suite_db.is_postgres():
        constraint_name = f"{table}_palimpsest_id_key"
        if not _pg_constraint_exists(conn, table, constraint_name):
            return
        if not repair:
            raise RuntimeError(
                f"{table}.{constraint_name} still exists; "
                "run `backend/children/aichats/sync.py --typed-ready --repair-schema --json` while writers are idle"
            )
        try:
            conn.execute("SET LOCAL lock_timeout = '750ms'")
            conn.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS "{constraint_name}"')
            conn.execute("SET LOCAL lock_timeout = DEFAULT")
        except suite_db.db_errors() as exc:
            raise RuntimeError(
                f"{table}.{constraint_name} still exists but could not be dropped without waiting for a lock; "
                "retry the one-time schema repair when writers are idle"
            ) from exc
    elif table == "aichats":
        if not repair and _sqlite_unique_palimpsest_indexes(conn, "aichats"):
            raise RuntimeError(
                "SQLite aichats still has legacy UNIQUE(palimpsest_id) index; "
                "run typed-ready repair outside normal local pull"
            )
        relax_sqlite_aichats_unique(conn)


def child_typed_indexes(table: str) -> list[str]:
    return [
        f"CREATE INDEX IF NOT EXISTS ix_{table}_palimpsest ON {table}(palimpsest_id)",
        f"CREATE INDEX IF NOT EXISTS ix_{table}_row_type_lane ON {table}(row_type,source_lane_id)",
        f"CREATE INDEX IF NOT EXISTS ix_{table}_source_event ON {table}(source_event_id)",
        f"CREATE INDEX IF NOT EXISTS ix_{table}_source_artifact ON {table}(source_artifact_id)",
        f"CREATE INDEX IF NOT EXISTS ix_{table}_event_at ON {table}(event_at)",
        f"CREATE INDEX IF NOT EXISTS ix_{table}_content_hash ON {table}(content_hash)",
    ]


def ensure_all_child_typed_schema(conn: Any, *, repair: bool = False) -> None:
    if repair:
        create_palimpsest_schema(conn, reset=False)
    ensure_registry_constraint(conn, repair=repair)
    for table in CHILD_TABLE_NAMES:
        columns = dict(CHILD_TYPED_COLUMNS)
        if table == "aichats":
            columns.update(AICHATS_TYPED_COLUMNS)
            columns["conversation_text"] = "TEXT NOT NULL DEFAULT ''"
        ensure_columns(conn, table, columns, repair=repair)
        drop_child_palimpsest_unique(conn, table, repair=repair)
        if repair:
            for sql in child_typed_indexes(table):
                conn.execute(sql)
    if repair:
        for _, sql in SUITE_DATA_REGISTRY_INDEXES:
            conn.execute(sql)


def ensure_aichat_schema(conn: Any, *, repair: bool = False) -> None:
    ensure_all_child_typed_schema(conn, repair=repair)
    indexes = [
        "CREATE INDEX IF NOT EXISTS ix_aichats_palimpsest ON aichats(palimpsest_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_chat_type ON aichats(aichat_chat_id,row_type)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_row_type_lane ON aichats(row_type,source_lane_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_message ON aichats(source_message_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_chat ON aichats(source_chat_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_thread ON aichats(source_thread_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_conversation ON aichats(source_conversation_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_session ON aichats(source_session_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_event ON aichats(source_event_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_source_artifact ON aichats(source_artifact_id)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_model_time ON aichats(model,event_at)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_created_model ON aichats(created_at,model)",
        "CREATE INDEX IF NOT EXISTS ix_aichats_event_day_expr ON aichats(substr(COALESCE(NULLIF(event_at,''),NULLIF(happened_at,''),NULLIF(created_at,'')),1,10))",
        "CREATE INDEX IF NOT EXISTS ix_aichats_event_month_day_expr ON aichats(substr(COALESCE(NULLIF(event_at,''),NULLIF(happened_at,''),NULLIF(created_at,'')),6,5))",
        "CREATE INDEX IF NOT EXISTS ix_aichats_event_year_expr ON aichats(substr(COALESCE(NULLIF(event_at,''),NULLIF(happened_at,''),NULLIF(created_at,'')),1,4))",
        "CREATE INDEX IF NOT EXISTS ix_aichats_content_hash ON aichats(content_hash)",
    ]
    if repair:
        for sql in indexes:
            conn.execute(sql)
        for _, sql in SUITE_DATA_REGISTRY_INDEXES:
            conn.execute(sql)


def relax_sqlite_aichats_unique(conn: sqlite3.Connection) -> None:
    # SQLite cannot drop a UNIQUE table constraint in place. Rebuild only when a
    # unique index on palimpsest_id is still present. The live Suite path is PG.
    legacy_indexes = _sqlite_unique_palimpsest_indexes(conn, "aichats")
    if not legacy_indexes:
        return
    raise RuntimeError(
        "SQLite aichats still has legacy UNIQUE(palimpsest_id) index(es): "
        f"{', '.join(legacy_indexes)}; run an explicit one-time table rebuild outside normal local pull"
    )


def registry_row(level: str, *, child_table: str = "", row_type: str = "", source_lane_id: str = "",
                 consumption_lane_id: str = "", id_field_name: str = "", id_prefix: str = "",
                 id_level: str = "", required: list[str] | None = None, indexed: list[str] | None = None,
                 cardinality: str = "", parent_link_rule: str = "", row_scope: str = "",
                 description: str = "", provider: str = "", family: str = "", consumption_family: str = "",
                 palimpsest_required: int = 0) -> dict[str, Any]:
    return {
        "registry_id": stable("reg_", level, child_table, row_type, source_lane_id, consumption_lane_id, id_field_name, id_level),
        "registry_level": level,
        "parent_table": "palimpsest",
        "child_table": child_table,
        "row_type": row_type,
        "source_lane_id": source_lane_id,
        "source_family": family,
        "source_provider": provider,
        "consumption_lane_id": consumption_lane_id,
        "consumption_family": consumption_family,
        "id_field_name": id_field_name,
        "id_prefix": id_prefix,
        "id_level": id_level,
        "required_fields_json": json_text(required or []),
        "indexed_fields_json": json_text(indexed or []),
        "allowed_child_table": child_table,
        "palimpsest_required": palimpsest_required,
        "machine_accessible": 1,
        "privacy_level": "private",
        "status": "active",
        "cardinality": cardinality,
        "parent_link_rule": parent_link_rule,
        "row_scope": row_scope,
        "description": description,
        "metadata_json": "{}",
    }


def seed_registry(conn: Any) -> int:
    rows: list[dict[str, Any]] = []
    for table in CHILD_TABLE_NAMES:
        cardinality = "one_to_many"
        id_column = CHILD_TABLE_ID_COLUMNS[table]
        rows.append(registry_row(
            "table",
            child_table=table,
            cardinality=cardinality,
            parent_link_rule="palimpsest_id indexed_not_unique",
            row_scope="typed_child_rows",
            description=f"{table} child table contract",
            indexed=["palimpsest_id", "row_type", "source_lane_id", "event_at", "source_record_id"],
        ))
        rows.append(registry_row(
            "cardinality",
            child_table=table,
            cardinality=cardinality,
            parent_link_rule="palimpsest_id indexed_not_unique",
            row_scope="typed_child_rows",
            description=f"{table} may hold multiple typed rows under one palimpsest parent",
        ))
        for row_type in CHILD_ROW_TYPES.get(table, []):
            rows.append(registry_row(
                "row_type",
                child_table=table,
                row_type=row_type,
                cardinality=cardinality,
                parent_link_rule=(
                    "palimpsest_parent_required" if table == "aichats" and row_type == "chat"
                    else "links_to_chat" if table == "aichats" else "palimpsest_parent_required"
                ),
                row_scope=row_type,
                palimpsest_required=1 if row_type in {"chat", "post", "meeting", "task", "note", "map", "chart", "article", "video", "media", "message"} else 0,
                required=[id_column, "palimpsest_id", "row_type", "source_lane_id", "source_record_id", "metadata_json"],
                indexed=["row_type", "source_lane_id", "source_record_id", "event_at"],
                description=f"{table}.{row_type} typed row",
            ))
        for lane in SOURCE_LANES.get(table, []):
            rows.append(registry_row("source_lane", child_table=table, source_lane_id=lane, family=table, provider=lane, description=f"{table} source lane {lane}"))
        for lane in CONSUMPTION_LANES.get(table, []):
            rows.append(registry_row("consumption_lane", child_table=table, consumption_lane_id=lane, consumption_family=table, description=f"{table} consumption lane {lane}"))
        rows.append(registry_row(
            "id_rule",
            child_table=table,
            id_field_name=id_column,
            id_prefix=f"{table}_",
            id_level="child_row",
            required=[id_column, "palimpsest_id", "row_type"],
            description=f"{table} deterministic child id",
        ))
        rows.append(registry_row(
            "index_rule",
            child_table=table,
            indexed=["palimpsest_id", "row_type", "source_lane_id", "source_event_id", "source_artifact_id", "event_at", "content_hash"],
            cardinality=cardinality,
            parent_link_rule="palimpsest_id indexed_not_unique",
            description=f"{table} typed-row lookup indexes",
        ))
        rows.append(registry_row(
            "privacy_rule",
            child_table=table,
            required=["privacy_level", "metadata_json"],
            description=f"{table} rows retain parent privacy and local metadata",
        ))
    for prefix, row_type in [
        ("aichat_src_", "source"), ("aichat_run_", "sync_run"), ("aichat_art_", "artifact"),
        ("aichat_chat_", "chat"), ("aichat_msg_", "message"), ("aichat_tok_", "token_receipt"),
        ("aichat_tool_", "tool_call"), ("aichat_model_", "model_usage"),
    ]:
        rows.append(registry_row("id_rule", child_table="aichats", row_type=row_type, id_field_name="aichat_id", id_prefix=prefix, id_level=row_type, description=f"aichats deterministic {row_type} id"))
    rows.append(registry_row("privacy_rule", child_table="aichats", description="AI Chat rows are private local data", required=["privacy_level"]))
    sql = """
        INSERT INTO suite_data_registry(
            registry_id,registry_level,parent_table,child_table,row_type,source_lane_id,source_family,source_provider,
            consumption_lane_id,consumption_family,id_field_name,id_prefix,id_level,required_fields_json,indexed_fields_json,
            allowed_child_table,palimpsest_required,machine_accessible,privacy_level,status,cardinality,parent_link_rule,row_scope,
            description,metadata_json
        )
        VALUES(
            :registry_id,:registry_level,:parent_table,:child_table,:row_type,:source_lane_id,:source_family,:source_provider,
            :consumption_lane_id,:consumption_family,:id_field_name,:id_prefix,:id_level,:required_fields_json,:indexed_fields_json,
            :allowed_child_table,:palimpsest_required,:machine_accessible,:privacy_level,:status,:cardinality,:parent_link_rule,:row_scope,
            :description,:metadata_json
        )
        ON CONFLICT(registry_id) DO UPDATE SET
            registry_level=excluded.registry_level,
            parent_table=excluded.parent_table,
            child_table=excluded.child_table,
            row_type=excluded.row_type,
            source_lane_id=excluded.source_lane_id,
            source_family=excluded.source_family,
            source_provider=excluded.source_provider,
            consumption_lane_id=excluded.consumption_lane_id,
            consumption_family=excluded.consumption_family,
            id_field_name=excluded.id_field_name,
            id_prefix=excluded.id_prefix,
            id_level=excluded.id_level,
            required_fields_json=excluded.required_fields_json,
            indexed_fields_json=excluded.indexed_fields_json,
            allowed_child_table=excluded.allowed_child_table,
            palimpsest_required=excluded.palimpsest_required,
            machine_accessible=excluded.machine_accessible,
            privacy_level=excluded.privacy_level,
            status=excluded.status,
            cardinality=excluded.cardinality,
            parent_link_rule=excluded.parent_link_rule,
            row_scope=excluded.row_scope,
            description=excluded.description,
            metadata_json=excluded.metadata_json,
            updated_at=CURRENT_TIMESTAMP
    """
    conn.executemany(sql, rows)
    return len(rows)


def backfill_existing_aichats(conn: Any) -> int:
    missing = conn.execute(
        """
        SELECT COUNT(*) AS n
        FROM aichats
        WHERE COALESCE(palimpsest_id,'')=''
           OR COALESCE(source_lane_id,'')=''
           OR COALESCE(source_record_id,'')=''
           OR COALESCE(source_event_id,'')=''
           OR COALESCE(aichat_chat_id,'')=''
        """
    ).fetchone()
    if not int(missing["n"] if hasattr(missing, "keys") else missing[0] or 0):
        return 0
    rows = list(
        conn.execute(
            """
            SELECT *
            FROM aichats
            WHERE COALESCE(palimpsest_id,'')=''
               OR COALESCE(source_lane_id,'')=''
               OR COALESCE(source_record_id,'')=''
               OR COALESCE(source_event_id,'')=''
               OR COALESCE(aichat_chat_id,'')=''
            """
        )
    )
    updates = []
    for row in rows:
        data = dict(row)
        try:
            meta = json.loads(data.get("metadata_json") or "{}")
        except Exception:
            meta = {}
        provider = str(meta.get("source_type") or data.get("source_system") or "")
        lane = source_lane_from_provider(provider)
        record_kind = str(meta.get("record_kind") or "")
        row_type = "chat" if record_kind in {"conversation", "metadata", ""} else record_kind
        updates.append({
            "aichat_id": data["aichat_id"],
            "row_type": row_type,
            "source_lane_id": lane,
            "source_family": "ai_chat",
            "source_provider": provider,
            "aichat_chat_id": data["aichat_id"] if row_type == "chat" else str(meta.get("thread_key") or data["aichat_id"]),
            "source_chat_id": str(meta.get("thread_key") or data.get("source_record_id") or data["aichat_id"]),
            "source_artifact_path": str(data.get("source_path") or ""),
            "source_record_id": str(data.get("source_record_id") or ""),
            "source_event_id": str(
                data.get("source_event_id")
                or data.get("source_message_id")
                or data.get("source_record_id")
                or meta.get("thread_key")
                or data["aichat_id"]
            ),
            "event_at": str(data.get("happened_at") or ""),
            "model": str(meta.get("model") or ""),
            "total_tokens": int(meta.get("token_count") or 0),
            "content_hash": sha_text(data.get("conversation_text") or data.get("source_record_id") or data["aichat_id"]),
            "sync_status": "legacy_backfilled",
            "parse_status": "parsed",
        })
    if not updates:
        return 0
    conn.executemany(
        """
        UPDATE aichats
        SET row_type=:row_type,
            source_lane_id=:source_lane_id,
            source_family=:source_family,
            source_provider=:source_provider,
            aichat_chat_id=CASE WHEN COALESCE(aichat_chat_id,'')='' THEN :aichat_chat_id ELSE aichat_chat_id END,
            source_chat_id=CASE WHEN COALESCE(source_chat_id,'')='' THEN :source_chat_id ELSE source_chat_id END,
            source_event_id=CASE WHEN COALESCE(source_event_id,'')='' THEN :source_event_id ELSE source_event_id END,
            source_artifact_path=CASE WHEN COALESCE(source_artifact_path,'')='' THEN :source_artifact_path ELSE source_artifact_path END,
            event_at=CASE WHEN COALESCE(event_at,'')='' THEN :event_at ELSE event_at END,
            model=CASE WHEN COALESCE(model,'')='' THEN :model ELSE model END,
            total_tokens=CASE WHEN COALESCE(total_tokens,0)=0 THEN :total_tokens ELSE total_tokens END,
            content_hash=CASE WHEN COALESCE(content_hash,'')='' THEN :content_hash ELSE content_hash END,
            sync_status=CASE WHEN COALESCE(sync_status,'')='' THEN :sync_status ELSE sync_status END,
            parse_status=CASE WHEN COALESCE(parse_status,'')='' THEN :parse_status ELSE parse_status END,
            updated_at=CURRENT_TIMESTAMP
        WHERE aichat_id=:aichat_id
        """,
        updates,
    )
    return len(updates)


def validate_aichat_runtime_ready(conn: Any) -> dict[str, Any]:
    """Read-only readiness check for normal AI-chat pulls.

    Routine local pulls may insert new Palimpsest/aichats rows, but they must
    not also run registry seeding or legacy backfills. Those are explicit
    maintenance operations because they can touch broad table ranges.
    """
    required_registry_levels = {"table", "row_type", "source_lane", "consumption_lane", "id_rule"}
    rows = conn.execute(
        """
        SELECT registry_level, COUNT(*) AS n
        FROM suite_data_registry
        WHERE child_table='aichats'
          AND registry_level IN ('table','row_type','source_lane','consumption_lane','id_rule')
        GROUP BY registry_level
        """
    ).fetchall()
    registry_counts = {str(row["registry_level"]): int(row["n"] or 0) for row in rows}
    missing_registry = sorted(level for level in required_registry_levels if registry_counts.get(level, 0) <= 0)
    legacy_missing = int(
        conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM aichats
            WHERE COALESCE(palimpsest_id,'')=''
               OR COALESCE(source_lane_id,'')=''
               OR COALESCE(source_record_id,'')=''
               OR COALESCE(source_event_id,'')=''
               OR COALESCE(aichat_chat_id,'')=''
            """
        ).fetchone()["n"]
        or 0
    )
    if missing_registry:
        raise RuntimeError(
            "aichats registry metadata is incomplete for normal pull: "
            f"{', '.join(missing_registry)}; run `backend/children/aichats/sync.py --typed-ready --json` while writers are idle"
        )
    return {
        "registry_counts": registry_counts,
        "legacy_backfill_required_rows": legacy_missing,
        "maintenance_writes_in_normal_pull": False,
        "legacy_backfill_warning": (
            f"{legacy_missing} existing aichats rows still need broad legacy backfill; "
            "normal pull will still ingest new rows, run --typed-ready --backfill-existing while writers are idle"
            if legacy_missing else ""
        ),
    }


def table_snapshot(conn: Any) -> dict[str, dict[str, Any]]:
    snapshot: dict[str, dict[str, Any]] = {}
    for table in CHILD_TABLE_NAMES:
        id_col = CHILD_TABLE_ID_COLUMNS[table]
        columns = [str(row["name"]) for row in conn.execute(f'PRAGMA table_info("{table}")')]
        row = conn.execute(f'SELECT COUNT(*) AS n FROM "{table}"').fetchone()
        unique = False
        if suite_db.is_postgres():
            unique = any(
                "UNIQUE (palimpsest_id)" in str(item["def"])
                for item in conn.execute(
                    """
                    SELECT pg_get_constraintdef(oid) AS def
                    FROM pg_constraint
                    WHERE conrelid=to_regclass(?) AND contype='u'
                    """,
                    (f"public.{table}",),
                )
            )
        snapshot[table] = {
            "rows": int(row["n"] or 0),
            "columns": len(columns),
            "id_column": id_col,
            "palimpsest_unique": unique,
        }
    return snapshot


def backfill_child_typed_rows(conn: Any) -> dict[str, int]:
    touched: dict[str, int] = {}
    for table in CHILD_TABLE_NAMES:
        id_col = CHILD_TABLE_ID_COLUMNS[table]
        row_type = DEFAULT_ROW_TYPES[table]
        lane = SOURCE_LANES.get(table, [table])[0]
        consumption_lane = DEFAULT_CONSUMPTION_LANE.get(table, "")
        sync_status = "synced" if table == "aichats" else "ready_not_synced"
        if suite_db.is_postgres():
            cursor = conn.execute(
                f"""
                UPDATE {table}
                SET row_type=COALESCE(NULLIF(row_type, ''), ?),
                    source_record_id=COALESCE(NULLIF(source_record_id, ''), {id_col}),
                    source_lane_id=COALESCE(NULLIF(source_lane_id, ''), ?),
                    source_family=COALESCE(NULLIF(source_family, ''), ?),
                    source_provider=COALESCE(NULLIF(source_provider, ''), NULLIF(source_system, ''), ?),
                    source_artifact_id=COALESCE(NULLIF(source_artifact_id, ''), ? || md5(COALESCE(NULLIF(source_path, ''), palimpsest_id))),
                    source_artifact_path=COALESCE(NULLIF(source_artifact_path, ''), source_path),
                    source_artifact_sha256=CASE
                        WHEN COALESCE(source_artifact_sha256, '') <> '' THEN source_artifact_sha256
                        WHEN source_path LIKE 'sha256:%' THEN substr(source_path, 8)
                        ELSE source_artifact_sha256
                    END,
                    source_event_id=COALESCE(NULLIF(source_event_id, ''), NULLIF(source_record_id, ''), palimpsest_id),
                    event_at=COALESCE(NULLIF(event_at, ''), happened_at),
                    content_hash=COALESCE(NULLIF(content_hash, ''), md5(COALESCE(metadata_json, '') || '|' || COALESCE(source_record_id, '') || '|' || COALESCE({id_col}, ''))),
                    sync_status=COALESCE(NULLIF(sync_status, ''), ?),
                    parse_status=COALESCE(NULLIF(parse_status, ''), 'parsed'),
                    consumption_lane_id=COALESCE(NULLIF(consumption_lane_id, ''), ?),
                    machine_accessible=COALESCE(machine_accessible, 1),
                    error_summary=CASE
                        WHEN COALESCE(machine_accessible, 1) = 0 AND COALESCE(error_summary, '') = '' THEN 'source_required; parser_required; approval_required'
                        ELSE error_summary
                    END,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (row_type, lane, table, lane, f"{table}_artifact_", sync_status, consumption_lane),
            )
            touched[table] = max(int(cursor.rowcount or 0), 0)
        else:
            rows = list(conn.execute(f'SELECT * FROM "{table}"'))
            updates = []
            for row in rows:
                data = dict(row)
                child_id = str(data.get(id_col) or "")
                source_record = str(data.get("source_record_id") or child_id)
                artifact_path = str(data.get("source_artifact_path") or data.get("source_path") or "")
                updates.append(
                    {
                        "id": child_id,
                        "row_type": str(data.get("row_type") or row_type),
                        "source_record_id": source_record,
                        "source_lane_id": str(data.get("source_lane_id") or lane),
                        "source_family": str(data.get("source_family") or table),
                        "source_provider": str(data.get("source_provider") or data.get("source_system") or lane),
                        "source_artifact_id": str(data.get("source_artifact_id") or stable(f"{table}_artifact_", artifact_path or data.get("palimpsest_id"))),
                        "source_artifact_path": artifact_path,
                        "source_event_id": str(data.get("source_event_id") or source_record or data.get("palimpsest_id")),
                        "event_at": str(data.get("event_at") or data.get("happened_at") or ""),
                        "content_hash": str(data.get("content_hash") or sha_text(str(data.get("metadata_json") or "") + source_record + child_id)),
                        "sync_status": str(data.get("sync_status") or sync_status),
                        "parse_status": str(data.get("parse_status") or "parsed"),
                        "consumption_lane_id": str(data.get("consumption_lane_id") or consumption_lane),
                    }
                )
            conn.executemany(
                f"""
                UPDATE "{table}"
                SET row_type=:row_type,
                    source_record_id=:source_record_id,
                    source_lane_id=:source_lane_id,
                    source_family=:source_family,
                    source_provider=:source_provider,
                    source_artifact_id=:source_artifact_id,
                    source_artifact_path=:source_artifact_path,
                    source_event_id=:source_event_id,
                    event_at=:event_at,
                    content_hash=:content_hash,
                    sync_status=:sync_status,
                    parse_status=:parse_status,
                    consumption_lane_id=:consumption_lane_id,
                    machine_accessible=1,
                    updated_at=CURRENT_TIMESTAMP
                WHERE "{id_col}"=:id
                """,
                updates,
            )
            touched[table] = len(updates)
    return touched


def run_typed_ready(*, repair_schema: bool = False, backfill_existing: bool = False) -> dict[str, Any]:
    started = now_iso()
    with suite_db.connect_postgres() if suite_db.is_postgres() else sqlite3.connect(ROOT / "runtime" / "db" / "suite-v1.5.sqlite3") as conn:
        if not suite_db.is_postgres():
            conn.row_factory = sqlite3.Row
        before = table_snapshot(conn)
        ensure_all_child_typed_schema(conn, repair=repair_schema)
        registry_count = seed_registry(conn)
        touched = backfill_child_typed_rows(conn)
        existing_backfilled = backfill_existing_aichats(conn) if backfill_existing else 0
        after = table_snapshot(conn)
        missing = {}
        orphan_counts = {}
        duplicate_pk = {}
        for table in CHILD_TABLE_NAMES:
            id_col = CHILD_TABLE_ID_COLUMNS[table]
            missing[table] = {
                "id": int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}" WHERE COALESCE("{id_col}", \'\')=\'\'').fetchone()["n"] or 0),
                "palimpsest_id": int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}" WHERE COALESCE(palimpsest_id, \'\')=\'\'').fetchone()["n"] or 0),
                "row_type": int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}" WHERE COALESCE(row_type, \'\')=\'\'').fetchone()["n"] or 0),
                "source_lane_id": int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}" WHERE COALESCE(source_lane_id, \'\')=\'\'').fetchone()["n"] or 0),
                "source_record_id": int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}" WHERE COALESCE(source_record_id, \'\')=\'\'').fetchone()["n"] or 0),
            }
            orphan_counts[table] = int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}" c LEFT JOIN palimpsest p ON p.palimpsest_id=c.palimpsest_id WHERE p.palimpsest_id IS NULL').fetchone()["n"] or 0)
            duplicate_pk[table] = int(conn.execute(f'SELECT COUNT(*) AS n FROM (SELECT "{id_col}" FROM "{table}" GROUP BY "{id_col}" HAVING COUNT(*)>1) d').fetchone()["n"] or 0)
        registry_rows = int(conn.execute("SELECT COUNT(*) AS n FROM suite_data_registry").fetchone()["n"] or 0)
        return {
            "ok": True,
            "started_at": started,
            "finished_at": now_iso(),
            "repair_schema": repair_schema,
            "backfill_existing": backfill_existing,
            "before": before,
            "after": after,
            "registry_rows_seeded_attempted": registry_count,
            "existing_aichats_backfilled": existing_backfilled,
            "registry_rows": registry_rows,
            "rows_touched": touched,
            "missing": missing,
            "orphan_counts": orphan_counts,
            "duplicate_primary_key_groups": duplicate_pk,
        }


def existing_chat_map(conn: Any) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    for row in conn.execute("SELECT aichat_id,palimpsest_id,source_lane_id,source_record_id,source_chat_id FROM aichats WHERE row_type='chat'"):
        data = {
            "aichat_chat_id": str(row["aichat_id"]),
            "palimpsest_id": str(row["palimpsest_id"]),
        }
        for key in (str(row["source_record_id"] or ""), str(row["source_chat_id"] or "")):
            if key:
                out[(str(row["source_lane_id"] or ""), key)] = data
    return out


def ensure_palimpsest_chat(conn: Any, chat: dict[str, Any], chat_map: dict[tuple[str, str], dict[str, str]]) -> dict[str, str]:
    lane = chat["source_lane_id"]
    source_record_id = chat["source_record_id"]
    if (lane, source_record_id) in chat_map:
        return chat_map[(lane, source_record_id)]
    row = conn.execute(
        """
        SELECT p.palimpsest_id, a.aichat_id
        FROM palimpsest p
        LEFT JOIN aichats a ON a.palimpsest_id=p.palimpsest_id AND a.row_type='chat'
        WHERE p.source_system='ai_chat'
          AND p.source_record_id=?
          AND p.source_table IN ('aichats','search_documents')
        LIMIT 1
        """,
        (source_record_id,),
    ).fetchone()
    if row:
        data = {"palimpsest_id": str(row["palimpsest_id"]), "aichat_chat_id": str(row["aichat_id"] or stable("aichat_chat_", lane, source_record_id))}
        chat_map[(lane, source_record_id)] = data
        return data
    palimpsest_id = item_id("agent_session", lane, source_record_id)
    aichat_chat_id = stable("aichat_chat_", lane, source_record_id)
    meta = {
        "aichat_chat_id": aichat_chat_id,
        "source_lane_id": lane,
        "source_provider": chat["source_provider"],
        "source_artifact_id": chat["source_artifact_id"],
        "message_count": chat.get("message_count", 0),
        "first_message_at": chat.get("event_at", ""),
        "last_message_at": chat.get("last_message_at", ""),
        "machine_accessible": True,
    }
    conn.execute(
        """
        INSERT INTO palimpsest(
            palimpsest_id,kind,category,subcategory,feature_key,tool_key,title,summary,status,
            source_system,source_table,source_record_id,source_path,happened_at,captured_at,privacy_level,
            content_hash,metadata_json
        )
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(palimpsest_id) DO UPDATE SET
            title=excluded.title,
            summary=excluded.summary,
            source_path=excluded.source_path,
            happened_at=excluded.happened_at,
            captured_at=excluded.captured_at,
            content_hash=excluded.content_hash,
            metadata_json=excluded.metadata_json,
            updated_at=CURRENT_TIMESTAMP
        """,
        (
            palimpsest_id, "agent_session", "personal_data", "ai_chat", "ai_chat_ingest", "assistant_usage_index",
            chat["title"], chat["summary"], "active", "ai_chat", "aichats", source_record_id,
            chat["source_path"], chat["event_at"], chat["captured_at"], "private", chat["content_hash"], json_text(meta),
        ),
    )
    data = {"palimpsest_id": palimpsest_id, "aichat_chat_id": aichat_chat_id}
    chat_map[(lane, source_record_id)] = data
    return data


def base_aichat_row(**overrides: Any) -> dict[str, Any]:
    row = {column: "" for column in AICHAT_COLUMNS}
    row.update({column: 0 for column in INTEGER_COLUMNS})
    row.update({
        "kind": overrides.get("row_type", "chat"),
        "title": "",
        "summary": "",
        "source_system": "ai_chat",
        "happened_at": overrides.get("event_at", ""),
        "captured_at": now_iso(),
        "privacy_level": "private",
        "metadata_json": "{}",
        "conversation_text": "",
        "source_family": "ai_chat",
        "machine_accessible": 1,
        "content_json": "{}",
    })
    row.update(overrides)
    row["kind"] = row.get("row_type") or row.get("kind") or "chat"
    row["happened_at"] = row.get("event_at") or row.get("happened_at") or ""
    row["content_hash"] = row.get("content_hash") or sha_text(row.get("content_text") or row.get("content_json") or row.get("source_record_id"))
    for key, value in list(row.items()):
        if key not in INTEGER_COLUMNS and isinstance(value, str):
            row[key] = db_text(value)
    return row


def existing_aichat_hashes(conn: Any, lanes: set[str]) -> dict[str, str]:
    if not lanes:
        return {}
    placeholders = ",".join("?" for _ in lanes)
    return {
        str(row["aichat_id"]): str(row["content_hash"] or "")
        for row in conn.execute(
            f"SELECT aichat_id, content_hash FROM aichats WHERE source_lane_id IN ({placeholders})",
            tuple(sorted(lanes)),
        )
    }


def changed_aichat_rows(
    rows: list[dict[str, Any]],
    known_hashes: dict[str, str],
) -> tuple[list[dict[str, Any]], Counter]:
    def freshness_key(row: dict[str, Any]) -> tuple[str, str, str]:
        return (
            str(row.get("source_artifact_mtime") or ""),
            str(row.get("event_at") or row.get("happened_at") or ""),
            str(row.get("captured_at") or ""),
        )

    latest_by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        aichat_id = str(row.get("aichat_id") or "")
        if aichat_id:
            previous = latest_by_id.get(aichat_id)
            if previous is None or freshness_key(row) >= freshness_key(previous):
                latest_by_id[aichat_id] = row

    changed: list[dict[str, Any]] = []
    counts: Counter = Counter()
    for aichat_id, row in latest_by_id.items():
        content_hash = str(row.get("content_hash") or "")
        previous = known_hashes.get(aichat_id)
        if previous is None:
            counts["insert_candidates"] += 1
            changed.append(row)
        elif previous != content_hash:
            counts["update_candidates"] += 1
            changed.append(row)
        else:
            counts["skipped_unchanged"] += 1
        known_hashes[aichat_id] = content_hash
    counts["deduped_rows_seen"] += len(latest_by_id)
    counts["duplicate_rows_within_batch"] += max(len(rows) - len(latest_by_id), 0)
    return changed, counts


def attach_mother_metadata(conn: Any, rows: list[dict[str, Any]]) -> None:
    """This lane writes directly via upsert_aichat_rows and bypasses
    manager.upsert_child, so it must attach the same mother-registry linkage
    that path attaches, or verify_mother_metadata flags every row here as
    missing (found live 2026-07-05: 31,531 rows regressed after this lane
    kept writing without it)."""
    registries: dict[str, dict[str, str]] = {}
    for row in rows:
        row_type = str(row.get("row_type") or "chat")
        registry = registries.get(row_type)
        if registry is None:
            registry = sync_manager.ensure_row_type_registry(conn, "aichats", row_type)
            registries[row_type] = registry
        record = {**row, "table": "aichats"}
        row["metadata_json"] = sync_manager.child_metadata_with_mother(
            record,
            str(row.get("palimpsest_id") or ""),
            str(row.get("aichat_id") or ""),
            registry,
        )


def upsert_aichat_rows(conn: Any, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    columns = AICHAT_COLUMNS
    insert_cols = ",".join(columns)
    values = ",".join(":" + col for col in columns)
    update_cols = [col for col in columns if col != "aichat_id"]
    updates = ",\n            ".join(f"{col}=excluded.{col}" for col in update_cols)
    sql = f"""
        INSERT INTO aichats({insert_cols})
        VALUES({values})
        ON CONFLICT(aichat_id) DO UPDATE SET
            {updates},
            updated_at=CURRENT_TIMESTAMP
    """
    conn.executemany(sql, rows)


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def artifact(path: Path, lane: str, provider: str) -> dict[str, Any]:
    stat = path.stat()
    digest = file_sha256(path)
    return {
        "source_lane_id": lane,
        "source_provider": provider,
        "source_artifact_id": stable("aichat_art_", lane, digest),
        "source_artifact_path": str(path),
        "source_artifact_sha256": digest,
        "source_artifact_size_bytes": stat.st_size,
        "source_artifact_mtime": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat().replace("+00:00", "Z"),
    }


def emit_chat(conn: Any, chat: dict[str, Any], rows: list[dict[str, Any]], chat_map: dict[tuple[str, str], dict[str, str]]) -> dict[str, str]:
    ids = ensure_palimpsest_chat(conn, chat, chat_map)
    chat_row = base_aichat_row(
        **chat,
        aichat_id=ids["aichat_chat_id"],
        palimpsest_id=ids["palimpsest_id"],
        aichat_chat_id=ids["aichat_chat_id"],
        row_type="chat",
        kind="chat",
        metadata_json=json_text(chat.get("metadata", {})),
    )
    rows.append(chat_row)
    return ids


def parse_codex(conn: Any, chat_map: dict[tuple[str, str], dict[str, str]]) -> tuple[list[dict[str, Any]], Counter]:
    root = AI_SOURCE_LANES["codex_local"]["root"]
    out: list[dict[str, Any]] = []
    counts = Counter()
    if not root.exists():
        return out, counts
    for path in sorted(root.rglob("*.jsonl")):
        art = artifact(path, "codex_local", "codex_session_jsonl")
        source_chat_id = path.stem
        source_record_id = source_chat_id
        fallback = path_mtime(path)
        file_rows = list(iter_jsonl(path))
        times = [normalize_time(row.get("timestamp"), fallback) for row in file_rows if row.get("timestamp")]
        event_at = min(times) if times else fallback
        chat = {
            **art,
            "source_record_id": source_record_id,
            "source_chat_id": source_chat_id,
            "source_session_id": source_chat_id,
            "source_path": str(path),
            "title": f"Codex session {source_chat_id[:36]}",
            "summary": "Codex local session",
            "event_at": event_at,
            "captured_at": now_iso(),
            "content_hash": sha_text(str(path) + art["source_artifact_sha256"]),
            "message_count": 0,
            "metadata": {"source_lane_id": "codex_local", "source_path": str(path)},
        }
        ids = emit_chat(conn, chat, out, chat_map)
        model = ""
        models = Counter()
        message_count = 0
        token_totals = Counter()
        for idx, row in enumerate(file_rows):
            payload = row.get("payload") if isinstance(row.get("payload"), Mapping) else {}
            if row.get("type") == "turn_context" and isinstance(payload, Mapping):
                model = str(payload.get("model") or payload.get("model_slug") or model)
            row_type = str(row.get("type") or "")
            payload_type = str(payload.get("type") or "")
            ts = normalize_time(row.get("timestamp") or payload.get("timestamp"), fallback)
            if row_type == "message" and row.get("role"):
                role = role_norm(row.get("role"))
                text = content_text(row.get("content"))
                source_message_id = str(row.get("id") or f"{source_chat_id}:{idx}")
                out.append(message_row(ids, art, source_chat_id, source_message_id, "", idx, role, "message", model, ts, text, row))
                message_count += 1
                counts["message"] += 1
                continue
            if row_type == "response_item" and payload_type in {"message", "agent_message", "user_message", "reasoning", "agent_reasoning"}:
                role = role_norm(payload.get("role") or ("assistant" if "agent" in payload_type or payload_type == "reasoning" else "user"))
                text = content_text(payload.get("content") or payload.get("text") or payload.get("summary"))
                source_message_id = str(payload.get("id") or row.get("id") or f"{source_chat_id}:{idx}")
                msg_model = str(payload.get("model") or payload.get("model_slug") or model)
                if msg_model:
                    models[msg_model] += 1
                    model = msg_model
                out.append(message_row(ids, art, source_chat_id, source_message_id, "", idx, role, payload_type, msg_model, ts, text, payload))
                message_count += 1
                counts["message"] += 1
                continue
            if row_type == "event_msg" and payload_type == "token_count":
                info = payload.get("info") if isinstance(payload.get("info"), Mapping) else {}
                usage = info.get("last_token_usage") or info.get("total_token_usage") or {}
                fields = usage_fields(usage)
                token_totals.update({k: v for k, v in fields.items() if isinstance(v, int)})
                out.append(token_row(ids, art, source_chat_id, str(row.get("id") or f"{source_chat_id}:token:{idx}"), "", idx, model, ts, fields, payload))
                counts["token_receipt"] += 1
                continue
            if row_type == "response_item" and payload_type and payload_type not in {"message", "agent_message", "user_message", "reasoning", "agent_reasoning"}:
                tool = str(payload.get("name") or payload.get("tool_name") or payload_type)
                out.append(tool_row(ids, art, source_chat_id, str(payload.get("call_id") or payload.get("id") or f"{source_chat_id}:tool:{idx}"), idx, tool, "codex", ts, payload))
                counts["tool_call"] += 1
        out.append(model_usage_row(ids, art, source_chat_id, models, token_totals, event_at))
        counts["chat"] += 1
        chat["message_count"] = message_count
    return out, counts


def message_row(ids: dict[str, str], art: dict[str, Any], source_chat_id: str, source_message_id: str,
                parent_id: str, index: int, role: str, message_type: str, model: str,
                event_at: str, text: str, raw: Any) -> dict[str, Any]:
    return base_aichat_row(
        **art,
        aichat_id=stable("aichat_msg_", art["source_lane_id"], source_chat_id, source_message_id, index),
        palimpsest_id=ids["palimpsest_id"],
        aichat_chat_id=ids["aichat_chat_id"],
        row_type="message",
        title=f"{art['source_lane_id']} {role} message",
        summary=message_type,
        source_record_id=source_message_id,
        source_path=art["source_artifact_path"],
        event_at=event_at,
        captured_at=now_iso(),
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        source_parent_message_id=parent_id,
        source_row_number=index,
        role=role,
        model=model or "",
        content_text=text or "",
        conversation_text=text or "",
        content_json=json_text(raw),
        metadata_json=json_text({"message_type": message_type}),
        parse_status="parsed",
        sync_status="synced",
    )


def token_row(ids: dict[str, str], art: dict[str, Any], source_chat_id: str, source_event_id: str,
              source_message_id: str, index: int, model: str, event_at: str,
              fields: dict[str, Any], raw: Any) -> dict[str, Any]:
    meta = fields.pop("metadata_json", {})
    return base_aichat_row(
        **art,
        **fields,
        aichat_id=stable("aichat_tok_", art["source_lane_id"], source_chat_id, source_event_id, index),
        palimpsest_id=ids["palimpsest_id"],
        aichat_chat_id=ids["aichat_chat_id"],
        row_type="token_receipt",
        title=f"{art['source_lane_id']} token receipt",
        summary="provider token accounting",
        source_record_id=source_event_id,
        source_path=art["source_artifact_path"],
        event_at=event_at,
        captured_at=now_iso(),
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        source_event_id=source_event_id,
        source_row_number=index,
        model=model or "",
        content_json=json_text(raw),
        metadata_json=json_text(meta),
        parse_status="parsed",
        sync_status="synced",
    )


def tool_row(ids: dict[str, str], art: dict[str, Any], source_chat_id: str, source_event_id: str,
             index: int, tool_name: str, tool_provider: str, event_at: str, raw: Any) -> dict[str, Any]:
    return base_aichat_row(
        **art,
        aichat_id=stable("aichat_tool_", art["source_lane_id"], source_chat_id, source_event_id, index),
        palimpsest_id=ids["palimpsest_id"],
        aichat_chat_id=ids["aichat_chat_id"],
        row_type="tool_call",
        title=f"{art['source_lane_id']} tool call",
        summary=tool_name,
        source_record_id=source_event_id,
        source_path=art["source_artifact_path"],
        event_at=event_at,
        captured_at=now_iso(),
        source_chat_id=source_chat_id,
        source_event_id=source_event_id,
        source_row_number=index,
        tool_name=tool_name,
        tool_provider=tool_provider,
        content_text=content_text(raw)[:5000],
        content_json=json_text(raw),
        metadata_json=json_text({"tool_type": tool_name}),
        parse_status="parsed",
        sync_status="synced",
    )


def model_usage_row(ids: dict[str, str], art: dict[str, Any], source_chat_id: str, models: Counter,
                    token_totals: Counter, event_at: str) -> dict[str, Any]:
    model = ",".join(model for model, _ in models.most_common(8))
    return base_aichat_row(
        **art,
        aichat_id=stable("aichat_model_", art["source_lane_id"], source_chat_id, model or "unknown"),
        palimpsest_id=ids["palimpsest_id"],
        aichat_chat_id=ids["aichat_chat_id"],
        row_type="model_usage",
        title=f"{art['source_lane_id']} model usage",
        summary=model or "model not recorded",
        source_record_id=f"{source_chat_id}:model_usage",
        source_path=art["source_artifact_path"],
        event_at=event_at,
        captured_at=now_iso(),
        source_chat_id=source_chat_id,
        model=model,
        input_tokens=int(token_totals.get("input_tokens", 0)),
        output_tokens=int(token_totals.get("output_tokens", 0)),
        reasoning_tokens=int(token_totals.get("reasoning_tokens", 0)),
        cached_input_tokens=int(token_totals.get("cached_input_tokens", 0)),
        cache_creation_input_tokens=int(token_totals.get("cache_creation_input_tokens", 0)),
        cache_read_input_tokens=int(token_totals.get("cache_read_input_tokens", 0)),
        tool_tokens=int(token_totals.get("tool_tokens", 0)),
        total_tokens=int(token_totals.get("total_tokens", 0)),
        metadata_json=json_text({"models": dict(models)}),
        parse_status="parsed",
        sync_status="synced",
    )


def parse_claude_local(conn: Any, chat_map: dict[tuple[str, str], dict[str, str]]) -> tuple[list[dict[str, Any]], Counter]:
    root = AI_SOURCE_LANES["claude_local"]["root"]
    out: list[dict[str, Any]] = []
    counts = Counter()
    if not root.exists():
        return out, counts
    for path in sorted(root.rglob("*.jsonl")):
        rows = list(iter_jsonl(path))
        if not rows:
            continue
        art = artifact(path, "claude_local", "claude_code_jsonl")
        source_chat_id = str(next((r.get("sessionId") for r in rows if r.get("sessionId")), path.stem))
        fallback = path_mtime(path)
        event_at = min((normalize_time(r.get("timestamp"), fallback) for r in rows if r.get("timestamp")), default=fallback)
        chat = {**art, "source_record_id": source_chat_id, "source_chat_id": source_chat_id, "source_session_id": source_chat_id,
                "source_path": str(path), "title": f"Claude session {source_chat_id[:36]}", "summary": "Claude local session",
                "event_at": event_at, "captured_at": now_iso(), "content_hash": sha_text(str(path) + art["source_artifact_sha256"]),
                "metadata": {"source_lane_id": "claude_local", "source_path": str(path)}}
        ids = emit_chat(conn, chat, out, chat_map)
        models = Counter()
        token_totals = Counter()
        for idx, row in enumerate(rows):
            msg = row.get("message") if isinstance(row.get("message"), Mapping) else {}
            role = role_norm(msg.get("role") or row.get("type"))
            if role not in {"user", "assistant"}:
                continue
            model = str(msg.get("model") or msg.get("model_slug") or "")
            if model:
                models[model] += 1
            source_message_id = str(row.get("uuid") or msg.get("id") or f"{source_chat_id}:{idx}")
            ts = normalize_time(row.get("timestamp") or row.get("created_at"), fallback)
            out.append(message_row(ids, art, source_chat_id, source_message_id, str(row.get("parentUuid") or ""), idx, role, str(msg.get("type") or row.get("type") or "message"), model, ts, content_text(msg.get("content")), row))
            counts["message"] += 1
            usage = msg.get("usage") if isinstance(msg.get("usage"), Mapping) else {}
            if usage:
                fields = usage_fields(usage)
                token_totals.update({k: v for k, v in fields.items() if isinstance(v, int)})
                out.append(token_row(ids, art, source_chat_id, f"{source_message_id}:usage", source_message_id, idx, model, ts, fields, usage))
                counts["token_receipt"] += 1
            for cidx, item in enumerate(msg.get("content") if isinstance(msg.get("content"), list) else []):
                if isinstance(item, Mapping) and str(item.get("type") or "").startswith("tool"):
                    out.append(tool_row(ids, art, source_chat_id, str(item.get("id") or f"{source_message_id}:tool:{cidx}"), idx, str(item.get("name") or item.get("type")), "claude", ts, item))
                    counts["tool_call"] += 1
        out.append(model_usage_row(ids, art, source_chat_id, models, token_totals, event_at))
        counts["chat"] += 1
    return out, counts


def conversation_payloads(root: Path, provider: str) -> Iterable[tuple[Path, Any]]:
    if not root.exists():
        return
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        if path.suffix.lower() == ".json" and "conversation" in path.name.lower():
            try:
                payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            except (OSError, json.JSONDecodeError):
                continue
            rows = payload if isinstance(payload, list) else [payload]
            if provider == "gpt" and any(isinstance(row, Mapping) and isinstance(row.get("mapping"), Mapping) for row in rows):
                yield path, payload
            if provider == "claude" and any(isinstance(row, Mapping) and (row.get("chat_messages") is not None or row.get("uuid")) for row in rows):
                yield path, payload
        elif path.suffix.lower() == ".zip" and not path.with_suffix("").is_dir():
            try:
                with zipfile.ZipFile(path) as archive:
                    for member in sorted(archive.namelist()):
                        if "conversation" not in Path(member).name.lower() or not member.endswith(".json"):
                            continue
                        info = archive.getinfo(member)
                        if info.file_size > 50 * 1024 * 1024:
                            continue
                        payload = json.loads(archive.read(member).decode("utf-8"))
                        yield path, payload
            except Exception:
                continue


def parse_chatgpt_web(conn: Any, chat_map: dict[tuple[str, str], dict[str, str]]) -> tuple[list[dict[str, Any]], Counter]:
    out: list[dict[str, Any]] = []
    counts = Counter()
    for path, payload in conversation_payloads(AI_SOURCE_LANES["chatgpt_web"]["root"], "gpt"):
        art = artifact(path, "chatgpt_web", "chatgpt_web_export")
        conversations = payload if isinstance(payload, list) else [payload]
        for cidx, conv in enumerate(conversations):
            if not isinstance(conv, Mapping) or not isinstance(conv.get("mapping"), Mapping):
                continue
            source_chat_id = str(conv.get("conversation_id") or conv.get("id") or f"{path.stem}:{cidx}")
            event_at = normalize_time(conv.get("create_time") or conv.get("update_time"), art["source_artifact_mtime"])
            chat = {**art, "source_record_id": source_chat_id, "source_chat_id": source_chat_id, "source_conversation_id": source_chat_id,
                    "source_path": str(path), "title": str(conv.get("title") or f"ChatGPT {source_chat_id[:24]}")[:180],
                    "summary": "ChatGPT web conversation", "event_at": event_at, "captured_at": now_iso(),
                    "content_hash": sha_text(source_chat_id), "metadata": {"default_model_slug": conv.get("default_model_slug")}}
            ids = emit_chat(conn, chat, out, chat_map)
            models = Counter()
            for midx, (node_id, node) in enumerate(conv["mapping"].items()):
                if not isinstance(node, Mapping) or not isinstance(node.get("message"), Mapping):
                    continue
                msg = node["message"]
                author = msg.get("author") if isinstance(msg.get("author"), Mapping) else {}
                role = role_norm(author.get("role") or msg.get("role"))
                metadata = msg.get("metadata") if isinstance(msg.get("metadata"), Mapping) else {}
                model = str(metadata.get("model_slug") or conv.get("default_model_slug") or "")
                if model:
                    models[model] += 1
                source_message_id = str(msg.get("id") or node_id)
                parent_id = str(node.get("parent") or metadata.get("parent_id") or "")
                ts = normalize_time(msg.get("create_time") or msg.get("update_time"), event_at)
                out.append(message_row(ids, art, source_chat_id, source_message_id, parent_id, midx, role, str((msg.get("content") or {}).get("content_type") if isinstance(msg.get("content"), Mapping) else "message"), model, ts, content_text(msg.get("content")), msg))
                counts["message"] += 1
                if role == "tool":
                    out.append(tool_row(ids, art, source_chat_id, source_message_id, midx, str(author.get("name") or metadata.get("recipient") or "chatgpt_tool"), "chatgpt", ts, msg))
                    counts["tool_call"] += 1
            out.append(model_usage_row(ids, art, source_chat_id, models, Counter(), event_at))
            counts["chat"] += 1
    return out, counts


def parse_claude_web(conn: Any, chat_map: dict[tuple[str, str], dict[str, str]]) -> tuple[list[dict[str, Any]], Counter]:
    out: list[dict[str, Any]] = []
    counts = Counter()
    for path, payload in conversation_payloads(AI_SOURCE_LANES["claude_web"]["root"], "claude"):
        art = artifact(path, "claude_web", "claude_web_export")
        conversations = payload if isinstance(payload, list) else [payload]
        for cidx, conv in enumerate(conversations):
            if not isinstance(conv, Mapping) or not (conv.get("uuid") or isinstance(conv.get("chat_messages"), list)):
                continue
            source_chat_id = str(conv.get("uuid") or conv.get("id") or f"{path.stem}:{cidx}")
            event_at = normalize_time(conv.get("created_at") or conv.get("updated_at"), art["source_artifact_mtime"])
            chat = {**art, "source_record_id": source_chat_id, "source_chat_id": source_chat_id, "source_conversation_id": source_chat_id,
                    "source_path": str(path), "title": str(conv.get("name") or f"Claude web {source_chat_id[:24]}")[:180],
                    "summary": "Claude web conversation", "event_at": event_at, "captured_at": now_iso(),
                    "content_hash": sha_text(source_chat_id), "metadata": {"account": conv.get("account")}}
            ids = emit_chat(conn, chat, out, chat_map)
            for midx, msg in enumerate(conv.get("chat_messages") if isinstance(conv.get("chat_messages"), list) else []):
                if not isinstance(msg, Mapping):
                    continue
                role = role_norm(msg.get("sender") or msg.get("role"))
                source_message_id = str(msg.get("uuid") or f"{source_chat_id}:{midx}")
                ts = normalize_time(msg.get("created_at") or msg.get("updated_at"), event_at)
                out.append(message_row(ids, art, source_chat_id, source_message_id, str(msg.get("parent_message_uuid") or ""), midx, role, "message", "", ts, content_text(msg.get("text") or msg.get("content")), msg))
                counts["message"] += 1
            out.append(model_usage_row(ids, art, source_chat_id, Counter(), Counter(), event_at))
            counts["chat"] += 1
    return out, counts


PARSERS = {
    "codex_local": parse_codex,
    "claude_local": parse_claude_local,
    "chatgpt_web": parse_chatgpt_web,
    "claude_web": parse_claude_web,
}


def run_sync(lanes: set[str] | None = None) -> dict[str, Any]:
    started = now_iso()
    before: dict[str, int] = {}
    selected_lanes = lanes or set(PARSERS)
    active_lanes = [lane for lane in PARSERS if lane in selected_lanes]
    with suite_db.connect_postgres() if suite_db.is_postgres() else sqlite3.connect(ROOT / "runtime" / "db" / "suite-v1.5.sqlite3") as conn:
        if not suite_db.is_postgres():
            conn.row_factory = sqlite3.Row
        before["palimpsest"] = int(conn.execute("SELECT COUNT(*) FROM palimpsest").fetchone()[0])
        before["aichats"] = int(conn.execute("SELECT COUNT(*) FROM aichats").fetchone()[0])
        ensure_aichat_schema(conn, repair=False)
        runtime_ready = validate_aichat_runtime_ready(conn)
        write_action_progress(
            "child sync schema ready",
            16,
            current_item="aichats runtime schema checked",
            sync_db_rows_before=before["aichats"],
            legacy_backfill_required_rows=progress_int(runtime_ready.get("legacy_backfill_required_rows")),
            done=0,
            total=0,
        )
        chat_map = existing_chat_map(conn)
        known_hashes = existing_aichat_hashes(conn, selected_lanes)
        counts = Counter()
        write_counts = Counter()
        for lane_index, lane in enumerate(active_lanes, start=1):
            parser = PARSERS[lane]
            lane_base_pct = 16 + round(44 * (lane_index - 1) / max(len(active_lanes), 1))
            write_action_progress(
                f"parse {lane}",
                lane_base_pct,
                current_item=lane,
                parsed_counts=dict(counts),
                done=progress_int(write_counts.get("deduped_rows_seen")),
                total=progress_int(write_counts.get("deduped_rows_seen")),
            )
            rows, parser_counts = parser(conn, chat_map)
            counts.update(parser_counts)
            changed_rows, changed_counts = changed_aichat_rows(rows, known_hashes)
            write_counts.update(changed_counts)
            total_seen = progress_int(write_counts.get("deduped_rows_seen"))
            write_action_progress(
                f"child sync {lane}",
                lane_base_pct + 6,
                current_item=lane,
                parsed_counts=dict(counts),
                done=total_seen,
                total=total_seen,
                sync_inserted=progress_int(write_counts.get("insert_candidates")),
                sync_updated=progress_int(write_counts.get("update_candidates")),
                sync_skipped=progress_int(write_counts.get("skipped_unchanged")),
                sync_source_rows_seen=total_seen,
            )
            attach_mother_metadata(conn, changed_rows)
            batch_total = len(changed_rows)
            batch_written = 0
            while changed_rows:
                upsert_aichat_rows(conn, changed_rows[:5000])
                batch_written += min(5000, len(changed_rows))
                del changed_rows[:5000]
                write_action_progress(
                    f"write {lane}",
                    lane_base_pct + 8,
                    current_item=f"{lane} {batch_written}/{batch_total}",
                    parsed_counts=dict(counts),
                    done=total_seen,
                    total=total_seen,
                    sync_inserted=progress_int(write_counts.get("insert_candidates")),
                    sync_updated=progress_int(write_counts.get("update_candidates")),
                    sync_skipped=progress_int(write_counts.get("skipped_unchanged")),
                    sync_source_rows_seen=total_seen,
                )
        after_p = int(conn.execute("SELECT COUNT(*) FROM palimpsest").fetchone()[0])
        after_a = int(conn.execute("SELECT COUNT(*) FROM aichats").fetchone()[0])
        row_types = {str(r["row_type"]): int(r["n"]) for r in conn.execute("SELECT row_type, COUNT(*) AS n FROM aichats GROUP BY row_type ORDER BY row_type")}
        lane_counts = {str(r["source_lane_id"]): int(r["n"]) for r in conn.execute("SELECT source_lane_id, COUNT(*) AS n FROM aichats GROUP BY source_lane_id ORDER BY source_lane_id")}
        missing = {
            "aichat_id": int(conn.execute("SELECT COUNT(*) FROM aichats WHERE COALESCE(aichat_id,'')=''").fetchone()[0]),
            "row_type": int(conn.execute("SELECT COUNT(*) FROM aichats WHERE COALESCE(row_type,'')=''").fetchone()[0]),
            "source_lane_id": int(conn.execute("SELECT COUNT(*) FROM aichats WHERE COALESCE(source_lane_id,'')=''").fetchone()[0]),
            "source_record_id": int(conn.execute("SELECT COUNT(*) FROM aichats WHERE COALESCE(source_record_id,'')=''").fetchone()[0]),
        }
    return {
        "ok": True,
        "started_at": started,
        "finished_at": now_iso(),
        "before": before,
        "after": {"palimpsest": after_p, "aichats": after_a},
        "registry_rows_seeded": 0,
        "existing_aichats_backfilled": 0,
        "runtime_ready": runtime_ready,
        "selected_lanes": sorted(selected_lanes),
        "parsed_counts": dict(counts),
        "write_counts": dict(write_counts),
        "row_types": row_types,
        "source_lanes": lane_counts,
        "missing_required_counts": missing,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--typed-ready", action="store_true", help="Prepare all child tables for registry-backed typed rows without source sync")
    parser.add_argument("--repair-schema", action="store_true", help="Allow explicit schema DDL/repair. Never use this from routine pulls while writers are active.")
    parser.add_argument("--backfill-existing", action="store_true", help="With --typed-ready, run broad legacy aichats backfill while writers are idle.")
    parser.add_argument("--lane", action="append", choices=sorted(PARSERS), help="Sync only one source lane; may be repeated")
    parser.add_argument("--web-export-dir", default=str(Path.home() / "Downloads"), help="Folder containing ChatGPT/Claude web exports")
    args = parser.parse_args()
    web_export_dir = Path(args.web_export_dir).expanduser()
    AI_SOURCE_LANES["chatgpt_web"]["root"] = web_export_dir
    AI_SOURCE_LANES["claude_web"]["root"] = web_export_dir
    if args.repair_schema and not args.typed_ready:
        parser.error("--repair-schema is only valid with --typed-ready")
    if args.backfill_existing and not args.typed_ready:
        parser.error("--backfill-existing is only valid with --typed-ready")
    result = run_typed_ready(
        repair_schema=args.repair_schema,
        backfill_existing=args.backfill_existing,
    ) if args.typed_ready else run_sync(set(args.lane or []))
    print(json.dumps(result, indent=2, sort_keys=True) if args.json else result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
