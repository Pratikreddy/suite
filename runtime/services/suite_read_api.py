#!/usr/bin/env python3
"""Suite v1 read API.

Small stdlib HTTP server for the current Suite v1 UI. JSON files are import
sources only; request handlers serve lane status and materialized projections
from the local SQLite database.
"""

from __future__ import annotations

import argparse
import calendar as cal
import hashlib
import html
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from suite_bootstrap import agent_ops_file_status, ensure_install_layout


ROOT = Path(__file__).resolve().parents[2]
for package_root in (ROOT / "palimpsest", ROOT / "switchboard"):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))
GATE_PATH = ROOT / "suite-data-gate.json"
PROJECT_TREE_PATH = ROOT / "switchboard" / "switchboard" / "evidence" / "project-tree-projection.json"
BRIC_REGISTRY_PATH = ROOT / "switchboard" / "switchboard" / "evidence" / "brick-registry.json"
DESKTOP_ROOT = Path("/Users/p/Desktop")
SWITCHBOARD_TASK_LEDGER_ROOTS = (DESKTOP_ROOT / "main", DESKTOP_ROOT / "work")
MEETINGS_PATH = ROOT / "documentation" / "2026-06-01-suite-v1-meeting-library-full-sweep.json"
MEETING_EXTRACTOR_ROOT = ROOT / "palimpsest" / "meeting-extractor"
PALIMPSEST_FAST_HTML = ROOT / "palimpsest" / "html" / "palimpsest_fast.html"
MEETING_INDEX_PATH = MEETING_EXTRACTOR_ROOT / "state" / "meetings_index.json"
SOURCE_REFS_PATH = ROOT / "documentation" / "2026-06-01-suite-v1-local-source-ref-index.json"
ACTIONS_DIR = ROOT / "runtime" / "actions"
MEETING_BRIC = ROOT / "palimpsest" / "meeting-extractor" / "scripts" / "meeting_bric.py"
RAG_RETRIEVAL_BUILD = ROOT / "palimpsest" / "tools" / "rag_retrieval_build.py"
ASSISTANT_USAGE_BUILD = ROOT / "palimpsest" / "tools" / "assistant_usage_index.py"
PALIMPSEST_PRIVATE_ROOT = ROOT / "palimpsest" / "private" / "palimpsest-rag"
ASSISTANT_TIMELINE_RECORDS = PALIMPSEST_PRIVATE_ROOT / "timeline" / "assistant_ingestion_records.jsonl"
ASSISTANT_USAGE_INDEX_ROOT = PALIMPSEST_PRIVATE_ROOT / "index" / "assistant-usage" / "v2"
ASSISTANT_USAGE_LATEST = ASSISTANT_USAGE_INDEX_ROOT / "latest.json"
ASSISTANT_LATEST_MANIFEST = PALIMPSEST_PRIVATE_ROOT / "manifests" / "latest.json"
SUITE_PYTHON = ROOT / "runtime" / "venv" / "bin" / "python"
TWIT_ROOT = ROOT / "palimpsest" / "tools" / "twitter"
TWIT_PYTHON = Path("/Users/p/Desktop/main/twit/.venv/bin/python")
TWIT_RUNTIME_DIR = ROOT / "runtime" / "twitter"
TWIT_EXPORT_DIR = ROOT / "runtime" / "exports" / "palimpsest" / "twitter"
TWIT_DB = TWIT_RUNTIME_DIR / "db" / "twit.db"
XSCRAPIN_ROOT = Path("/Users/p/Desktop/main/xscrapin")
XSCRAPIN_PYTHON = XSCRAPIN_ROOT / ".venv" / "bin" / "python"
XSCRAPIN_MAIN = XSCRAPIN_ROOT / "main.py"
SCHEMA_VERSION = "suite-node-read-api-v1"
LANE_SCHEMA_VERSION = "suite-lane-status-v1"
NODE_ID = "suite-v1-local-manager"
NODE_TYPE = "manager"
PRIVACY_DEFAULT = "private"
DEFAULT_STORAGE = {"engine": "sqlite", "path": "runtime/suite-v1.sqlite3"}
CODE_EXTENSIONS = frozenset({".py", ".sh"})
LOC_EXCLUDED_PARTS = frozenset({".git", "__pycache__", ".pytest_cache", "archive", "runtime/logs", "runtime"})
UPTIME_RETENTION_DAYS = 7
UPTIME_POLL_SECONDS = 60
ASSISTANT_SOURCE_INVENTORY_CACHE: dict[str, Any] = {"stamp": None, "cards": []}
DB_FRESHNESS_CACHE: dict[str, float] = {"checked_at": 0.0}
DB_FRESHNESS_CHECK_SECONDS = 15.0
SEARCH_ROOTS = ("palimpsest", "agent_ops")
PALIMPSEST_STREAM_LANES = {"x": "x_scraper", "meeting": "meeting_transcriber", "ai_chat": "ai_chat_ingest"}
PALIMPSEST_NEWSPAPER_SECTIONS = ("finance", "sports", "global_news", "meetings", "stats_maps", "agent_ops")
AGENT_OPS_FEATURE_LANES = {
    "agentops-md": "agentops_md",
    "research-md": "research_md",
    "mistakes-md": "mistakes_md",
    "insultbench-md": "insultbench_md",
}
AGENT_OPS_CANONICAL_IMPORT_PATH = ROOT / "documentation" / "imports" / "2026-06-01-agent-ops-canonical-agent-chrome-import.json"
AGENT_OPS_MANAGER_IMPORT_PATH = ROOT / "documentation" / "imports" / "2026-06-01-agent-ops-manager-files-import.json"
PAYLOAD_SOURCES = {
    "suite_data_gate": GATE_PATH,
    "project_tree": PROJECT_TREE_PATH,
    "bric_registry": BRIC_REGISTRY_PATH,
    "meetings": MEETINGS_PATH,
    "source_refs": SOURCE_REFS_PATH,
}
DB_WRITE_LOCK = threading.Lock()


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        super().__exit__(exc_type, exc_value, traceback)
        self.close()
        return False


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def gate_source() -> dict[str, Any]:
    return load_json(GATE_PATH, {})


def storage_info(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    storage = (cfg or gate_source()).get("storage", {}) or {}
    return {
        "engine": str(storage.get("engine") or DEFAULT_STORAGE["engine"]),
        "path": str(storage.get("path") or DEFAULT_STORAGE["path"]),
    }


def database_path(cfg: dict[str, Any] | None = None) -> Path:
    path = Path(storage_info(cfg)["path"])
    return path if path.is_absolute() else ROOT / path


def ensure_database() -> None:
    db_path = database_path()
    now = time.monotonic()
    if db_path.exists() and now - DB_FRESHNESS_CACHE.get("checked_at", 0.0) < DB_FRESHNESS_CHECK_SECONDS:
        return
    ensure_install_layout(ROOT)
    cfg = gate_source()
    db_path = database_path(cfg)
    if not _db_is_stale(db_path, cfg):
        DB_FRESHNESS_CACHE["checked_at"] = now
        return
    with DB_WRITE_LOCK:
        if not _db_is_stale(db_path, cfg):
            DB_FRESHNESS_CACHE["checked_at"] = time.monotonic()
            return
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db_path, timeout=30, factory=ClosingConnection) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 30000")
            _create_schema(conn)
            _clear_rows(conn)
            _insert_meta(conn, cfg)
            _insert_lanes(conn, cfg)
            _insert_payloads(conn, cfg)
            _insert_timeline_activities(conn)
            _insert_code_metrics(conn)
            _insert_switchboard_task_ledger(conn)
            _insert_search_documents(conn)
            _insert_searchability_audit(conn)
            _insert_canonical_items(conn)
            _drop_legacy_projection_tables(conn)
        DB_FRESHNESS_CACHE["checked_at"] = time.monotonic()


def _db_is_stale(db_path: Path, cfg: dict[str, Any]) -> bool:
    if not db_path.exists():
        return True
    if _db_missing_table(db_path, "code_metrics") or _db_missing_columns(db_path, "code_metrics", {"lane_key"}):
        return True
    if (
        _db_missing_table(db_path, "uptime_samples")
        or _db_missing_table(db_path, "items")
        or _db_missing_table(db_path, "item_text")
        or _db_missing_table(db_path, "item_links")
        or _db_missing_table(db_path, "item_tags")
        or _db_missing_table(db_path, "item_relations")
        or _db_missing_table(db_path, "item_events")
        or _db_missing_table(db_path, "item_exports")
        or _db_missing_table(db_path, "item_checks")
    ):
        return True
    if _db_missing_columns(
        db_path,
        "items",
        {
            "item_id",
            "item_type",
            "item_title",
            "item_summary",
            "item_status",
            "source_name",
            "source_table",
            "source_id",
            "privacy_level",
            "content_hash",
        },
    ):
        return True
    source_paths = {GATE_PATH, ROOT / "runtime/services/suite_read_api.py", PALIMPSEST_FAST_HTML, MEETING_INDEX_PATH, *PAYLOAD_SOURCES.values()}
    for external in (TWIT_DB, ASSISTANT_TIMELINE_RECORDS, ASSISTANT_USAGE_LATEST):
        if external.exists():
            source_paths.add(external)
    source_paths.update(_switchboard_task_ledger_source_paths())
    for row in iter_code_metric_rows():
        source_paths.add(ROOT / str(row["path"]))
    for root in (cfg.get("root_items", {}) or {}).values():
        for relative in root.get("materialized_files", []) or []:
            source_paths.add(ROOT / relative)
        for lane in (root.get("lanes", {}) or {}).values():
            for relative in lane.get("materialized_files", []) or []:
                source_paths.add(ROOT / relative)
    db_mtime = db_path.stat().st_mtime
    return any(path.exists() and path.stat().st_mtime > db_mtime for path in source_paths)


def _db_missing_table(db_path: Path, table: str) -> bool:
    try:
        with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
            row = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
            return row is None
    except sqlite3.Error:
        return True


def _db_missing_columns(db_path: Path, table: str, columns: set[str]) -> bool:
    try:
        with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
            present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            return not columns.issubset(present)
    except sqlite3.Error:
        return True


def _create_canonical_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items(
            item_id TEXT PRIMARY KEY,
            item_type TEXT NOT NULL,
            item_title TEXT NOT NULL,
            item_summary TEXT NOT NULL DEFAULT '',
            item_status TEXT NOT NULL DEFAULT 'active',
            source_name TEXT NOT NULL,
            source_table TEXT NOT NULL DEFAULT '',
            source_id TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL DEFAULT '',
            happened_at TEXT NOT NULL DEFAULT '',
            captured_at TEXT NOT NULL DEFAULT '',
            privacy_level TEXT NOT NULL DEFAULT 'private',
            node_id TEXT NOT NULL DEFAULT 'suite-v1-local-manager',
            content_hash TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (item_type <> ''),
            CHECK (item_title <> ''),
            CHECK (privacy_level IN ('private', 'internal', 'public_safe'))
        )
        """
    )
    conn.execute("DROP INDEX IF EXISTS ux_items_source")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_items_source
        ON items(source_name, source_table, source_id)
        WHERE source_name <> '' AND source_id <> ''
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_items_type_time ON items(item_type, happened_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_items_privacy ON items(privacy_level, item_status)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_items_status_time ON items(item_status, happened_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_items_source_lookup ON items(source_name, source_table, source_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_text(
            item_id TEXT PRIMARY KEY,
            body_text TEXT NOT NULL DEFAULT '',
            body_preview TEXT NOT NULL DEFAULT '',
            search_text TEXT NOT NULL DEFAULT '',
            text_policy TEXT NOT NULL DEFAULT 'private_summary',
            language TEXT NOT NULL DEFAULT 'en',
            word_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            CHECK (text_policy IN ('private_summary', 'private_full_text', 'public_safe_summary', 'blocked'))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_links(
            link_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL,
            link_kind TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            target TEXT NOT NULL,
            is_openable INTEGER NOT NULL DEFAULT 0,
            is_private INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            CHECK (link_kind IN ('source', 'open_target', 'external_url', 'file', 'media', 'repo', 'github', 'website'))
        )
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_item_links_unique_target
        ON item_links(item_id, link_kind, target)
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_links_item_kind ON item_links(item_id, link_kind)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_links_kind_target ON item_links(link_kind, target)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_tags(
            item_id TEXT NOT NULL,
            tag_key TEXT NOT NULL,
            tag_value TEXT NOT NULL,
            source_name TEXT NOT NULL DEFAULT 'system',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(item_id, tag_key, tag_value),
            FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_tags_key_value ON item_tags(tag_key, tag_value, item_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_relations(
            parent_item_id TEXT NOT NULL,
            child_item_id TEXT NOT NULL,
            relation_type TEXT NOT NULL,
            relation_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(parent_item_id, child_item_id, relation_type),
            FOREIGN KEY(parent_item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            FOREIGN KEY(child_item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            CHECK (relation_type IN ('belongs_to', 'mentions', 'depends_on', 'used_by', 'same_source_as', 'derived_from', 'exported_as', 'agent_worked_on', 'task_for_project', 'task_for_company', 'comment_on_post', 'summary_of'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_relations_child ON item_relations(child_item_id, relation_type)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_relations_parent ON item_relations(parent_item_id, relation_type)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_events(
            event_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            event_at TEXT NOT NULL,
            event_note TEXT NOT NULL DEFAULT '',
            actor TEXT NOT NULL DEFAULT 'system',
            node_id TEXT NOT NULL DEFAULT 'suite-v1-local-manager',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            CHECK (event_type IN ('captured', 'updated', 'annotated', 'rated', 'displayed', 'exported', 'blocked', 'verified'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_events_item_time ON item_events(item_id, event_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_events_type_time ON item_events(event_type, event_at DESC)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_exports(
            export_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL,
            target_name TEXT NOT NULL,
            export_state TEXT NOT NULL DEFAULT 'blocked',
            export_reason TEXT NOT NULL DEFAULT '',
            exported_payload_json TEXT NOT NULL DEFAULT '{}',
            exported_at TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            CHECK (target_name IN ('pratikr', 'local_newspaper', 'private_search', 'backup')),
            CHECK (export_state IN ('blocked', 'private_only', 'ready', 'exported'))
        )
        """
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_item_exports_target ON item_exports(item_id, target_name)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_exports_target_state ON item_exports(target_name, export_state, item_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_checks(
            item_id TEXT NOT NULL,
            check_name TEXT NOT NULL,
            check_state TEXT NOT NULL,
            check_note TEXT NOT NULL DEFAULT '',
            checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(item_id, check_name),
            FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
            CHECK (check_state IN ('pass', 'fail', 'warn', 'unknown'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_item_checks_name_state ON item_checks(check_name, check_state, item_id)")
    _create_canonical_views(conn)


def _create_canonical_views(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE VIEW IF NOT EXISTS v_items_join_map AS
        SELECT
            i.item_id,
            i.item_type,
            i.item_title,
            i.item_summary,
            i.source_name,
            i.source_table,
            i.source_id,
            i.happened_at,
            i.privacy_level,
            t.body_preview,
            COUNT(DISTINCT l.link_id) AS link_count,
            COUNT(DISTINCT e.event_id) AS event_count,
            COUNT(DISTINCT r.child_item_id) AS child_count
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        LEFT JOIN item_links l ON l.item_id = i.item_id
        LEFT JOIN item_events e ON e.item_id = i.item_id
        LEFT JOIN item_relations r ON r.parent_item_id = i.item_id
        GROUP BY i.item_id
        """
    )
    conn.execute(
        """
        CREATE VIEW IF NOT EXISTS v_item_relations_readable AS
        SELECT
            p.item_id AS parent_item_id,
            p.item_title AS parent_title,
            p.item_type AS parent_type,
            r.relation_type,
            c.item_id AS child_item_id,
            c.item_title AS child_title,
            c.item_type AS child_type,
            r.relation_note
        FROM item_relations r
        JOIN items p ON p.item_id = r.parent_item_id
        JOIN items c ON c.item_id = r.child_item_id
        """
    )
    conn.execute(
        """
        CREATE VIEW IF NOT EXISTS v_newspaper_ready_items AS
        SELECT
            i.item_id,
            i.item_type,
            i.item_title AS title,
            i.item_summary AS summary,
            t.body_preview,
            i.happened_at,
            i.source_name,
            i.privacy_level,
            COALESCE(MAX(CASE WHEN c.check_name = 'newspaper_quality' THEN c.check_state END), 'unknown') AS newspaper_quality,
            COALESCE(MAX(CASE WHEN c.check_name = 'export_safety' THEN c.check_state END), 'unknown') AS export_safety
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        LEFT JOIN item_checks c ON c.item_id = i.item_id
        WHERE i.item_status = 'active'
        GROUP BY i.item_id
        """
    )
    conn.execute(
        """
        CREATE VIEW IF NOT EXISTS v_export_gate AS
        SELECT
            i.item_id,
            i.item_type,
            i.item_title,
            i.privacy_level,
            e.target_name,
            e.export_state,
            e.export_reason,
            e.exported_at
        FROM items i
        JOIN item_exports e ON e.item_id = i.item_id
        """
    )


def _create_schema(conn: sqlite3.Connection) -> None:
    _create_canonical_schema(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lanes(
            root_key TEXT,
            lane_key TEXT,
            label TEXT,
            original_row TEXT,
            state TEXT,
            running INTEGER,
            exposure_state TEXT,
            ui_visible INTEGER,
            api_path TEXT,
            blocker TEXT,
            make_running_action TEXT,
            materialized_files_json TEXT,
            actions_json TEXT,
            freshness_json TEXT,
            PRIMARY KEY(root_key,lane_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS payloads(
            name TEXT PRIMARY KEY,
            source_path TEXT,
            generated_at TEXT,
            payload_json TEXT NOT NULL,
            freshness_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS code_metrics(
            path TEXT PRIMARY KEY,
            product TEXT NOT NULL,
            lane_key TEXT NOT NULL,
            layer TEXT NOT NULL,
            file_type TEXT NOT NULL,
            total_lines INTEGER NOT NULL,
            code_lines INTEGER NOT NULL
        )
        """
    )
    code_metric_columns = {row[1] for row in conn.execute("PRAGMA table_info(code_metrics)")}
    if "lane_key" not in code_metric_columns:
        conn.execute("ALTER TABLE code_metrics ADD COLUMN lane_key TEXT NOT NULL DEFAULT 'unknown'")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS uptime_samples(
            sampled_at TEXT NOT NULL,
            service TEXT NOT NULL,
            port INTEGER NOT NULL,
            pid INTEGER,
            alive INTEGER NOT NULL,
            listening INTEGER NOT NULL,
            uptime_seconds INTEGER NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uptime_samples_service_time ON uptime_samples(service,sampled_at)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS timeline_activities(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_date TEXT NOT NULL,
            event_at TEXT NOT NULL DEFAULT '',
            stream TEXT NOT NULL,
            title TEXT NOT NULL,
            detail TEXT NOT NULL,
            status TEXT NOT NULL,
            source_ref TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL DEFAULT '',
            source_record_id TEXT NOT NULL DEFAULT '',
            open_target TEXT NOT NULL DEFAULT '',
            external_url TEXT NOT NULL DEFAULT '',
            collected_at TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            token_count INTEGER NOT NULL DEFAULT 0,
            input_token_count INTEGER NOT NULL DEFAULT 0,
            output_token_count INTEGER NOT NULL DEFAULT 0,
            tool_token_count INTEGER NOT NULL DEFAULT 0,
            thinking_token_count INTEGER NOT NULL DEFAULT 0,
            other_token_count INTEGER NOT NULL DEFAULT 0,
            word_count INTEGER NOT NULL DEFAULT 0,
            model TEXT NOT NULL DEFAULT '',
            message_count INTEGER NOT NULL DEFAULT 0,
            is_archived INTEGER NOT NULL DEFAULT 0,
            token_source TEXT NOT NULL DEFAULT '',
            source_type TEXT NOT NULL DEFAULT '',
            record_kind TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            model_source TEXT NOT NULL DEFAULT '',
            thread_key TEXT NOT NULL DEFAULT '',
            agent_kind TEXT NOT NULL DEFAULT 'main',
            agent_nickname TEXT NOT NULL DEFAULT '',
            parent_thread_id TEXT NOT NULL DEFAULT '',
            input_messages INTEGER NOT NULL DEFAULT 0,
            output_messages INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    _ensure_columns(
        conn,
        "timeline_activities",
        {
            "event_at": "TEXT NOT NULL DEFAULT ''",
            "source_path": "TEXT NOT NULL DEFAULT ''",
            "source_record_id": "TEXT NOT NULL DEFAULT ''",
            "open_target": "TEXT NOT NULL DEFAULT ''",
            "external_url": "TEXT NOT NULL DEFAULT ''",
            "collected_at": "TEXT NOT NULL DEFAULT ''",
            "tags_json": "TEXT NOT NULL DEFAULT '[]'",
            "token_count": "INTEGER NOT NULL DEFAULT 0",
            "input_token_count": "INTEGER NOT NULL DEFAULT 0",
            "output_token_count": "INTEGER NOT NULL DEFAULT 0",
            "tool_token_count": "INTEGER NOT NULL DEFAULT 0",
            "thinking_token_count": "INTEGER NOT NULL DEFAULT 0",
            "other_token_count": "INTEGER NOT NULL DEFAULT 0",
            "word_count": "INTEGER NOT NULL DEFAULT 0",
            "model": "TEXT NOT NULL DEFAULT ''",
            "message_count": "INTEGER NOT NULL DEFAULT 0",
            "is_archived": "INTEGER NOT NULL DEFAULT 0",
            "token_source": "TEXT NOT NULL DEFAULT ''",
            "source_type": "TEXT NOT NULL DEFAULT ''",
            "record_kind": "TEXT NOT NULL DEFAULT ''",
            "role": "TEXT NOT NULL DEFAULT ''",
            "model_source": "TEXT NOT NULL DEFAULT ''",
            "thread_key": "TEXT NOT NULL DEFAULT ''",
            "agent_kind": "TEXT NOT NULL DEFAULT 'main'",
            "agent_nickname": "TEXT NOT NULL DEFAULT ''",
            "parent_thread_id": "TEXT NOT NULL DEFAULT ''",
            "input_messages": "INTEGER NOT NULL DEFAULT 0",
            "output_messages": "INTEGER NOT NULL DEFAULT 0",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_activities_date ON timeline_activities(event_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_activities_stream_date ON timeline_activities(stream,event_date)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS search_documents(
            doc_id TEXT PRIMARY KEY,
            root_key TEXT NOT NULL,
            lane_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            stream TEXT NOT NULL DEFAULT '',
            event_date TEXT NOT NULL DEFAULT '',
            event_at TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT '',
            source_ref TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL DEFAULT '',
            source_record_id TEXT NOT NULL DEFAULT '',
            open_target TEXT NOT NULL DEFAULT '',
            external_url TEXT NOT NULL DEFAULT '',
            media_refs_json TEXT NOT NULL DEFAULT '[]',
            searchable_fields_json TEXT NOT NULL DEFAULT '[]',
            held_fields_json TEXT NOT NULL DEFAULT '[]',
            tags_json TEXT NOT NULL DEFAULT '[]',
            metadata_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    _ensure_columns(
        conn,
        "search_documents",
        {
            "stream": "TEXT NOT NULL DEFAULT ''",
            "event_date": "TEXT NOT NULL DEFAULT ''",
            "event_at": "TEXT NOT NULL DEFAULT ''",
            "summary": "TEXT NOT NULL DEFAULT ''",
            "status": "TEXT NOT NULL DEFAULT ''",
            "source_ref": "TEXT NOT NULL DEFAULT ''",
            "source_path": "TEXT NOT NULL DEFAULT ''",
            "source_record_id": "TEXT NOT NULL DEFAULT ''",
            "open_target": "TEXT NOT NULL DEFAULT ''",
            "external_url": "TEXT NOT NULL DEFAULT ''",
            "media_refs_json": "TEXT NOT NULL DEFAULT '[]'",
            "searchable_fields_json": "TEXT NOT NULL DEFAULT '[]'",
            "held_fields_json": "TEXT NOT NULL DEFAULT '[]'",
            "tags_json": "TEXT NOT NULL DEFAULT '[]'",
            "metadata_json": "TEXT NOT NULL DEFAULT '{}'",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_search_documents_lane ON search_documents(root_key,lane_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_search_documents_stream_date ON search_documents(stream,event_date)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS switchboard_task_ledger(
            task_row_id TEXT PRIMARY KEY,
            legacy_task_id TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL,
            source_index INTEGER NOT NULL,
            service_id TEXT NOT NULL DEFAULT '',
            project_root TEXT NOT NULL DEFAULT '',
            timestamp TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '',
            agent TEXT NOT NULL DEFAULT '',
            tool TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            changed_paths_json TEXT NOT NULL DEFAULT '[]',
            notes_json TEXT NOT NULL DEFAULT '[]',
            runtime_services_json TEXT NOT NULL DEFAULT '[]',
            dependencies_json TEXT NOT NULL DEFAULT '[]',
            cross_dependencies_json TEXT NOT NULL DEFAULT '[]',
            duplicate_key TEXT NOT NULL DEFAULT ''
        )
        """
    )
    _ensure_columns(
        conn,
        "switchboard_task_ledger",
        {
            "legacy_task_id": "TEXT NOT NULL DEFAULT ''",
            "runtime_services_json": "TEXT NOT NULL DEFAULT '[]'",
            "dependencies_json": "TEXT NOT NULL DEFAULT '[]'",
            "cross_dependencies_json": "TEXT NOT NULL DEFAULT '[]'",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_switchboard_task_ledger_time ON switchboard_task_ledger(timestamp)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_switchboard_task_ledger_source ON switchboard_task_ledger(source_path)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS searchability_audit(
            root_key TEXT NOT NULL,
            lane_key TEXT NOT NULL,
            label TEXT NOT NULL,
            state TEXT NOT NULL,
            exposure_state TEXT NOT NULL,
            indexed_records INTEGER NOT NULL,
            searchable_fields_json TEXT NOT NULL,
            held_fields_json TEXT NOT NULL,
            media_refs INTEGER NOT NULL,
            calendar_fit TEXT NOT NULL,
            newspaper_fit TEXT NOT NULL,
            rag_fit TEXT NOT NULL,
            freshness_json TEXT NOT NULL,
            tests_status TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(root_key,lane_key)
        )
        """
    )


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, declaration in columns.items():
        if name not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def _clear_rows(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM meta")
    conn.execute("DELETE FROM lanes")
    conn.execute("DELETE FROM payloads")
    conn.execute("DELETE FROM code_metrics")
    conn.execute("DELETE FROM switchboard_task_ledger")
    conn.execute("DELETE FROM timeline_activities")
    conn.execute("DELETE FROM search_documents")
    conn.execute("DELETE FROM searchability_audit")
    conn.execute("DELETE FROM item_checks")
    conn.execute("DELETE FROM item_exports")
    conn.execute("DELETE FROM item_events")
    conn.execute("DELETE FROM item_relations")
    conn.execute("DELETE FROM item_tags")
    conn.execute("DELETE FROM item_links")
    conn.execute("DELETE FROM item_text")
    conn.execute("DELETE FROM items")


def _drop_legacy_projection_tables(conn: sqlite3.Connection) -> None:
    for name in (
        "timeline_activities",
        "search_documents",
        "search_documents_fts",
        "searchability_audit",
        "switchboard_task_ledger",
    ):
        conn.execute(f"DROP TABLE IF EXISTS {_quote_identifier(name)}")
    for suffix in ("config", "content", "data", "docsize", "idx"):
        conn.execute(f"DROP TABLE IF EXISTS {_quote_identifier(f'search_documents_fts_{suffix}')}")


def _insert_meta(conn: sqlite3.Connection, cfg: dict[str, Any]) -> None:
    values = {
        "schema_version": SCHEMA_VERSION,
        "lane_schema_version": LANE_SCHEMA_VERSION,
        "node_type": str(cfg.get("node_type") or NODE_TYPE),
        "node_id": str(cfg.get("node_id") or NODE_ID),
        "privacy_default": str(cfg.get("privacy_default") or PRIVACY_DEFAULT),
        "ports_json": json.dumps(cfg.get("ports", {}), sort_keys=True),
        "enabled_surfaces_json": json.dumps(cfg.get("enabled_suite_items", []), sort_keys=True),
        "root_item_order_json": json.dumps(cfg.get("root_item_order", []), sort_keys=True),
        "root_labels_json": json.dumps(_root_labels(cfg), sort_keys=True),
        "storage_json": json.dumps(storage_info(cfg), sort_keys=True),
        "generated_at": str(cfg.get("generated_at") or ""),
        "imported_at": datetime.now(UTC).isoformat(),
    }
    conn.executemany("INSERT INTO meta(key,value) VALUES(?,?)", values.items())


def _insert_lanes(conn: sqlite3.Connection, cfg: dict[str, Any]) -> None:
    root_items = cfg.get("root_items", {}) or {}
    for root_key in cfg.get("root_item_order", list(root_items.keys())):
        root = root_items.get(root_key, {}) or {}
        for lane_key, lane in (root.get("lanes", {}) or {}).items():
            state = str(lane.get("state") or lane.get("gate") or "hold")
            actions = _normalized_actions(lane.get("actions", []), state)
            row = {
                "root_key": root_key,
                "lane_key": lane_key,
                "label": str(lane.get("label") or lane_key),
                "original_row": str(lane.get("original_row") or lane.get("label") or lane_key),
                "state": state,
                "running": 1 if state == "live" else 0,
                "exposure_state": str(lane.get("exposure_state") or root.get("exposure_state") or PRIVACY_DEFAULT),
                "ui_visible": 1 if lane.get("ui_visible", True) else 0,
                "api_path": f"/api/lanes/{root_key}/{lane_key}",
                "blocker": str(lane.get("blocker") or ""),
                "make_running_action": str(lane.get("make_running_action") or ""),
                "materialized_files_json": json.dumps(lane.get("materialized_files", []) or [], sort_keys=True),
                "actions_json": json.dumps(actions, sort_keys=True),
                "freshness_json": json.dumps(_lane_freshness(lane), sort_keys=True),
            }
            conn.execute(
                """
                INSERT INTO lanes(
                    root_key,lane_key,label,original_row,state,running,exposure_state,ui_visible,
                    api_path,blocker,make_running_action,materialized_files_json,actions_json,freshness_json
                )
                VALUES(
                    :root_key,:lane_key,:label,:original_row,:state,:running,:exposure_state,:ui_visible,
                    :api_path,:blocker,:make_running_action,:materialized_files_json,:actions_json,:freshness_json
                )
                """,
                row,
            )


def _insert_payloads(conn: sqlite3.Connection, cfg: dict[str, Any]) -> None:
    for name, path in PAYLOAD_SOURCES.items():
        default = {} if name != "meetings" else {"records": []}
        payload = load_json(path, default)
        row = {
            "name": name,
            "source_path": _relative(path),
            "generated_at": _payload_generated_at_from_data(payload) or str(cfg.get("generated_at") or ""),
            "payload_json": json.dumps(payload, sort_keys=True),
            "freshness_json": json.dumps(freshness_for_path(path, cfg), sort_keys=True),
        }
        conn.execute(
            """
            INSERT INTO payloads(name,source_path,generated_at,payload_json,freshness_json)
            VALUES(:name,:source_path,:generated_at,:payload_json,:freshness_json)
            """,
            row,
        )


def _insert_code_metrics(conn: sqlite3.Connection) -> None:
    for row in iter_code_metric_rows():
        conn.execute(
            """
            INSERT INTO code_metrics(path,product,lane_key,layer,file_type,total_lines,code_lines)
            VALUES(:path,:product,:lane_key,:layer,:file_type,:total_lines,:code_lines)
            """,
            row,
        )


def _insert_switchboard_task_ledger(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO switchboard_task_ledger(
            task_row_id,legacy_task_id,source_path,source_index,service_id,project_root,timestamp,title,summary,
            version,agent,tool,tags_json,changed_paths_json,notes_json,runtime_services_json,
            dependencies_json,cross_dependencies_json,duplicate_key
        )
        VALUES(
            :task_row_id,:legacy_task_id,:source_path,:source_index,:service_id,:project_root,:timestamp,:title,:summary,
            :version,:agent,:tool,:tags_json,:changed_paths_json,:notes_json,:runtime_services_json,
            :dependencies_json,:cross_dependencies_json,:duplicate_key
        )
        """,
        _switchboard_task_ledger_rows(),
    )


def _insert_timeline_activities(conn: sqlite3.Connection) -> None:
    rows = _activity_rows_from_sources(conn)
    conn.executemany(
        """
        INSERT INTO timeline_activities(
            event_date,event_at,stream,title,detail,status,source_ref,source_path,
            source_record_id,open_target,external_url,collected_at,tags_json,token_count,
            input_token_count,output_token_count,tool_token_count,thinking_token_count,other_token_count,word_count,
            model,message_count,is_archived,token_source,source_type
            ,record_kind,role,model_source,thread_key,agent_kind,agent_nickname,parent_thread_id,input_messages,output_messages
        )
        VALUES(
            :date,:event_at,:stream,:title,:detail,:status,:source_ref,:source_path,
            :source_record_id,:open_target,:external_url,:collected_at,:tags_json,:token_count,
            :input_token_count,:output_token_count,:tool_token_count,:thinking_token_count,:other_token_count,:word_count,
            :model,:message_count,:is_archived,:token_source,:source_type
            ,:record_kind,:role,:model_source,:thread_key,:agent_kind,:agent_nickname,:parent_thread_id,:input_messages,:output_messages
        )
        """,
        rows,
    )


def _insert_search_documents(conn: sqlite3.Connection) -> None:
    docs = [_normalize_search_document(doc) for doc in search_documents_from_sources(conn)]
    conn.executemany(
        """
        INSERT INTO search_documents(
            doc_id,root_key,lane_key,kind,stream,event_date,event_at,title,summary,status,
            source_ref,source_path,source_record_id,open_target,external_url,media_refs_json,
            searchable_fields_json,held_fields_json,tags_json,metadata_json
        )
        VALUES(
            :doc_id,:root_key,:lane_key,:kind,:stream,:event_date,:event_at,:title,:summary,:status,
            :source_ref,:source_path,:source_record_id,:open_target,:external_url,:media_refs_json,
            :searchable_fields_json,:held_fields_json,:tags_json,:metadata_json
        )
        """,
        docs,
    )


def _insert_searchability_audit(conn: sqlite3.Connection) -> None:
    for item in lanes(conn):
        root_key = item["root_key"]
        lane_key = item["lane_key"]
        if root_key not in SEARCH_ROOTS:
            continue
        docs = [
            dict(row)
            for row in conn.execute(
                "SELECT searchable_fields_json, held_fields_json, media_refs_json FROM search_documents WHERE root_key = ? AND lane_key = ?",
                (root_key, lane_key),
            )
        ]
        searchable_fields: set[str] = set()
        held_fields: set[str] = set(_default_held_fields(root_key, lane_key))
        media_refs = 0
        for doc in docs:
            searchable_fields.update(_json_list(doc.get("searchable_fields_json")))
            held_fields.update(_json_list(doc.get("held_fields_json")))
            media_refs += len(_json_payload(doc.get("media_refs_json"), []))
        fits = _lane_fit(root_key, lane_key)
        conn.execute(
            """
            INSERT INTO searchability_audit(
                root_key,lane_key,label,state,exposure_state,indexed_records,searchable_fields_json,
                held_fields_json,media_refs,calendar_fit,newspaper_fit,rag_fit,freshness_json,tests_status,notes
            )
            VALUES(
                :root_key,:lane_key,:label,:state,:exposure_state,:indexed_records,:searchable_fields_json,
                :held_fields_json,:media_refs,:calendar_fit,:newspaper_fit,:rag_fit,:freshness_json,:tests_status,:notes
            )
            """,
            {
                "root_key": root_key,
                "lane_key": lane_key,
                "label": item["label"],
                "state": item["state"],
                "exposure_state": item["exposure_state"],
                "indexed_records": len(docs),
                "searchable_fields_json": json.dumps(sorted(searchable_fields), sort_keys=True),
                "held_fields_json": json.dumps(sorted(held_fields), sort_keys=True),
                "media_refs": media_refs,
                "calendar_fit": fits["calendar_fit"],
                "newspaper_fit": fits["newspaper_fit"],
                "rag_fit": fits["rag_fit"],
                "freshness_json": json.dumps(item["freshness"], sort_keys=True),
                "tests_status": "unit_covered",
                "notes": fits["notes"],
            },
        )


def _insert_canonical_items(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM search_documents ORDER BY root_key,lane_key,event_date,event_at,doc_id"):
        _insert_canonical_from_search_document(conn, dict(row))
    for row in conn.execute("SELECT * FROM switchboard_task_ledger ORDER BY timestamp,task_row_id"):
        _insert_canonical_from_task_ledger(conn, dict(row))
    for row in conn.execute("SELECT * FROM searchability_audit ORDER BY root_key,lane_key"):
        _insert_canonical_checks_from_audit(conn, dict(row))


def _insert_canonical_from_search_document(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    item_id = _canonical_item_id_from_search_doc(row)
    item_type = _canonical_item_type_from_search_doc(row)
    article_text = _newspaper_article_text(row)
    body_text = article_text or str(row.get("summary") or "")
    summary = str(row.get("summary") or "") or _plain_snippet(body_text, "", 240)
    tags = _json_payload(row.get("tags_json"), [])
    metadata = _json_payload(row.get("metadata_json"), {})
    privacy_level = "internal" if row.get("root_key") == "agent_ops" else "private"
    source_id = str(row.get("source_record_id") or row.get("doc_id") or item_id)
    happened_at = str(row.get("event_at") or row.get("event_date") or "")
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": item_type,
            "item_title": str(row.get("title") or "Untitled item")[:240],
            "item_summary": summary[:1000],
            "item_status": "active",
            "source_name": str(row.get("source_ref") or row.get("root_key") or "suite"),
            "source_table": "search_documents",
            "source_id": source_id,
            "source_path": str(row.get("source_path") or ""),
            "happened_at": happened_at,
            "captured_at": str(metadata.get("collected_at") or row.get("event_at") or row.get("event_date") or ""),
            "privacy_level": privacy_level,
            "node_id": NODE_ID,
            "content_hash": _content_hash(row),
        },
    )
    _insert_item_text(conn, item_id, row["title"], summary, body_text, _text_policy_for_row(row, body_text), tags)
    _insert_item_links(
        conn,
        item_id,
        [
            ("source", "Source", str(row.get("source_path") or ""), 0, 1),
            ("open_target", "Open", str(row.get("open_target") or ""), 1, 1),
            ("external_url", "External URL", str(row.get("external_url") or ""), 1, 0),
        ],
    )
    _insert_item_tags(conn, item_id, tags, source_name=str(row.get("source_ref") or "search_documents"))
    for key, value in metadata.items():
        if isinstance(value, (str, int, float, bool)) and str(value):
            _insert_item_tag(conn, item_id, str(key), str(value), "search_documents")
    _insert_item_event(conn, item_id, "captured", happened_at or datetime.now(UTC).isoformat(), "Materialized from Suite search projection")
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private Suite search item")
    _insert_item_export(conn, item_id, "pratikr", "blocked", "Not curated for public website receiver")
    _insert_item_check(
        conn,
        item_id,
        "export_safety",
        "fail" if privacy_level == "private" else "warn",
        "Default block until a human-readable public-safe export is approved",
    )
    _insert_item_check(
        conn,
        item_id,
        "newspaper_quality",
        "pass" if len(body_text.split()) >= 12 else "warn",
        "Readable private text exists" if body_text else "No readable text yet",
    )


def _insert_canonical_from_task_ledger(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    source_id = str(row.get("duplicate_key") or row.get("task_row_id") or row.get("legacy_task_id") or "")
    item_id = _stable_item_id("task", source_id)
    title = str(row.get("title") or "Untitled task")[:240]
    summary = str(row.get("summary") or "")
    body = "\n".join(part for part in (title, summary) if part)
    timestamp = str(row.get("timestamp") or "")
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": "task",
            "item_title": title,
            "item_summary": summary[:1000],
            "item_status": "active",
            "source_name": "switchboard_task_ledger",
            "source_table": "switchboard_task_ledger",
            "source_id": source_id or item_id,
            "source_path": str(row.get("source_path") or ""),
            "happened_at": timestamp,
            "captured_at": timestamp,
            "privacy_level": "internal",
            "node_id": NODE_ID,
            "content_hash": _content_hash(row),
        },
    )
    tags = _json_payload(row.get("tags_json"), [])
    safe_facts = [
        str(row.get("service_id") or ""),
        str(row.get("project_root") or ""),
        str(row.get("agent") or ""),
        str(row.get("tool") or ""),
    ]
    _insert_item_text(conn, item_id, title, summary, body, "private_summary", [*tags, *(item for item in safe_facts if item)])
    _insert_item_links(conn, item_id, [("source", "Source", str(row.get("source_path") or ""), 1, 1)])
    _insert_item_tags(conn, item_id, tags, source_name="switchboard_task_ledger")
    for key in ("service_id", "project_root", "agent", "tool", "version"):
        value = str(row.get(key) or "")
        if value:
            _insert_item_tag(conn, item_id, key, value, "switchboard_task_ledger")
    _insert_item_event(conn, item_id, "captured", timestamp or datetime.now(UTC).isoformat(), "Materialized from Switchboard task ledger")
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private Switchboard task item")
    _insert_item_export(conn, item_id, "pratikr", "blocked", "Switchboard tasks are not curated website exports by default")
    _insert_item_check(conn, item_id, "searchability", "pass" if body else "warn", "Task has readable title/summary" if body else "Task text missing")


def _insert_canonical_checks_from_audit(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    item_id = _stable_item_id("readiness_note", row["root_key"], row["lane_key"])
    title = f"{row['label']} readiness"
    summary = str(row.get("notes") or "")
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": "readiness_note",
            "item_title": title[:240],
            "item_summary": summary[:1000],
            "item_status": "active",
            "source_name": "searchability_audit",
            "source_table": "searchability_audit",
            "source_id": f"{row['root_key']}:{row['lane_key']}",
            "source_path": "runtime/suite-v1.sqlite3",
            "happened_at": "",
            "captured_at": "",
            "privacy_level": "internal",
            "node_id": NODE_ID,
            "content_hash": _content_hash(row),
        },
    )
    body = " · ".join(
        part
        for part in (
            f"State: {row.get('state')}",
            f"Exposure: {row.get('exposure_state')}",
            f"Indexed records: {row.get('indexed_records')}",
            summary,
        )
        if part
    )
    _insert_item_text(conn, item_id, title, summary, body, "private_summary", [row["root_key"], row["lane_key"]])
    for name, state in (
        ("calendar_fit", row.get("calendar_fit")),
        ("newspaper_fit", row.get("newspaper_fit")),
        ("rag_fit", row.get("rag_fit")),
        ("tests_status", row.get("tests_status")),
    ):
        check_state = "pass" if state in {"ready", "unit_covered", "curated_view", "status_section"} else "warn"
        _insert_item_check(conn, item_id, name, check_state, str(state or "unknown"))
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private readiness note")
    _insert_item_export(conn, item_id, "pratikr", "blocked", "Readiness notes are not website exports by default")


def _insert_item_core(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO items(
            item_id,item_type,item_title,item_summary,item_status,source_name,source_table,source_id,
            source_path,happened_at,captured_at,privacy_level,node_id,content_hash
        )
        VALUES(
            :item_id,:item_type,:item_title,:item_summary,:item_status,:source_name,:source_table,:source_id,
            :source_path,:happened_at,:captured_at,:privacy_level,:node_id,:content_hash
        )
        ON CONFLICT(item_id) DO UPDATE SET
            item_type=excluded.item_type,
            item_title=excluded.item_title,
            item_summary=excluded.item_summary,
            item_status=excluded.item_status,
            source_name=excluded.source_name,
            source_table=excluded.source_table,
            source_id=excluded.source_id,
            source_path=excluded.source_path,
            happened_at=excluded.happened_at,
            captured_at=excluded.captured_at,
            privacy_level=excluded.privacy_level,
            node_id=excluded.node_id,
            content_hash=excluded.content_hash,
            updated_at=CURRENT_TIMESTAMP
        """,
        row,
    )


def _insert_item_text(
    conn: sqlite3.Connection,
    item_id: str,
    title: str,
    summary: str,
    body_text: str,
    text_policy: str,
    tags: list[Any],
) -> None:
    clean_body = " ".join(str(body_text or "").split())[:8000]
    body_preview = _plain_snippet(clean_body or summary, "", 320)
    search_text = " ".join(part for part in (title, summary, clean_body) if part)[:12000]
    word_count = len(clean_body.split())
    conn.execute(
        """
        INSERT INTO item_text(item_id,body_text,body_preview,search_text,text_policy,language,word_count)
        VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(item_id) DO UPDATE SET
            body_text=excluded.body_text,
            body_preview=excluded.body_preview,
            search_text=excluded.search_text,
            text_policy=excluded.text_policy,
            language=excluded.language,
            word_count=excluded.word_count,
            updated_at=CURRENT_TIMESTAMP
        """,
        (item_id, clean_body, body_preview, search_text, text_policy, "en", word_count),
    )


def _insert_item_links(conn: sqlite3.Connection, item_id: str, links: list[tuple[str, str, str, int, int]]) -> None:
    for link_kind, label, target, is_openable, is_private in links:
        target = str(target or "").strip()
        if not target:
            continue
        conn.execute(
            """
            INSERT OR IGNORE INTO item_links(link_id,item_id,link_kind,label,target,is_openable,is_private)
            VALUES(?,?,?,?,?,?,?)
            """,
            (_stable_item_id("link", item_id, link_kind, target), item_id, link_kind, label, target, is_openable, is_private),
        )


def _insert_item_tags(conn: sqlite3.Connection, item_id: str, tags: Any, *, source_name: str) -> None:
    tag_values = tags if isinstance(tags, list) else []
    for tag in tag_values:
        value = str(tag).strip()
        if value:
            _insert_item_tag(conn, item_id, "tag", value, source_name)


def _insert_item_tag(conn: sqlite3.Connection, item_id: str, tag_key: str, tag_value: str, source_name: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO item_tags(item_id,tag_key,tag_value,source_name)
        VALUES(?,?,?,?)
        """,
        (item_id, tag_key[:80], tag_value[:240], source_name[:120]),
    )


def _insert_item_event(conn: sqlite3.Connection, item_id: str, event_type: str, event_at: str, event_note: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO item_events(event_id,item_id,event_type,event_at,event_note,actor,node_id)
        VALUES(?,?,?,?,?,?,?)
        """,
        (_stable_item_id("event", item_id, event_type, event_at), item_id, event_type, event_at, event_note, "system", NODE_ID),
    )


def _insert_item_export(conn: sqlite3.Connection, item_id: str, target_name: str, export_state: str, export_reason: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO item_exports(export_id,item_id,target_name,export_state,export_reason,exported_payload_json)
        VALUES(?,?,?,?,?,?)
        """,
        (_stable_item_id("export", item_id, target_name), item_id, target_name, export_state, export_reason, "{}"),
    )


def _insert_item_check(conn: sqlite3.Connection, item_id: str, check_name: str, check_state: str, check_note: str) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO item_checks(item_id,check_name,check_state,check_note)
        VALUES(?,?,?,?)
        """,
        (item_id, check_name, check_state, check_note),
    )


def _stable_item_id(*parts: object) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"item:{uuid.uuid5(uuid.NAMESPACE_URL, raw).hex}"


def _content_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]


def _canonical_item_id_from_search_doc(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    source_record_id = str(row.get("source_record_id") or "")
    doc_id = str(row.get("doc_id") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper" and source_record_id:
        return _stable_item_id("tweet", source_record_id)
    if root_key == "palimpsest" and lane_key == "meeting_transcriber" and source_record_id:
        return _stable_item_id("meeting", source_record_id)
    if root_key == "palimpsest" and lane_key == "ai_chat_ingest":
        metadata = _json_payload(row.get("metadata_json"), {})
        thread_key = str(metadata.get("thread_key") or source_record_id or doc_id)
        return _stable_item_id("agent_session", thread_key)
    if root_key == "agent_ops":
        return _stable_item_id("agentops_note", row.get("source_path") or "", source_record_id or doc_id)
    return _stable_item_id(root_key, lane_key, row.get("kind") or "", source_record_id or doc_id)


def _canonical_item_type_from_search_doc(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    kind = str(row.get("kind") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper":
        return "tweet"
    if root_key == "palimpsest" and lane_key == "meeting_transcriber":
        return "meeting"
    if root_key == "palimpsest" and lane_key == "ai_chat_ingest":
        return "agent_session"
    if root_key == "palimpsest" and kind == "calendar_day":
        return "timeline_day"
    if root_key == "agent_ops":
        return "agentops_note"
    if kind == "lane_metadata":
        return "readiness_note"
    return kind.replace("_activity", "") or "item"


def _text_policy_for_row(row: dict[str, Any], body_text: str) -> str:
    if not body_text:
        return "blocked"
    if row.get("root_key") == "palimpsest" and row.get("lane_key") in {"x_scraper", "meeting_transcriber"}:
        return "private_full_text"
    return "private_summary"


def search_documents_from_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    lane_rows = [item for item in lanes(conn) if item["root_key"] in SEARCH_ROOTS]
    docs.extend(_lane_search_documents(lane_rows))
    docs.extend(_palimpsest_activity_search_documents(conn))
    docs.extend(_palimpsest_calendar_search_documents(conn))
    docs.extend(_agent_ops_manager_search_documents())
    docs.extend(_agent_ops_canonical_search_documents())
    docs.extend(_agent_ops_proof_search_documents())
    docs.extend(_agent_ops_timestamp_search_documents())
    return docs


def _lane_search_documents(lane_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs = []
    for item in lane_rows:
        root_key = item["root_key"]
        lane_key = item["lane_key"]
        materialized = item.get("materialized_files", [])
        summary = " · ".join(
            part
            for part in (
                f"state {item['state']}",
                f"exposure {item['exposure_state']}",
                item.get("blocker") or item.get("make_running_action") or "",
                "sources " + ", ".join(Path(path).name for path in materialized) if materialized else "",
            )
            if part
        )
        docs.append(
            _search_doc(
                root_key=root_key,
                lane_key=lane_key,
                kind="lane_metadata",
                title=item["label"],
                summary=summary,
                status=item["state"],
                source_ref="suite-data-gate",
                source_path="suite-data-gate.json",
                source_record_id=f"{root_key}:{lane_key}",
                open_target=item.get("api_path", ""),
                searchable_fields=["label", "state", "exposure_state", "blocker", "make_running_action", "materialized_files", "freshness"],
                held_fields=_default_held_fields(root_key, lane_key),
                metadata={
                    "running": bool(item.get("running")),
                    "freshness": item.get("freshness", {}),
                    "actions": item.get("actions", []),
                    "materialized_files": materialized,
                },
            )
        )
    return docs


def _palimpsest_activity_search_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    docs = []
    allowed_media_root = (MEETING_EXTRACTOR_ROOT / "library").resolve()
    for row in _timeline_projection_activities(conn):
        stream = str(row.get("stream") or "")
        lane_key = PALIMPSEST_STREAM_LANES.get(stream)
        if not lane_key:
            continue
        media_refs = []
        if stream == "meeting":
            target = str(row.get("open_target") or "")
            if target:
                try:
                    target_path = Path(target).expanduser().resolve()
                    target_path.relative_to(allowed_media_root)
                    media_refs.append(
                        {
                            "kind": _media_content_type(target_path).split("/", 1)[0],
                            "path": str(target_path),
                            "exists": target_path.exists(),
                        }
                    )
                except (OSError, ValueError):
                    pass
        metadata = {
            "token_count": int(row.get("token_count") or 0),
            "message_count": int(row.get("message_count") or 0),
            "model": row.get("model", ""),
            "source_type": row.get("source_type", ""),
            "record_kind": row.get("record_kind", ""),
            "collected_at": row.get("collected_at", ""),
            "thread_key": row.get("thread_key", ""),
            "agent_kind": row.get("agent_kind", ""),
            "agent_nickname": row.get("agent_nickname", ""),
            "parent_thread_id": row.get("parent_thread_id", ""),
        }
        docs.append(
            _search_doc(
                root_key="palimpsest",
                lane_key=lane_key,
                kind=f"{stream}_activity",
                stream=stream,
                event_date=str(row.get("date") or ""),
                event_at=str(row.get("event_at") or ""),
                title=str(row.get("title") or "Palimpsest activity"),
                summary=str(row.get("detail") or ""),
                status=str(row.get("status") or ""),
                source_ref=str(row.get("source_ref") or stream),
                source_path=str(row.get("source_path") or ""),
                source_record_id=str(row.get("source_record_id") or ""),
                open_target=str(row.get("open_target") or ""),
                external_url=str(row.get("external_url") or ""),
                media_refs=media_refs,
                searchable_fields=[
                    "title",
                    "detail",
                    "status",
                    "source_ref",
                    "source_path",
                    "source_record_id",
                    "event_date",
                    "event_at",
                    "external_url",
                    "open_target",
                    "tags",
                    "model",
                    "source_type",
                    "record_kind",
                    "collected_at",
                ],
                held_fields=_default_held_fields("palimpsest", lane_key),
                tags=row.get("tags", []),
                metadata=metadata,
            )
        )
    return docs


def _palimpsest_calendar_search_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    by_date: dict[str, Counter[str]] = {}
    for row in _timeline_projection_activities(conn):
        event_date = str(row.get("date") or "")
        stream = str(row.get("stream") or "")
        if event_date and stream:
            by_date.setdefault(event_date, Counter())[stream] += 1
    docs = []
    for event_date, counts in sorted(by_date.items()):
        total = sum(counts.values())
        summary = " · ".join(f"{stream} {count}" for stream, count in sorted(counts.items()))
        docs.append(
            _search_doc(
                root_key="palimpsest",
                lane_key="dated_timeline",
                kind="calendar_day",
                stream="timeline",
                event_date=event_date,
                event_at=event_date,
                title=f"Palimpsest activity on {event_date}",
                summary=f"{total} indexed activities · {summary}",
                status="calendar-ready metadata",
                source_ref="timeline_activities",
                source_path="runtime/suite-v1.sqlite3",
                source_record_id=f"calendar:{event_date}",
                searchable_fields=["event_date", "stream_counts", "title", "summary", "status"],
                held_fields=_default_held_fields("palimpsest", "dated_timeline"),
                metadata={"stream_counts": dict(counts), "total": total},
            )
        )
    return docs


def _timeline_projection_activities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = list(
        conn.execute(
            """
            SELECT event_date AS date, stream, title, detail, status, source_ref
                 , event_at, source_path, source_record_id, open_target, external_url, collected_at, tags_json, token_count
                 , input_token_count, output_token_count, tool_token_count, thinking_token_count, other_token_count, word_count
                 , model, message_count, is_archived, token_source, source_type, record_kind, role, model_source
                 , thread_key, agent_kind, agent_nickname, parent_thread_id, input_messages, output_messages
            FROM timeline_activities
            ORDER BY event_date
            """
        )
    )
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["tags"] = json.loads(item.pop("tags_json") or "[]")
        except json.JSONDecodeError:
            item["tags"] = []
        item["is_archived"] = bool(item.get("is_archived"))
        item.update(token_sanity_fields(item))
        out.append(item)
    return out


def _agent_ops_manager_search_documents() -> list[dict[str, Any]]:
    payload = load_json(AGENT_OPS_MANAGER_IMPORT_PATH, {})
    docs = []
    features = payload.get("features", []) if isinstance(payload, dict) else []
    for feature in features:
        lane_key = AGENT_OPS_FEATURE_LANES.get(str(feature.get("feature_id") or ""))
        if not lane_key:
            continue
        source_meta = feature.get("source_metadata", {}) or {}
        counts = feature.get("counts", {}) or {}
        summary = " · ".join(
            part
            for part in (
                str(feature.get("import_status") or ""),
                str(feature.get("truth_gate") or ""),
                str(feature.get("hold_gate") or ""),
                f"lines {source_meta.get('line_count')}" if source_meta.get("line_count") is not None else "",
                _compact_counts(counts),
            )
            if part
        )
        docs.append(
            _search_doc(
                root_key="agent_ops",
                lane_key=lane_key,
                kind="agent_ops_file_metadata",
                title=f"Agent Ops {feature.get('feature_name') or lane_key}",
                summary=summary,
                status=str(feature.get("import_status") or ""),
                source_ref=str(feature.get("source_ref") or ""),
                source_path=str(feature.get("source_ref") or ""),
                source_record_id=str(feature.get("feature_id") or lane_key),
                open_target=str(feature.get("source_ref") or ""),
                searchable_fields=["feature_name", "import_status", "truth_gate", "hold_gate", "counts", "source_metadata"],
                held_fields=_default_held_fields("agent_ops", lane_key),
                metadata={"counts": counts, "source_metadata": source_meta},
            )
        )
    return docs


def _agent_ops_canonical_search_documents() -> list[dict[str, Any]]:
    path = ROOT / "agent-ops" / "canonical-edits" / "suite-edit-log.jsonl"
    docs = []
    for index, row in enumerate(_iter_jsonl(path)):
        record_id = str(row.get("id") or "")
        if not record_id:
            continue
        approval = row.get("approval", {}) if isinstance(row.get("approval"), dict) else {}
        metadata = {
            "kind": row.get("kind", ""),
            "owner": row.get("owner", ""),
            "targets": row.get("targets", []),
            "approval_status": approval.get("status", ""),
            "approval_agent": approval.get("agent", ""),
            "approval_ref": approval.get("ref", ""),
            "timestamp": row.get("timestamp", ""),
        }
        summary = " · ".join(
            str(row.get(key) or "")
            for key in ("summary", "next_action", "blocker")
            if str(row.get(key) or "")
        )
        docs.append(
            _search_doc(
                root_key="agent_ops",
                lane_key="canonical_editor",
                kind="canonical_log",
                event_date=_date_from_iso(str(row.get("timestamp") or "")),
                event_at=str(row.get("timestamp") or ""),
                title=record_id,
                summary=summary,
                status=str(row.get("status") or ""),
                source_ref="agent-ops/canonical-edits/suite-edit-log.jsonl",
                source_path="agent-ops/canonical-edits/suite-edit-log.jsonl",
                source_record_id=record_id,
                open_target="agent-ops/canonical-edits/suite-edit-log.jsonl",
                searchable_fields=[
                    "id",
                    "kind",
                    "status",
                    "summary",
                    "next_action",
                    "owner",
                    "targets",
                    "timestamp",
                    "approval",
                    "blocker",
                ],
                held_fields=["raw_source", *_default_held_fields("agent_ops", "canonical_editor")],
                tags=[str(row.get("kind") or ""), str(row.get("status") or "")],
                metadata=metadata,
            )
        )
    return docs


def _agent_ops_proof_search_documents() -> list[dict[str, Any]]:
    specs = [
        ("talk_to_agent", ROOT / "agent-ops" / "proof" / "talk-to-agent.jsonl"),
        ("talk_to_chrome", ROOT / "agent-ops" / "proof" / "talk-to-chrome.jsonl"),
    ]
    docs = []
    for lane_key, path in specs:
        for index, row in enumerate(_iter_jsonl(path)):
            source_ref = str(row.get("source_ref") or path.name)
            metadata = {
                "schema_version": row.get("schema_version", ""),
                "source_lines": row.get("source_lines", 0),
                "redactions": row.get("redactions", 0),
                "ported_at": row.get("ported_at", ""),
            }
            docs.append(
                _search_doc(
                    root_key="agent_ops",
                    lane_key=lane_key,
                    kind="agent_ops_proof_metadata",
                    event_date=_date_from_iso(str(row.get("ported_at") or "")),
                    event_at=str(row.get("ported_at") or ""),
                    title=f"{_clean_title(source_ref)} proof metadata",
                    summary=f"{path.name} · source lines {row.get('source_lines', 0)} · redactions {row.get('redactions', 0)}",
                    status=str(row.get("schema_version") or ""),
                    source_ref=source_ref,
                    source_path=path.relative_to(ROOT).as_posix(),
                    source_record_id=f"{path.name}:{index}",
                    open_target=path.relative_to(ROOT).as_posix(),
                    searchable_fields=["source_ref", "ported_at", "schema_version", "source_lines", "redactions"],
                    held_fields=["content", *_default_held_fields("agent_ops", lane_key)],
                    metadata=metadata,
                )
            )
    return docs


def _agent_ops_timestamp_search_documents() -> list[dict[str, Any]]:
    path = ROOT / "agent-ops" / "generated" / "agent-timestamps.jsonl"
    docs = []
    for index, row in enumerate(_iter_jsonl(path)):
        source_ref = str(row.get("source_ref") or "")
        docs.append(
            _search_doc(
                root_key="agent_ops",
                lane_key="agent_timestamps",
                kind="agent_timestamp_ref",
                event_date=_date_from_iso(str(row.get("source_mtime_utc") or row.get("ported_at") or "")),
                event_at=str(row.get("source_mtime_utc") or row.get("ported_at") or ""),
                title=f"Agent source timestamp {Path(source_ref).name or index}",
                summary=f"{source_ref} · target {row.get('target_key', '')} · source lines {row.get('source_lines', 0)}",
                status=str(row.get("schema_version") or ""),
                source_ref=source_ref,
                source_path=path.relative_to(ROOT).as_posix(),
                source_record_id=f"agent-timestamps:{index}",
                open_target=path.relative_to(ROOT).as_posix(),
                searchable_fields=["source_ref", "target_key", "ported_at", "source_mtime_utc", "source_lines", "schema_version"],
                held_fields=_default_held_fields("agent_ops", "agent_timestamps"),
                metadata={
                    "target_key": row.get("target_key", ""),
                    "source_lines": row.get("source_lines", 0),
                    "source_size_bytes": row.get("source_size_bytes", 0),
                },
            )
        )
    return docs


def _search_doc(**values: Any) -> dict[str, Any]:
    key = "|".join(
        str(values.get(name, ""))
        for name in ("root_key", "lane_key", "kind", "source_record_id", "event_at", "title")
    )
    values.setdefault("doc_id", f"search:{uuid.uuid5(uuid.NAMESPACE_URL, key).hex}")
    values.setdefault("stream", "")
    values.setdefault("event_date", "")
    values.setdefault("event_at", "")
    values.setdefault("summary", "")
    values.setdefault("status", "")
    values.setdefault("source_ref", "")
    values.setdefault("source_path", "")
    values.setdefault("source_record_id", "")
    values.setdefault("open_target", "")
    values.setdefault("external_url", "")
    values.setdefault("media_refs", [])
    values.setdefault("searchable_fields", [])
    values.setdefault("held_fields", [])
    values.setdefault("tags", [])
    values.setdefault("metadata", {})
    return values


def _normalize_search_document(doc: dict[str, Any]) -> dict[str, Any]:
    tags = [str(tag) for tag in doc.get("tags", []) if str(tag)]
    metadata = doc.get("metadata", {}) if isinstance(doc.get("metadata"), dict) else {}
    row = {
        "doc_id": str(doc["doc_id"]),
        "root_key": str(doc["root_key"]),
        "lane_key": str(doc["lane_key"]),
        "kind": str(doc["kind"]),
        "stream": str(doc.get("stream") or ""),
        "event_date": str(doc.get("event_date") or ""),
        "event_at": str(doc.get("event_at") or ""),
        "title": str(doc.get("title") or "untitled")[:240],
        "summary": str(doc.get("summary") or "")[:1000],
        "status": str(doc.get("status") or "")[:240],
        "source_ref": str(doc.get("source_ref") or "")[:500],
        "source_path": str(doc.get("source_path") or "")[:500],
        "source_record_id": str(doc.get("source_record_id") or "")[:260],
        "open_target": str(doc.get("open_target") or "")[:500],
        "external_url": str(doc.get("external_url") or "")[:500],
        "media_refs_json": json.dumps(doc.get("media_refs") or [], sort_keys=True),
        "searchable_fields_json": json.dumps(sorted(set(str(value) for value in doc.get("searchable_fields", []) if str(value))), sort_keys=True),
        "held_fields_json": json.dumps(sorted(set(str(value) for value in doc.get("held_fields", []) if str(value))), sort_keys=True),
        "tags_json": json.dumps(sorted(set(tags)), sort_keys=True),
        "metadata_json": json.dumps(metadata, sort_keys=True),
    }
    row["tags_text"] = " ".join(tags)
    row["metadata_text"] = _metadata_search_text(metadata)
    return row


def _metadata_search_text(metadata: dict[str, Any]) -> str:
    values = []
    for key, value in metadata.items():
        if isinstance(value, (str, int, float, bool)):
            values.append(f"{key} {value}")
        elif isinstance(value, list):
            values.append(f"{key} " + " ".join(str(item) for item in value if isinstance(item, (str, int, float, bool))))
        elif isinstance(value, dict):
            values.append(f"{key} " + " ".join(str(item) for item in value.values() if isinstance(item, (str, int, float, bool))))
    return " ".join(values)[:2000]


def _iter_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict):
                    rows.append(payload)
    except OSError:
        return []
    return rows


def _compact_counts(value: dict[str, Any]) -> str:
    parts = []
    for key, item in value.items():
        if isinstance(item, (str, int, float, bool)):
            parts.append(f"{key} {item}")
        elif isinstance(item, dict):
            parts.append(f"{key} " + " ".join(f"{k}:{v}" for k, v in item.items() if isinstance(v, (str, int, float, bool))))
    return " · ".join(parts)[:500]


def _json_payload(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if not value:
        return default
    try:
        return json.loads(str(value))
    except json.JSONDecodeError:
        return default


def _default_held_fields(root_key: str, lane_key: str) -> list[str]:
    if root_key == "palimpsest":
        return {
            "dated_timeline": ["raw_source_payloads", "raw_chat_messages", "raw_transcripts", "raw_tweet_text"],
            "project_tree": ["raw_project_files", "private_catalog_payloads"],
            "x_scraper": ["raw_tweet_text", "raw_json", "browser_session_data", "cookies", "screenshots"],
            "meeting_transcriber": ["raw_transcript_text", "raw_audio", "raw_video", "unreviewed_screenshots"],
            "lineage_privacy_health": ["secret_values", "raw_payloads"],
            "rag_sources": ["raw_chunks", "embeddings", "raw_chat_payloads"],
            "ai_chat_ingest": ["raw_messages", "raw_chat_payloads", "session_jsonl_payloads"],
            "newspaper": ["unannotated_items", "unrated_items", "raw_public_export"],
        }.get(lane_key, ["raw_payloads"])
    if root_key == "agent_ops":
        return {
            "canonical_editor": ["raw_source", "secret_values"],
            "talk_to_agent": ["content", "raw_proof_body"],
            "talk_to_chrome": ["content", "raw_proof_body", "browser_session_data"],
            "agent_timestamps": ["raw_source_body"],
        }.get(lane_key, ["raw_pratik_words", "archive_packet_bodies", "secret_values", "raw_payloads"])
    return []


def _lane_fit(root_key: str, lane_key: str) -> dict[str, str]:
    if root_key == "palimpsest":
        values = {
            "dated_timeline": ("ready", "ready", "metadata_only"),
            "project_tree": ("not_applicable", "metadata_only", "not_applicable"),
            "x_scraper": ("ready", "metadata_only", "held_until_redacted_adapter"),
            "meeting_transcriber": ("ready", "metadata_only", "held_until_transcript_policy"),
            "lineage_privacy_health": ("not_applicable", "status_section", "policy_metadata"),
            "rag_sources": ("not_applicable", "status_section", "source_readiness_only"),
            "ai_chat_ingest": ("ready", "usage_section", "held_until_annotation"),
            "newspaper": ("ready", "ready", "curated_view"),
        }
    else:
        values = {
            "agentops_md": ("metadata_dates_only", "status_section", "held"),
            "research_md": ("metadata_dates_only", "status_section", "held"),
            "mistakes_md": ("metadata_dates_only", "status_section", "held"),
            "insultbench_md": ("not_applicable", "status_section", "held"),
            "canonical_editor": ("ready", "status_section", "metadata_only"),
            "talk_to_agent": ("metadata_dates_only", "status_section", "held"),
            "talk_to_chrome": ("metadata_dates_only", "status_section", "held"),
            "agent_timestamps": ("ready", "status_section", "metadata_only"),
            "start_md": ("metadata_dates_only", "status_section", "held"),
        }
    calendar_fit, newspaper_fit, rag_fit = values.get(lane_key, ("not_applicable", "metadata_only", "held"))
    return {
        "calendar_fit": calendar_fit,
        "newspaper_fit": newspaper_fit,
        "rag_fit": rag_fit,
        "notes": "Derived private metadata projection; core lane state remains owned by suite-data-gate.json.",
    }


def _normalized_actions(actions: list[dict[str, Any]], lane_state: str) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for action in actions or []:
        state = str(action.get("state") or "hold")
        if lane_state != "live" and state == "live":
            state = "hold"
        normalized.append({"action_id": str(action.get("action_id") or "unknown"), "state": state})
    return normalized


def _lane_freshness(lane: dict[str, Any]) -> dict[str, Any]:
    files = lane.get("materialized_files", []) or []
    if not files:
        return freshness_for_path(GATE_PATH)
    freshness_values = [freshness_for_path(ROOT / relative) for relative in files]
    first = dict(freshness_values[0])
    statuses = {item.get("status") for item in freshness_values}
    if "missing" in statuses:
        first["status"] = "missing"
    elif "stale" in statuses:
        first["status"] = "stale"
    else:
        first["status"] = "fresh"
    return first


def freshness_for_path(path: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    gate_cfg = cfg if cfg is not None else gate_source()
    stale_after = int((gate_cfg.get("freshness_policy", {}) or {}).get("stale_after_minutes") or 1440)
    if not path.exists():
        return {"status": "missing", "path": _relative(path), "exists": False}
    mtime = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    age_minutes = max(0, int((datetime.now(UTC) - mtime).total_seconds() // 60))
    return {
        "status": "stale" if age_minutes > stale_after else "fresh",
        "path": _relative(path),
        "exists": True,
        "updated_at": mtime.isoformat(),
        "age_minutes": age_minutes,
        "stale_after_minutes": stale_after,
    }


def db_connect() -> sqlite3.Connection:
    ensure_database()
    conn = sqlite3.connect(database_path(), timeout=30, factory=ClosingConnection)
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.row_factory = sqlite3.Row
    return conn


def meta(conn: sqlite3.Connection) -> dict[str, Any]:
    values = {row["key"]: row["value"] for row in conn.execute("SELECT key,value FROM meta")}
    parsed = dict(values)
    for key in ("ports_json", "enabled_surfaces_json", "root_item_order_json", "root_labels_json", "storage_json"):
        if key in parsed:
            parsed[key.removesuffix("_json")] = json.loads(str(parsed[key]))
    return parsed


def payload_row(conn: sqlite3.Connection, name: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM payloads WHERE name = ?", (name,)).fetchone()
    if not row:
        return {"payload": {}, "freshness": {"status": "missing", "path": name, "exists": False}, "generated_at": ""}
    return {
        "payload": json.loads(row["payload_json"]),
        "freshness": json.loads(row["freshness_json"]),
        "generated_at": row["generated_at"],
    }


def lanes(conn: sqlite3.Connection, root_key: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lanes"
    params: tuple[Any, ...] = ()
    if root_key:
        sql += " WHERE root_key = ?"
        params = (root_key,)
    sql += " ORDER BY CASE root_key WHEN 'switchboard' THEN 1 WHEN 'palimpsest' THEN 2 WHEN 'agent_ops' THEN 3 ELSE 4 END, rowid"
    return [_lane_from_row(row) for row in conn.execute(sql, params)]


def lane(conn: sqlite3.Connection, root_key: str, lane_key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM lanes WHERE root_key = ? AND lane_key = ?", (root_key, lane_key)).fetchone()
    return _lane_from_row(row) if row else None


def _lane_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "root_key": row["root_key"],
        "lane_key": row["lane_key"],
        "label": row["label"],
        "original_row": row["original_row"],
        "state": row["state"],
        "running": bool(row["running"]),
        "exposure_state": row["exposure_state"],
        "ui_visible": bool(row["ui_visible"]),
        "api_path": row["api_path"],
        "blocker": row["blocker"],
        "make_running_action": row["make_running_action"],
        "materialized_files": json.loads(row["materialized_files_json"]),
        "actions": json.loads(row["actions_json"]),
        "freshness": json.loads(row["freshness_json"]),
    }


def lane_summary(lane_rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, dict[str, int]] = {}
    for item in lane_rows:
        bucket = summary.setdefault(item["root_key"], {"live": 0, "partial": 0, "hold": 0, "total": 0})
        bucket[item["state"]] += 1
        bucket["total"] += 1
    return summary


def root_summary(root_lanes: list[dict[str, Any]]) -> dict[str, int]:
    summary = {"live": 0, "partial": 0, "hold": 0, "total": 0}
    for item in root_lanes:
        summary[item["state"]] += 1
        summary["total"] += 1
    return summary


def aggregate_freshness(conn: sqlite3.Connection) -> dict[str, Any]:
    gate_payload = payload_row(conn, "suite_data_gate")
    db_path = database_path()
    return {
        "status": gate_payload["freshness"].get("status", "missing"),
        "data_gate": gate_payload["freshness"],
        "database": {
            "status": "fresh" if db_path.exists() else "missing",
            "path": _relative(db_path),
            "exists": db_path.exists(),
        },
    }


def node_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        gate_payload = payload_row(conn, "suite_data_gate")["payload"]
        all_lanes = lanes(conn)
        return {
            "schema_version": SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", NODE_ID),
            "mode": "read_api",
            "ports": m.get("ports", {}),
            "enabled_surfaces": m.get("enabled_surfaces", []),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": m.get("storage", DEFAULT_STORAGE),
            "install_layout": agent_ops_file_status(ROOT),
            "root_items": gate_payload.get("root_items", {}),
            "generated_at": m.get("generated_at"),
            "freshness": aggregate_freshness(conn),
            "lane_summary": lane_summary(all_lanes),
        }


def health_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        return {
            "ok": True,
            "schema_version": SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", NODE_ID),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": m.get("storage", DEFAULT_STORAGE),
            "install_layout": {
                "agent_ops_root_exists": (ROOT / "agent-ops").is_dir(),
                "documentation_root_exists": (ROOT / "documentation").is_dir(),
                "agent_ops_files_lazy": True,
            },
            "freshness": aggregate_freshness(conn),
        }


def lanes_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        all_lanes = lanes(conn)
        labels = m.get("root_labels", {})
        roots = []
        for root_key in m.get("root_item_order", []):
            root_lanes = [item for item in all_lanes if item["root_key"] == root_key]
            roots.append({"root_key": root_key, "label": labels.get(root_key, root_key), "lanes": root_lanes})
        return {
            "schema_version": LANE_SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", NODE_ID),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": m.get("storage", DEFAULT_STORAGE),
            "roots": roots,
            "lane_summary": lane_summary(all_lanes),
            "freshness": aggregate_freshness(conn),
        }


def agent_ops_files_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        return {
            "schema_version": "suite-agent-ops-files-v1",
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", NODE_ID),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "install_layout": agent_ops_file_status(ROOT),
            "note": "Agent Ops content files are created on first canonical editor write.",
        }


def lanes_for_root_payload(root_key: str) -> tuple[int, dict[str, Any]]:
    with db_connect() as conn:
        m = meta(conn)
        if root_key not in m.get("root_item_order", []):
            return 404, {"error": "unknown root", "root_key": root_key}
        root_lanes = lanes(conn, root_key)
        return 200, {
            "schema_version": LANE_SCHEMA_VERSION,
            "root_key": root_key,
            "lanes": root_lanes,
            "summary": root_summary(root_lanes),
            "storage": m.get("storage", DEFAULT_STORAGE),
        }


def lane_payload(root_key: str, lane_key: str) -> tuple[int, dict[str, Any]]:
    with db_connect() as conn:
        m = meta(conn)
        item = lane(conn, root_key, lane_key)
        if not item:
            return 404, {"error": "unknown lane", "root_key": root_key, "lane_key": lane_key}
        return 200, {"schema_version": LANE_SCHEMA_VERSION, "lane": item, "storage": m.get("storage", DEFAULT_STORAGE)}


def switchboard_companies_payload() -> dict[str, Any]:
    with db_connect() as conn:
        row = payload_row(conn, "project_tree")
        payload = row["payload"] or {"companies": [], "summary": {}, "task_activity": {}}
        return _with_node_meta(conn, payload, row)


def bric_board_payload() -> dict[str, Any]:
    with db_connect() as conn:
        row = payload_row(conn, "bric_registry")
        payload = row["payload"] or {"summary": {}, "bricks": []}
        return _with_node_meta(conn, payload, row)


def switchboard_task_ledger_payload() -> dict[str, Any]:
    with db_connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT i.*, t.body_preview
                FROM items i
                LEFT JOIN item_text t ON t.item_id = i.item_id
                WHERE i.item_type = 'task'
                ORDER BY i.happened_at DESC, i.source_path, i.source_id
                """
            )
        ]
        source_counts = Counter(row["source_path"] for row in rows)
        unique_count = len({row["source_id"] for row in rows if row["source_id"]})
        return {
            "schema_version": "switchboard-task-ledger-projection-v1",
            "mode": "canonical_item_projection",
            "row_count": len(rows),
            "unique_count": unique_count,
            "source_count": len(source_counts),
            "sources": [{"path": path, "rows": count} for path, count in sorted(source_counts.items())],
            "rows": [
                {
                    "item_id": row["item_id"],
                    "task_row_id": row["source_id"],
                    "task_id": row["source_id"],
                    "source_path": row["source_path"],
                    "source_index": 0,
                    "service_id": _str_item_tag(conn, row["item_id"], "service_id"),
                    "project_root": _str_item_tag(conn, row["item_id"], "project_root"),
                    "timestamp": row["happened_at"],
                    "title": row["item_title"],
                    "summary": row["item_summary"] or row.get("body_preview") or "",
                    "version": _str_item_tag(conn, row["item_id"], "version"),
                    "agent": _str_item_tag(conn, row["item_id"], "agent"),
                    "tool": _str_item_tag(conn, row["item_id"], "tool"),
                    "tags": [
                        tag["tag_value"]
                        for tag in conn.execute(
                            "SELECT tag_value FROM item_tags WHERE item_id = ? AND tag_key = 'tag' ORDER BY tag_value",
                            (row["item_id"],),
                        )
                    ],
                    "changed_paths": [],
                    "notes": [],
                    "runtime_services": [],
                    "dependencies": [],
                    "cross_dependencies": [],
                }
                for row in rows
            ],
        }


def canonical_stream_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT item_type, COUNT(*) AS count
        FROM items
        WHERE item_status = 'active'
        GROUP BY item_type
        """
    ).fetchall()
    by_type = {str(row["item_type"]): int(row["count"] or 0) for row in rows}
    return {
        "meeting": by_type.get("meeting", 0),
        "x": by_type.get("tweet", 0),
        "ai_chat": by_type.get("agent_session", 0),
        "timeline": by_type.get("timeline_day", 0),
        "task": by_type.get("task", 0),
    }


def streams_payload() -> dict[str, Any]:
    with db_connect() as conn:
        stream_counts = canonical_stream_counts(conn)
        streams = [
            {"key": "meeting", "plain_name": "Meetings", "count": stream_counts.get("meeting", 0), "mode": "dated"},
            {"key": "x", "plain_name": "X posts", "count": stream_counts.get("x", 0), "mode": "dated"},
            {"key": "ai_chat", "plain_name": "AI chats", "count": stream_counts.get("ai_chat", 0), "mode": "dated"},
            {"key": "code", "plain_name": "Palimpsest LOC", "count": palimpsest_code_lines(conn), "mode": "metric"},
        ]
        return {
            **_node_meta(conn, payload_row(conn, "source_refs")),
            "streams": streams,
            "freshness": {
                "meetings": payload_row(conn, "meetings")["freshness"],
                "source_refs": payload_row(conn, "source_refs")["freshness"],
                "twitter": freshness_for_path(TWIT_DB, gate_source()),
                "ai_chats": freshness_for_path(ASSISTANT_TIMELINE_RECORDS, gate_source()),
            },
        }


def palimpsest_fast_home_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = _int_param(params, "limit", 500)
    actions = action_status_payload().get("actions", [])
    with db_connect() as conn:
        m = meta(conn)
        stream_counts = canonical_stream_counts(conn)
        streams = [
            {"key": "meeting", "plain_name": "Meetings", "count": stream_counts.get("meeting", 0), "mode": "dated"},
            {"key": "x", "plain_name": "X posts", "count": stream_counts.get("x", 0), "mode": "dated"},
            {"key": "ai_chat", "plain_name": "AI chats", "count": stream_counts.get("ai_chat", 0), "mode": "dated"},
            {"key": "code", "plain_name": "Palimpsest LOC", "count": palimpsest_code_lines(conn), "mode": "metric"},
        ]
        health = {
            "ok": True,
            "schema_version": SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", NODE_ID),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": m.get("storage", DEFAULT_STORAGE),
            "install_layout": {
                "agent_ops_root_exists": (ROOT / "agent-ops").is_dir(),
                "documentation_root_exists": (ROOT / "documentation").is_dir(),
                "agent_ops_files_lazy": True,
            },
            "freshness": aggregate_freshness(conn),
        }
        activities = fast_home_activities(limit, conn)
        source_inventory = source_inventory_payload(conn)
    return {
        "schema_version": "suite-palimpsest-fast-home-v1",
        "health": health,
        "streams": streams,
        "activities": activities,
        "source_refs": [],
        "source_inventory": source_inventory,
        "actions": [fast_action_summary(action) for action in actions],
    }


def source_inventory_payload(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    assistant_sources = assistant_source_inventory_from_db(conn) if conn is not None else assistant_source_inventory()
    if conn is None:
        with db_connect() as owned_conn:
            stream_counts = canonical_stream_counts(owned_conn)
    else:
        stream_counts = canonical_stream_counts(conn)
    cards = [
        *assistant_sources,
        {
            "source": "Meeting Extractor",
            "stream": "meeting",
            "lane": "Finalised",
            "records": stream_counts.get("meeting", 0),
            "threads": 0,
            "messages": 0,
            "token_receipts": 0,
            "provider_tokens": 0,
            "models": 0,
            "summary": "Extracted meeting videos, transcripts, screenshots, and manifests.",
        },
        {
            "source": "X Scraper",
            "stream": "x",
            "lane": "Finalised",
            "records": stream_counts.get("x", 0),
            "threads": 0,
            "messages": 0,
            "token_receipts": 0,
            "provider_tokens": 0,
            "models": 0,
            "summary": "Collected posts and comment events.",
        },
        {
            "source": "Switchboard Sync",
            "stream": "switchboard",
            "lane": "To collect",
            "records": 0,
            "threads": 0,
            "messages": 0,
            "token_receipts": 0,
            "provider_tokens": 0,
            "models": 0,
            "summary": "Sync slot is visible; source inventory is not wired into Palimpsest yet.",
        },
    ]
    return cards


def assistant_source_inventory_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    for item in conn.execute("SELECT item_id FROM items WHERE item_type = 'agent_session'"):
        item_id = str(item["item_id"])
        rows.append(
            {
                "source_type": _str_item_tag(conn, item_id, "source_type"),
                "record_kind": _str_item_tag(conn, item_id, "record_kind") or "agent_session",
                "thread_key": _str_item_tag(conn, item_id, "thread_key"),
                "message_count": _int_item_tag(conn, item_id, "message_count"),
                "input_messages": 0,
                "output_messages": 0,
                "token_count": _int_item_tag(conn, item_id, "token_count"),
                "input_token_count": 0,
                "output_token_count": 0,
                "tool_token_count": 0,
                "thinking_token_count": 0,
                "other_token_count": 0,
                "model": _str_item_tag(conn, item_id, "model"),
            }
        )
    source_map = {
        "chatgpt_web_export": "ChatGPT web export",
        "claude_web_export": "Claude web export",
    }
    grouped: dict[str, list[dict[str, Any]]] = {source: [] for source in ("Codex local", "Claude local", "ChatGPT web export", "Claude web export")}
    for row in rows:
        source_type = str(row.get("source_type") or "")
        if source_type.startswith("codex"):
            source = "Codex local"
        elif source_type.startswith("claude_code") or source_type.startswith("claude_desktop"):
            source = "Claude local"
        else:
            source = source_map.get(source_type, "")
        if source:
            grouped[source].append(row)
    return assistant_inventory_cards(grouped)


def assistant_source_inventory() -> list[dict[str, Any]]:
    if not ASSISTANT_USAGE_LATEST.exists():
        return []
    try:
        stat = ASSISTANT_USAGE_LATEST.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return []
    if ASSISTANT_SOURCE_INVENTORY_CACHE.get("stamp") == stamp:
        return list(ASSISTANT_SOURCE_INVENTORY_CACHE.get("cards") or [])
    try:
        payload = json.loads(ASSISTANT_USAGE_LATEST.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    rows = payload.get("rows") or []
    order = ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"]
    grouped: dict[str, list[dict[str, Any]]] = {source: [] for source in order}
    for row in rows:
        source = str(row.get("source") or "")
        if source in grouped:
            grouped[source].append(row)
    cards = assistant_inventory_cards(grouped)
    ASSISTANT_SOURCE_INVENTORY_CACHE["stamp"] = stamp
    ASSISTANT_SOURCE_INVENTORY_CACHE["cards"] = cards
    return list(cards)


def assistant_inventory_cards(grouped: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    order = ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"]
    cards = []
    for source in order:
        source_rows = grouped.get(source, [])
        provider_tokens = sum(int(row.get("provider_total_tokens") or row.get("token_count") or 0) for row in source_rows)
        token_receipts = sum(1 for row in source_rows if row.get("record_kind") == "token_receipt" or int(row.get("provider_total_tokens") or row.get("token_count") or 0))
        messages = sum(int(row.get("message_count") or 0) for row in source_rows)
        input_messages = sum(int(row.get("input_messages") or 0) for row in source_rows)
        output_messages = sum(int(row.get("output_messages") or 0) for row in source_rows)
        models = {str(row.get("model") or "").strip() for row in source_rows if str(row.get("model") or "").strip()}
        threads = {str(row.get("thread_key") or "") for row in source_rows if row.get("thread_key")}
        record_kinds = Counter(str(row.get("record_kind") or "metadata") for row in source_rows)
        token_types = {
            "input_tokens": sum(int(row.get("input_tokens") or row.get("input_token_count") or 0) for row in source_rows),
            "output_tokens": sum(int(row.get("output_tokens") or row.get("output_token_count") or 0) for row in source_rows),
            "tool_tokens": sum(int(row.get("tool_tokens") or row.get("tool_token_count") or 0) for row in source_rows),
            "thinking_tokens": sum(int(row.get("reasoning_tokens") or row.get("thinking_token_count") or 0) for row in source_rows),
            "other_tokens": sum(int(row.get("other_token_count") or 0) for row in source_rows),
        }
        providers = Counter(str(row.get("internal_source_type") or row.get("source_type") or source) for row in source_rows)
        model_breakdown = assistant_model_breakdown(source_rows)
        quality_score, quality_label, limitations = assistant_source_quality(
            source=source,
            threads=len(threads),
            messages=messages,
            provider_tokens=provider_tokens,
            token_receipts=token_receipts,
            models=len(models),
        )
        lane = "Collected not annotated"
        if source == "Claude web export":
            summary = "Poorest assistant source: conversations and messages only; no model or token receipts in the export."
        elif source == "ChatGPT web export":
            summary = "Conversation history with message counts and model labels; no provider token receipts."
        elif source == "Codex local":
            summary = "Richest assistant source: local threads, message roles, models, and provider token receipts."
        else:
            summary = "Rich local assistant source: threads, message roles, models, and provider token receipts."
        cards.append(
            {
                "feature_root": "palimpsest",
                "feature_key": "ai_chat_ingest",
                "feature_label": "Palimpsest AI Chat Ingest",
                "feature_flow": ["ai_chat_ingest", "dated_timeline", "rag_sources"],
                "timeline_feature_key": "dated_timeline",
                "timeline_feature_label": "Palimpsest Timeline",
                "rag_feature_key": "rag_sources",
                "rag_feature_label": "Palimpsest RAG",
                "annotation_status": "collected_not_annotated",
                "source": source,
                "stream": "ai_chat",
                "lane": lane,
                "records": len(source_rows),
                "threads": len(threads),
                "thread_count": len(threads),
                "messages": messages,
                "turn_count": input_messages + output_messages,
                "roles": {"human": input_messages, "agent": output_messages},
                "human_turns": input_messages,
                "agent_turns": output_messages,
                "human_turn_count": input_messages,
                "agent_turn_count": output_messages,
                "input_messages": input_messages,
                "output_messages": output_messages,
                "token_receipts": token_receipts,
                "token_usage_record_count": token_receipts,
                "provider_tokens": provider_tokens,
                "provider_total_tokens": provider_tokens,
                "providers": dict(sorted(providers.items())),
                "token_types": token_types,
                "models": len(models),
                "model_count": len(models),
                "record_kinds": dict(sorted(record_kinds.items())),
                "model_breakdown": model_breakdown,
                "quality_score": quality_score,
                "quality_label": quality_label,
                "limitations": limitations,
                "summary": summary,
            }
        )
    return cards


def assistant_model_breakdown(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        model = str(row.get("model") or "").strip() or "model not recorded"
        bucket = buckets.setdefault(
            model,
            {
                "model": model,
                "records": 0,
                "threads": set(),
                "messages": 0,
                "input_messages": 0,
                "output_messages": 0,
                "token_receipts": 0,
                "provider_tokens": 0,
            },
        )
        bucket["records"] += 1
        thread_key = str(row.get("thread_key") or "")
        if thread_key:
            bucket["threads"].add(thread_key)
        bucket["messages"] += int(row.get("message_count") or 0)
        bucket["input_messages"] += int(row.get("input_messages") or 0)
        bucket["output_messages"] += int(row.get("output_messages") or 0)
        if row.get("record_kind") == "token_receipt":
            bucket["token_receipts"] += 1
        bucket["provider_tokens"] += int(row.get("provider_total_tokens") or row.get("token_count") or 0)
    out = []
    for bucket in buckets.values():
        item = dict(bucket)
        item["threads"] = len(bucket["threads"])
        out.append(item)
    return sorted(out, key=lambda item: (int(item["provider_tokens"]), int(item["messages"]), int(item["records"])), reverse=True)


def assistant_source_quality(
    *,
    source: str,
    threads: int,
    messages: int,
    provider_tokens: int,
    token_receipts: int,
    models: int,
) -> tuple[int, str, list[str]]:
    score = 0
    limitations = []
    if threads:
        score += 20
    else:
        limitations.append("no thread ids")
    if messages:
        score += 20
    else:
        limitations.append("no message counts")
    if models:
        score += 20
    else:
        limitations.append("no model names")
    if provider_tokens and token_receipts:
        score += 40
    else:
        limitations.append("no provider token receipts")
    if source == "ChatGPT web export" and models and messages:
        score = max(score, 60)
    if score >= 90:
        label = "best"
    elif score >= 75:
        label = "good"
    elif score >= 55:
        label = "useful but incomplete"
    else:
        label = "poor"
    return score, label, limitations


def fast_action_summary(action: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "action_id",
        "action_type",
        "status",
        "created_at",
        "updated_at",
        "age_seconds",
        "updated_seconds_ago",
        "display_name",
        "meeting_id",
        "output_video",
        "output_video_exists",
        "pull_stats",
    )
    return {key: action.get(key) for key in keys if key in action}


def fast_home_activities(limit: int, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    limit = max(50, min(limit, 1000))
    if conn is None:
        with db_connect() as owned_conn:
            rows = all_palimpsest_activities(owned_conn)
    else:
        rows = all_palimpsest_activities(conn)
    today_md = date.today().isoformat()[5:10]
    on_this_day = [row for row in rows if str(row.get("date") or "")[5:10] == today_md]
    visible = [row for row in rows if row.get("stream") != "ai_chat"]
    ai_rows = [row for row in rows if row.get("stream") == "ai_chat"]
    on_this_day.sort(key=lambda row: str(row.get("event_at") or row.get("date") or ""), reverse=True)
    visible.sort(key=lambda row: str(row.get("date") or ""), reverse=True)
    ai_rows.sort(key=lambda row: str(row.get("date") or ""), reverse=True)
    visible_limit = min(len(visible), max(100, limit // 2))
    ai_limit = max(0, limit - visible_limit)
    selected = []
    seen = set()
    for row in on_this_day + visible[:visible_limit] + ai_rows[:ai_limit]:
        key = (row.get("stream"), row.get("source_record_id"), row.get("event_at"), row.get("date"))
        if key in seen:
            continue
        seen.add(key)
        selected.append(row)
    return selected


def activities_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    with db_connect() as conn:
        activities = all_palimpsest_activities(conn)
        start = _date_param(params, "from")
        end = _date_param(params, "to")
        exact = _date_param(params, "date")
        month_day = (params.get("month_day") or [""])[0]
        year = _int_param(params, "year", 0) if "year" in params else 0
        month = _int_param(params, "month", 0) if "month" in params else 0
        limit = _int_param(params, "limit", 0) if "limit" in params else 0
        stream = (params.get("stream") or [""])[0]
        if stream:
            activities = [item for item in activities if item.get("stream") == stream]
        if exact:
            activities = [item for item in activities if date.fromisoformat(item["date"]) == exact]
        if month_day:
            activities = [item for item in activities if item["date"][5:] == month_day]
        if year:
            activities = [item for item in activities if date.fromisoformat(item["date"]).year == year]
        if month:
            activities = [item for item in activities if date.fromisoformat(item["date"]).month == month]
        if start:
            activities = [item for item in activities if date.fromisoformat(item["date"]) >= start]
        if end:
            activities = [item for item in activities if date.fromisoformat(item["date"]) <= end]
        if limit:
            activities = activities[-limit:]
        row = payload_row(conn, "meetings")
        return {
            **_node_meta(conn, row),
            "activities": activities,
            "source_counts": Counter(item["stream"] for item in activities),
            "stream_summary": stream_summary(activities),
            "token_summary": token_summary(activities),
            "freshness": row["freshness"],
        }


def activity_index_payload() -> dict[str, Any]:
    with db_connect() as conn:
        activities = all_palimpsest_activities(conn)
        dates = sorted({item["date"] for item in activities})
        months = sorted({item["date"][:7] for item in activities})
        years = sorted({int(item["date"][:4]) for item in activities if item.get("date")})
        return {
            **_node_meta(conn, payload_row(conn, "meetings")),
            "count": len(activities),
            "min_date": dates[0] if dates else "",
            "max_date": dates[-1] if dates else "",
            "months": months,
            "years": years,
            "source_counts": Counter(item["stream"] for item in activities),
        }


def calendar_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    with db_connect() as conn:
        today = date.today()
        year = _int_param(params, "year", today.year)
        month = _int_param(params, "month", today.month)
        _, days_in_month = cal.monthrange(year, month)
        activities = all_palimpsest_activities(conn)
        day_counts: dict[str, dict[str, int]] = {}
        for day in range(1, days_in_month + 1):
            key = date(year, month, day).isoformat()
            stream_counts = Counter(item["stream"] for item in activities if item["date"] == key)
            if stream_counts:
                day_counts[key] = dict(stream_counts)
        row = payload_row(conn, "meetings")
        return {**_node_meta(conn, row), "year": year, "month": month, "day_counts": day_counts, "freshness": row["freshness"]}


def token_stats_payload() -> dict[str, Any]:
    with db_connect() as conn:
        rows = []
        for row in conn.execute(
            """
            SELECT substr(i.happened_at, 1, 10) AS event_date, COUNT(*) AS rows, SUM(t.word_count) AS words
            FROM items i
            LEFT JOIN item_text t ON t.item_id = i.item_id
            WHERE i.item_type = 'agent_session'
            GROUP BY substr(i.happened_at, 1, 10)
            ORDER BY event_date
            """
        ):
            tokens = 0
            for item in conn.execute(
                "SELECT item_id FROM items WHERE item_type = 'agent_session' AND substr(happened_at, 1, 10) = ?",
                (row["event_date"],),
            ):
                tokens += _int_item_tag(conn, str(item["item_id"]), "token_count")
            rows.append({"event_date": row["event_date"], "stream": "ai_chat", "tokens": tokens, "words": row["words"], "rows": row["rows"]})
        daily = [
            {
                "date": row["event_date"],
                "stream": row["stream"],
                "tokens": int(row["tokens"] or 0),
                "input_tokens": 0,
                "output_tokens": 0,
                "tool_tokens": 0,
                "thinking_tokens": 0,
                "other_tokens": 0,
                "component_tokens": 0,
                "token_balance": int(row["tokens"] or 0),
                "words": int(row["words"] or 0),
                "rows": int(row["rows"] or 0),
            }
            for row in rows
        ]
        monthly_counter: dict[tuple[str, str], dict[str, int]] = {}
        yearly_counter: dict[tuple[str, str], dict[str, int]] = {}
        for item in daily:
            for key, bucket in ((item["date"][:7], monthly_counter), (item["date"][:4], yearly_counter)):
                target = bucket.setdefault(
                    (key, item["stream"]),
                    {
                        "tokens": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "tool_tokens": 0,
                        "thinking_tokens": 0,
                        "other_tokens": 0,
                        "component_tokens": 0,
                        "token_balance": 0,
                        "words": 0,
                        "rows": 0,
                    },
                )
                for metric in (
                    "tokens",
                    "input_tokens",
                    "output_tokens",
                    "tool_tokens",
                    "thinking_tokens",
                    "other_tokens",
                    "component_tokens",
                    "token_balance",
                    "words",
                    "rows",
                ):
                    target[metric] += item[metric]
        monthly = [{"month": key[0], "stream": key[1], **value} for key, value in sorted(monthly_counter.items())]
        yearly = [{"year": key[0], "stream": key[1], **value} for key, value in sorted(yearly_counter.items())]
        return {**_node_meta(conn, payload_row(conn, "meetings")), "daily": daily, "monthly": monthly, "yearly": yearly}


def stream_summary(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter(item["stream"] for item in activities)
    tokens = Counter()
    input_tokens = Counter()
    output_tokens = Counter()
    tool_tokens = Counter()
    thinking_tokens = Counter()
    other_tokens = Counter()
    words = Counter()
    tagged = Counter()
    for item in activities:
        stream = item["stream"]
        tokens[stream] += int(item.get("token_count") or 0)
        input_tokens[stream] += int(item.get("input_token_count") or 0)
        output_tokens[stream] += int(item.get("output_token_count") or 0)
        tool_tokens[stream] += int(item.get("tool_token_count") or 0)
        thinking_tokens[stream] += int(item.get("thinking_token_count") or 0)
        other_tokens[stream] += int(item.get("other_token_count") or 0)
        words[stream] += int(item.get("word_count") or 0)
        if item.get("tags"):
            tagged[stream] += 1
    return [
        {
            "stream": stream,
            "count": count,
            "tokens": tokens[stream],
            "input_tokens": input_tokens[stream],
            "output_tokens": output_tokens[stream],
            "tool_tokens": tool_tokens[stream],
            "thinking_tokens": thinking_tokens[stream],
            "other_tokens": other_tokens[stream],
            "words": words[stream],
            "tagged": tagged[stream],
        }
        for stream, count in sorted(counts.items())
    ]


def token_summary(activities: list[dict[str, Any]]) -> dict[str, int]:
    component_tokens = sum(int(item.get("component_token_count") or 0) for item in activities)
    tokens = sum(int(item.get("token_count") or 0) for item in activities)
    return {
        "tokens": tokens,
        "input_tokens": sum(int(item.get("input_token_count") or 0) for item in activities),
        "output_tokens": sum(int(item.get("output_token_count") or 0) for item in activities),
        "tool_tokens": sum(int(item.get("tool_token_count") or 0) for item in activities),
        "thinking_tokens": sum(int(item.get("thinking_token_count") or 0) for item in activities),
        "other_tokens": sum(int(item.get("other_token_count") or 0) for item in activities),
        "component_tokens": component_tokens,
        "token_balance": tokens - component_tokens,
        "words": sum(int(item.get("word_count") or 0) for item in activities),
        "rows": len(activities),
    }


def tool_payload(tool: str) -> dict[str, Any]:
    with db_connect() as conn:
        refs = source_refs_from_db(conn)
        activities = meeting_activities_from_db(conn)
        tools = {
            "meeting": {
                "plain_what": "Screen-recorded meetings converted into redacted metadata, transcript refs, and artifact counts.",
                "metrics": [
                    {"label": "Recordings", "value": len(activities)},
                    {"label": "Each", "value": "audio / transcript / shots"},
                ],
                "actions": _actions(["scan_desktop", "start_extraction", "add_path"]),
            },
            "x": {
                "plain_what": "One X/Twit collector: fresh posts, comments, Palimpsest export, and timeline rows.",
                "metrics": _twit_metrics(),
                "actions": _actions(["x_collect_fresh"]),
            },
            "switchboard": {
                "plain_what": "Switchboard work projected into Palimpsest as timeline material.",
                "metrics": [
                    {"label": "Workspaces", "value": ref_num(refs, "workspaces-manifest")},
                    {"label": "Projects", "value": ref_num(refs, "projects-manifest")},
                    {"label": "Services", "value": ref_num(refs, "services-manifest")},
                    {"label": "Done tasks", "value": ref_num(refs, "old-switchboard-completed-tasks")},
                ],
                "actions": _held_actions(["sync_switchboard"]),
            },
            "agentops": {
                "plain_what": "Agent Ops manager record metadata. Product UI/runtime remains held.",
                "metrics": [{"label": "Gate", "value": "hold"}],
                "actions": _held_actions(["sync_agent_ops"]),
            },
            "aichat": {
                "plain_what": "ChatGPT and Claude conversation lanes. Raw messages stay private.",
                "metrics": _ai_chat_metrics(conn),
                "pull_stats": _ai_chat_pull_stats(conn),
                "actions": _actions(["local_pull", "add_export_root"]) + _held_actions(["dot47_pull"]),
            },
        }
        if tool not in tools:
            return {"error": "unknown tool", "tool": tool}
        row = payload_row(conn, "source_refs")
        return {**_node_meta(conn, row), "tool": tool, **tools[tool], "freshness": row["freshness"]}


def meeting_detail_payload(meeting_id: str) -> tuple[int, dict[str, Any]]:
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", meeting_id).strip("-")
    if not safe_id:
        return 400, {"error": "meeting id is required"}
    meeting_dir = MEETING_EXTRACTOR_ROOT / "library" / safe_id
    manifest_path = meeting_dir / "manifest.json"
    if not manifest_path.exists():
        return 404, {"error": "meeting not found", "meeting_id": safe_id}
    manifest = load_json(manifest_path, {})
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    transcript_path = Path(str(artifacts.get("transcript_text") or meeting_dir / "transcripts_whisper" / "source_proxy.txt"))
    breakdown_path = Path(str(artifacts.get("meeting_breakdown_md") or meeting_dir / "meeting_breakdown_mlx.md"))
    transcript = _read_text_limited(transcript_path, 24000)
    breakdown = _read_text_limited(breakdown_path, 24000)
    source = manifest.get("source") or {} if isinstance(manifest, dict) else {}
    archive = source.get("archive") or {} if isinstance(source, dict) else {}
    artifact_status = meeting_artifact_status(artifacts)
    return 200, {
        "schema_version": "suite-palimpsest-meeting-detail-v1",
        "meeting_id": safe_id,
        "manifest": str(manifest_path),
        "source": source.get("path", "") if isinstance(source, dict) else "",
        "metadata": {
            "source_path": source.get("path", "") if isinstance(source, dict) else "",
            "archive_path": archive.get("archive_path", "") if isinstance(archive, dict) else "",
            "original_path": archive.get("original_path", "") if isinstance(archive, dict) else "",
            "raw_archived": bool(source.get("raw_archived")) if isinstance(source, dict) else False,
            "updated_at": manifest.get("updated_at_local") or manifest.get("updated_at_utc") or "",
            "duration_sec": (source.get("metadata") or {}).get("duration_sec") if isinstance(source, dict) else None,
        },
        "artifacts": artifacts,
        "artifact_status": artifact_status,
        "output_targets": meeting_output_targets(artifacts),
        "artifact_summary": meeting_artifact_summary(manifest, artifact_status),
        "status": manifest.get("status", "") if isinstance(manifest, dict) else "",
        "parallel_context": manifest.get("parallel_context", []) if isinstance(manifest, dict) else [],
        "transcript": transcript,
        "breakdown": breakdown,
    }


def meeting_output_targets(artifacts: dict[str, Any]) -> list[dict[str, Any]]:
    labels = {
        "compressed_proxy": "Compressed video",
        "smoke_proxy": "Smoke video",
        "audio_wav": "Audio",
        "transcript_text": "Transcript text",
        "meeting_breakdown_md": "Timeline breakdown",
        "screenshots_index": "Screenshot index",
    }
    targets = []
    for key, label in labels.items():
        value = str(artifacts.get(key) or "")
        if not value:
            continue
        path = Path(value)
        targets.append(
            {
                "key": key,
                "label": label,
                "path": value,
                "exists": path.exists(),
                "size_bytes": path.stat().st_size if path.exists() and path.is_file() else 0,
            }
        )
    return targets


def meeting_artifact_status(artifacts: dict[str, Any]) -> dict[str, Any]:
    required = ("compressed_proxy", "audio_wav", "transcript_text", "meeting_breakdown_md", "screenshots_index")
    status = {}
    missing = []
    for key in required:
        value = str(artifacts.get(key) or "")
        exists = bool(value) and Path(value).exists()
        status[key] = {"path": value, "exists": exists}
        if not exists:
            missing.append(key)
    status["missing_required"] = missing
    status["ok"] = not missing
    return status


def meeting_artifact_summary(manifest: dict[str, Any], artifact_status: dict[str, Any]) -> dict[str, Any]:
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    source = manifest.get("source", {}) if isinstance(manifest, dict) else {}
    metadata = source.get("metadata", {}) if isinstance(source, dict) else {}
    return {
        "duration_sec": metadata.get("duration_sec"),
        "source_size_bytes": metadata.get("size_bytes"),
        "compressed_proxy_size_bytes": _path_size(artifacts.get("compressed_proxy")),
        "audio_size_bytes": _path_size(artifacts.get("audio_wav")),
        "frame_count": int(artifacts.get("bucket_count") or 0),
        "selected_screenshots": int(artifacts.get("selected_screenshots") or 0),
        "transcript_chars": len(_read_text_limited(Path(str(artifacts.get("transcript_text") or "")), 10_000_000)),
        "ok": bool(artifact_status.get("ok")),
        "missing_required": artifact_status.get("missing_required", []),
    }


def _path_size(value: Any) -> int:
    if not value:
        return 0
    path = Path(str(value))
    return path.stat().st_size if path.exists() and path.is_file() else 0


def _human_size(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _read_text_limited(path: Path, limit: int) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except OSError:
        return ""


def action_status_payload() -> dict[str, Any]:
    return {
        "schema_version": "suite-palimpsest-actions-v1",
        "actions": sorted((_action_status(path) for path in ACTIONS_DIR.glob("*.json")), key=lambda item: item["updated_at"], reverse=True),
    }


def action_post_payload(path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if path == "/api/palimpsest/actions/open-target":
        target = str(body.get("target") or "").strip()
        if not target:
            return 400, {"error": "target is required"}
        if target.startswith(("https://", "http://")):
            subprocess.Popen(["open", target], start_new_session=True)
            return 200, {"status": "opened", "target": target}
        local = Path(target).expanduser()
        if not local.exists():
            return 404, {"error": "target does not exist", "target": str(local)}
        subprocess.Popen(["open", str(local)], start_new_session=True)
        return 200, {"status": "opened", "target": str(local)}
    if path == "/api/palimpsest/actions/meeting/start":
        source = str(body.get("path") or "").strip()
        if not source:
            return 400, {"error": "path is required"}
        return _start_action(
            "meeting-extract",
            [
                "python3",
                str(MEETING_BRIC),
                "ingest",
                "--input",
                source,
                "--compression-mode",
                "fast-hevc",
            ],
            ROOT / "palimpsest" / "meeting-extractor",
            {"source": source},
        )
    if path == "/api/palimpsest/actions/meeting/scan-desktop":
        return _start_action(
            "meeting-scan-desktop",
            [
                "python3",
                str(MEETING_BRIC),
                "ingest",
                "--latest-desktop",
                "--compression-mode",
                "fast-hevc",
            ],
            ROOT / "palimpsest" / "meeting-extractor",
            {"source": str(DESKTOP_ROOT), "selection": "latest_desktop_screen_recording"},
        )
    if path == "/api/palimpsest/actions/x/sync":
        return _start_action(
            "x-collect-fresh",
            [str(TWIT_PYTHON), "-m", "twit", "collect", "fresh", "--max-posts", "100"],
            TWIT_ROOT,
            {"source": "twit", "tool_root": str(TWIT_ROOT)},
            env=_twit_env(),
        )
    if path == "/api/palimpsest/actions/aichat/local-pull":
        root = Path(str(body.get("path") or Path.home() / "Downloads")).expanduser()
        if not root.exists():
            return 400, {"error": "export root does not exist", "path": str(root)}
        return _start_ai_chat_action(root)
    if path == "/api/palimpsest/actions/aichat/add-export-root":
        root = Path(str(body.get("path") or "")).expanduser()
        if not root.exists():
            return 400, {"error": "export root does not exist", "path": str(root)}
        return _start_ai_chat_action(root)
    if path == "/api/palimpsest/actions/aichat/dot47-pull":
        return 403, {"status": "blocked", "reason": ".47 pull is human-gated; local pull is open."}
    return 404, {"error": "not found", "path": path}


def source_refs_payload() -> dict[str, Any]:
    with db_connect() as conn:
        row = payload_row(conn, "source_refs")
        refs = source_refs_from_db(conn)
        safe_refs = []
        for ref in refs:
            shape = ref.get("shape", {}) or {}
            safe_refs.append(
                {
                    "category": ref.get("category", ""),
                    "system": ref.get("system", ""),
                    "exists": bool(ref.get("exists")),
                    "privacy": ref.get("privacy", ""),
                    "transfer_status": ref.get("transfer_status", ""),
                    "prompt_use_policy": ref.get("prompt_use_policy", ""),
                    "raw_content_committed": bool(ref.get("raw_content_committed", False)),
                    "notes": ref.get("notes", ""),
                    "next_bric": ref.get("next_bric", ""),
                    "line_count": ref.get("line_count"),
                    "size_bytes": ref.get("size_bytes"),
                    "sha256": ref.get("sha256", ""),
                    "shape": {
                        key: value
                        for key, value in shape.items()
                        if key
                        in {
                            "json_parse",
                            "jsonl_rows",
                            "sources_count",
                            "item_count",
                            "tasks_count",
                            "top_level_type",
                            "top_level_keys",
                        }
                    },
                    "local_ref_name": Path(str(ref.get("local_ref", ""))).name,
                }
            )
        return {
            **_node_meta(conn, row),
            "summary": (row["payload"] or {}).get("summary", {}),
            "refs": safe_refs,
            "freshness": row["freshness"],
        }


def code_lines_payload() -> dict[str, Any]:
    with db_connect() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM code_metrics ORDER BY product, layer, path")]
        products: dict[str, Any] = {}
        lanes_by_product: dict[str, dict[str, Any]] = {}
        global_totals = {"backend": 0, "frontend": 0, "operations": 0, "manager": 0, "total": 0}
        for row in rows:
            product = row["product"]
            layer = row["layer"]
            lane_key = row["lane_key"]
            code_lines = int(row["code_lines"])
            bucket = products.setdefault(product, {"backend": 0, "frontend": 0, "operations": 0, "manager": 0, "total": 0, "files": 0})
            bucket[layer] = int(bucket.get(layer, 0)) + code_lines
            bucket["total"] += code_lines
            bucket["files"] += 1
            lane_bucket = lanes_by_product.setdefault(product, {}).setdefault(
                lane_key, {"backend": 0, "frontend": 0, "operations": 0, "manager": 0, "total": 0, "files": 0}
            )
            lane_bucket[layer] = int(lane_bucket.get(layer, 0)) + code_lines
            lane_bucket["total"] += code_lines
            lane_bucket["files"] += 1
            global_totals[layer] = int(global_totals.get(layer, 0)) + code_lines
            global_totals["total"] += code_lines
        products.setdefault("agent_ops", {"backend": 0, "frontend": 0, "operations": 0, "manager": 0, "total": 0, "files": 0})
        lanes_by_product.setdefault("agent_ops", {})
        return {
            "schema_version": "suite-code-lines-v1",
            "count_rule": "nonblank non-comment lines for active code files; archives, runtime, logs, sysdocs, and documentation are excluded from product code counts",
            "products": products,
            "lanes_by_product": lanes_by_product,
            "global": global_totals,
            "agent_ops_note": {
                "has_backend": False,
                "has_frontend": False,
                "root_exists": (ROOT / "agent-ops").is_dir(),
                "mode": "manager files created lazily by canonical editor",
            },
            "files": rows,
        }


def search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    query = (params.get("q") or [""])[0].strip()
    root = (params.get("root") or [""])[0].strip()
    lane_key = (params.get("lane") or [""])[0].strip()
    stream = (params.get("stream") or [""])[0].strip()
    kind = (params.get("kind") or [""])[0].strip()
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    limit = max(1, min(_int_param(params, "limit", 25), 100))
    with db_connect() as conn:
        rows = _search_rows(conn, query, root=root, lane_key=lane_key, stream=stream, kind=kind, start=start, end=end, limit=limit)
        row = payload_row(conn, "suite_data_gate")
        return {
            **_node_meta(conn, row),
            "schema_version": "suite-search-v1",
            "query": query,
            "filters": {
                "root": root,
                "lane": lane_key,
                "stream": stream,
                "kind": kind,
                "from": start.isoformat() if start else "",
                "to": end.isoformat() if end else "",
            },
            "count": len(rows),
            "results": [_search_result_from_row(row, query) for row in rows],
            "freshness": aggregate_freshness(conn),
        }


def items_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = max(1, min(_int_param(params, "limit", 100), 500))
    item_type = (params.get("item_type") or [""])[0].strip()
    privacy = (params.get("privacy") or [""])[0].strip()
    source_name = (params.get("source_name") or [""])[0].strip()
    values: list[Any] = []
    filters = ["i.item_status = 'active'"]
    if item_type:
        filters.append("i.item_type = ?")
        values.append(item_type)
    if privacy:
        filters.append("i.privacy_level = ?")
        values.append(privacy)
    if source_name:
        filters.append("i.source_name = ?")
        values.append(source_name)
    sql = f"""
        SELECT i.*, t.body_preview, t.text_policy, t.word_count
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.item_id
        LIMIT ?
    """
    values.append(limit)
    with db_connect() as conn:
        rows = [_item_api_row(conn, dict(row)) for row in conn.execute(sql, values)]
        return {
            **_node_meta(conn, payload_row(conn, "suite_data_gate")),
            "schema_version": "suite-items-v1",
            "filters": {"item_type": item_type, "privacy": privacy, "source_name": source_name},
            "count": len(rows),
            "items": rows,
            "freshness": aggregate_freshness(conn),
        }


def item_search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    query = (params.get("q") or [""])[0].strip()
    item_type = (params.get("item_type") or [""])[0].strip()
    limit = max(1, min(_int_param(params, "limit", 25), 100))
    with db_connect() as conn:
        rows = _item_search_rows(conn, query, item_type=item_type, limit=limit)
        return {
            **_node_meta(conn, payload_row(conn, "suite_data_gate")),
            "schema_version": "suite-item-search-v1",
            "query": query,
            "filters": {"item_type": item_type},
            "count": len(rows),
            "results": [_item_api_row(conn, row, query=query) for row in rows],
            "freshness": aggregate_freshness(conn),
        }


def _item_search_rows(conn: sqlite3.Connection, query: str, *, item_type: str, limit: int) -> list[dict[str, Any]]:
    filters = ["i.item_status = 'active'"]
    values: list[Any] = []
    if item_type:
        filters.append("i.item_type = ?")
        values.append(item_type)
    if query:
        terms = _search_terms(query)
        if not terms:
            return []
        for term in terms:
            filters.append("(i.item_title LIKE ? OR i.item_summary LIKE ? OR t.search_text LIKE ?)")
            needle = f"%{term}%"
            values.extend([needle, needle, needle])
    sql = f"""
        SELECT i.*, t.body_preview, t.text_policy, t.word_count, 0.0 AS rank
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.item_id
        LIMIT ?
    """
    return [dict(row) for row in conn.execute(sql, (*values, limit))]


def _item_api_row(conn: sqlite3.Connection, row: dict[str, Any], *, query: str = "") -> dict[str, Any]:
    item_id = str(row["item_id"])
    links = [
        {
            "link_kind": link["link_kind"],
            "label": link["label"],
            "target": link["target"],
            "is_openable": bool(link["is_openable"]),
            "is_private": bool(link["is_private"]),
        }
        for link in conn.execute(
            "SELECT link_kind,label,target,is_openable,is_private FROM item_links WHERE item_id = ? ORDER BY link_kind,target",
            (item_id,),
        )
    ]
    tags = [
        {"tag_key": tag["tag_key"], "tag_value": tag["tag_value"], "source_name": tag["source_name"]}
        for tag in conn.execute(
            "SELECT tag_key,tag_value,source_name FROM item_tags WHERE item_id = ? ORDER BY tag_key,tag_value",
            (item_id,),
        )
    ]
    checks = {
        check["check_name"]: {"state": check["check_state"], "note": check["check_note"], "checked_at": check["checked_at"]}
        for check in conn.execute(
            "SELECT check_name,check_state,check_note,checked_at FROM item_checks WHERE item_id = ? ORDER BY check_name",
            (item_id,),
        )
    }
    exports = {
        export["target_name"]: {"state": export["export_state"], "reason": export["export_reason"], "exported_at": export["exported_at"]}
        for export in conn.execute(
            "SELECT target_name,export_state,export_reason,exported_at FROM item_exports WHERE item_id = ? ORDER BY target_name",
            (item_id,),
        )
    }
    return {
        "item_id": item_id,
        "item_type": row["item_type"],
        "item_title": row["item_title"],
        "item_summary": row["item_summary"],
        "item_status": row["item_status"],
        "source_name": row["source_name"],
        "source_table": row["source_table"],
        "source_id": row["source_id"],
        "source_path": row["source_path"],
        "happened_at": row["happened_at"],
        "captured_at": row["captured_at"],
        "privacy_level": row["privacy_level"],
        "body_preview": row.get("body_preview") or "",
        "text_policy": row.get("text_policy") or "",
        "word_count": int(row.get("word_count") or 0),
        "links": links,
        "tags": tags,
        "checks": checks,
        "exports": exports,
        "snippet": _plain_snippet(" ".join(str(row.get(key) or "") for key in ("item_title", "item_summary", "body_preview")), query),
        "rank": float(row.get("rank") or 0.0),
    }


def searchability_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    params = params or {}
    root = (params.get("root") or [""])[0].strip()
    with db_connect() as conn:
        audits = []
        for item in lanes(conn):
            root_key = item["root_key"]
            lane_key = item["lane_key"]
            if root and root_key != root:
                continue
            if root_key not in SEARCH_ROOTS:
                continue
            fits = _lane_fit(root_key, lane_key)
            indexed_records = conn.execute(
                """
                SELECT COUNT(*)
                FROM items i
                WHERE i.item_status = 'active'
                  AND (
                    (? = 'palimpsest' AND i.item_type IN ('tweet','meeting','agent_session','timeline_day','readiness_note'))
                    OR (? = 'agent_ops' AND i.item_type = 'agentops_note')
                  )
                """,
                (root_key, root_key),
            ).fetchone()[0]
            audits.append(
                {
                    "root_key": root_key,
                    "lane_key": lane_key,
                    "label": item["label"],
                    "state": item["state"],
                    "exposure_state": item["exposure_state"],
                    "indexed_records": int(indexed_records or 0),
                    "searchable_fields": ["item_title", "item_summary", "item_text", "tags"],
                    "held_fields": _default_held_fields(root_key, lane_key),
                    "media_refs": 0,
                    "calendar_fit": fits["calendar_fit"],
                    "newspaper_fit": fits["newspaper_fit"],
                    "rag_fit": fits["rag_fit"],
                    "freshness": item["freshness"],
                    "tests_status": "canonical_item_projection",
                    "notes": fits["notes"],
                }
            )
        counts = {
            "audited_lanes": len(audits),
            "indexed_records": sum(item["indexed_records"] for item in audits),
            "media_refs": sum(item["media_refs"] for item in audits),
        }
        return {
            **_node_meta(conn, payload_row(conn, "suite_data_gate")),
            "schema_version": "suite-searchability-v1",
            "counts": counts,
            "audits": audits,
            "deferred_items": [
                {
                    "root_key": "palimpsest",
                    "lane_key": "forms",
                    "label": "Palimpsest Forms",
                    "status": "deferred_note_only",
                    "note": "Future table-item candidate; not added to suite-data-gate.json in this implementation.",
                }
            ],
            "freshness": aggregate_freshness(conn),
        }


def newspaper_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = max(1, min(_int_param(params, "limit", 10), 50))
    with db_connect() as conn:
        row = payload_row(conn, "suite_data_gate")
        x_sections = _categorized_x_newspaper_sections(conn, limit)
        sections = [
            x_sections["finance"],
            x_sections["sports"],
            x_sections["global_news"],
            {
                "key": "meetings",
                "title": "Meetings / What Was Discussed",
                "cards": [_newspaper_card(item) for item in _latest_search_docs(conn, "palimpsest", "meeting_transcriber", limit)],
            },
            {
                "key": "stats_maps",
                "title": "Stats / Maps",
                "cards": (
                    [_newspaper_card(item) for item in _latest_search_docs(conn, "palimpsest", "dated_timeline", max(2, limit // 2))]
                    + [_newspaper_card(item) for item in _latest_search_docs(conn, "palimpsest", "project_tree", max(2, limit // 2))]
                    + _ai_usage_newspaper_cards(conn, max(2, limit // 2))
                )[:limit],
            },
            {
                "key": "agent_ops",
                "title": "Agent Ops",
                "cards": [_newspaper_card(item) for item in _latest_search_docs(conn, "agent_ops", "", limit)],
            },
        ]
        return {
            **_node_meta(conn, row),
            "schema_version": "suite-private-newspaper-v1",
            "edition_title": "Palimpsest Daily",
            "edition_date": _newspaper_edition_date(sections),
            "privacy": "private_metadata_only",
            "sections": sections,
            "freshness": aggregate_freshness(conn),
        }


def _categorized_x_newspaper_sections(conn: sqlite3.Connection, limit: int) -> dict[str, dict[str, Any]]:
    sections = {
        "finance": {"key": "finance", "title": "Finance", "cards": []},
        "sports": {"key": "sports", "title": "Sports", "cards": []},
        "global_news": {"key": "global_news", "title": "Global News", "cards": []},
    }
    docs = _latest_search_docs(conn, "palimpsest", "x_scraper", max(limit * 8, 80))
    for doc in docs:
        card = _newspaper_card(doc)
        category = _tweet_category(" ".join(str(card.get(key) or "") for key in ("title", "summary", "article_text")))
        if category in sections and len(sections[category]["cards"]) < limit:
            sections[category]["cards"].append(card)
    return sections


def _tweet_category(text: str) -> str:
    lowered = text.lower()
    finance = {
        "market", "stock", "stocks", "nifty", "sensex", "bank", "banks", "fed", "inflation", "economy",
        "earnings", "revenue", "profit", "loss", "crypto", "bitcoin", "ethereum", "rupee", "dollar",
        "finance", "financial", "trading", "invest", "investment", "fund", "ipo",
    }
    sports = {
        "cricket", "football", "soccer", "tennis", "ipl", "fifa", "nba", "match", "score", "goal",
        "wicket", "batting", "bowling", "player", "league", "tournament", "olympic",
    }
    global_news = {
        "election", "government", "minister", "president", "parliament", "policy", "court", "war",
        "ukraine", "russia", "israel", "gaza", "iran", "china", "pakistan", "india", "us ", "usa",
        "breaking", "news", "global", "world", "trump", "biden", "modi", "congress",
    }

    def score(words: set[str]) -> int:
        return sum(1 for word in words if re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", lowered))

    scores = {"finance": score(finance), "sports": score(sports), "global_news": score(global_news)}
    best = max(scores, key=scores.get)
    if best == "sports" and scores[best] < 2:
        return "global_news"
    return best if scores[best] else "global_news"


def _newspaper_edition_date(sections: list[dict[str, Any]]) -> str:
    dates = sorted(
        str(card.get("date") or "")
        for section in sections
        for card in (section.get("cards") or [])
        if card.get("date")
    )
    return dates[-1] if dates else date.today().isoformat()


def _search_rows(
    conn: sqlite3.Connection,
    query: str,
    *,
    root: str,
    lane_key: str,
    stream: str,
    kind: str,
    start: date | None,
    end: date | None,
    limit: int,
) -> list[dict[str, Any]]:
    filters = ["i.item_status = 'active'"]
    values: list[Any] = []
    if root:
        root_sql = _root_filter_sql(root)
        filters.append(root_sql)
        if "?" in root_sql:
            values.append(root)
    if lane_key:
        lane_sql = _lane_filter_sql(lane_key)
        filters.append(lane_sql)
        if "?" in lane_sql:
            values.append(lane_key)
    if stream:
        stream_sql = _stream_filter_sql(stream)
        filters.append(stream_sql)
        if "?" in stream_sql:
            values.append(stream)
    if kind:
        filters.append("i.item_type = ?")
        values.append(kind)
    if start:
        filters.append("substr(i.happened_at, 1, 10) >= ?")
        values.append(start.isoformat())
    if end:
        filters.append("substr(i.happened_at, 1, 10) <= ?")
        values.append(end.isoformat())
    if query:
        terms = _search_terms(query)
        if not terms:
            return []
        for term in terms:
            filters.append("(i.item_title LIKE ? OR i.item_summary LIKE ? OR t.search_text LIKE ?)")
            needle = f"%{term}%"
            values.extend([needle, needle, needle])
    sql = f"""
        SELECT i.*, t.body_preview, t.search_text, t.text_policy, t.word_count, 0.0 AS rank
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.item_id
        LIMIT ?
    """
    return [_search_doc_row_from_item(conn, dict(row)) for row in conn.execute(sql, (*values, limit))]


def _root_filter_sql(root: str) -> str:
    if root == "palimpsest":
        return "i.item_type IN ('tweet','meeting','agent_session','timeline_day','readiness_note')"
    if root == "agent_ops":
        return "i.item_type = 'agentops_note'"
    if root == "switchboard":
        return "i.item_type = 'task'"
    return "i.source_name = ?"


def _lane_filter_sql(lane_key: str) -> str:
    if lane_key == "x_scraper":
        return "i.item_type = 'tweet'"
    if lane_key == "meeting_transcriber":
        return "i.item_type = 'meeting'"
    if lane_key == "ai_chat_ingest":
        return "i.item_type = 'agent_session'"
    if lane_key == "dated_timeline":
        return "i.item_type = 'timeline_day'"
    if lane_key == "task_ledger":
        return "i.item_type = 'task'"
    return "EXISTS (SELECT 1 FROM item_tags tg WHERE tg.item_id = i.item_id AND tg.tag_value = ?)"


def _stream_filter_sql(stream: str) -> str:
    return {
        "x": "i.item_type = 'tweet'",
        "meeting": "i.item_type = 'meeting'",
        "ai_chat": "i.item_type = 'agent_session'",
        "task": "i.item_type = 'task'",
    }.get(stream, "i.item_type = ?")


def _search_doc_row_from_item(conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    root_key, lane_key, stream, kind = _item_projection_keys(str(row["item_type"]))
    tags = [
        tag["tag_value"]
        for tag in conn.execute(
            "SELECT tag_value FROM item_tags WHERE item_id = ? AND tag_key IN ('tag','service_id','project_root') ORDER BY tag_value",
            (row["item_id"],),
        )
    ]
    links = {
        link["link_kind"]: link["target"]
        for link in conn.execute(
            "SELECT link_kind,target FROM item_links WHERE item_id = ? ORDER BY link_kind",
            (row["item_id"],),
        )
    }
    checks = {
        check["check_name"]: check["check_state"]
        for check in conn.execute("SELECT check_name,check_state FROM item_checks WHERE item_id = ?", (row["item_id"],))
    }
    happened = str(row.get("happened_at") or "")
    return {
        "item_id": row["item_id"],
        "doc_id": row["item_id"],
        "root_key": root_key,
        "lane_key": lane_key,
        "kind": kind,
        "stream": stream,
        "event_date": happened[:10] if happened else "",
        "event_at": happened,
        "title": row["item_title"],
        "summary": row["item_summary"] or row.get("body_preview") or "",
        "status": row["item_status"],
        "source_ref": row["source_name"],
        "source_path": row["source_path"],
        "source_record_id": row["source_id"],
        "open_target": links.get("open_target") or links.get("source") or "",
        "external_url": links.get("external_url") or "",
        "media_refs_json": "[]",
        "searchable_fields_json": json.dumps(["item_title", "item_summary", "item_text", "tags"], sort_keys=True),
        "held_fields_json": json.dumps(_held_fields_for_item_type(str(row["item_type"])), sort_keys=True),
        "tags_json": json.dumps(tags, sort_keys=True),
        "metadata_json": json.dumps({"checks": checks, "privacy_level": row["privacy_level"]}, sort_keys=True),
        "rank": float(row.get("rank") or 0.0),
    }


def _item_projection_keys(item_type: str) -> tuple[str, str, str, str]:
    return {
        "tweet": ("palimpsest", "x_scraper", "x", "x_activity"),
        "meeting": ("palimpsest", "meeting_transcriber", "meeting", "meeting_activity"),
        "agent_session": ("palimpsest", "ai_chat_ingest", "ai_chat", "ai_chat_activity"),
        "timeline_day": ("palimpsest", "dated_timeline", "timeline", "calendar_day"),
        "task": ("switchboard", "task_ledger", "task", "task"),
        "readiness_note": ("palimpsest", "lineage_privacy_health", "", "readiness_note"),
        "agentops_note": ("agent_ops", "", "", "agentops_note"),
    }.get(item_type, ("palimpsest", "", "", item_type or "item"))


def _held_fields_for_item_type(item_type: str) -> list[str]:
    return {
        "tweet": _default_held_fields("palimpsest", "x_scraper"),
        "meeting": _default_held_fields("palimpsest", "meeting_transcriber"),
        "agent_session": _default_held_fields("palimpsest", "ai_chat_ingest"),
        "agentops_note": _default_held_fields("agent_ops", ""),
        "task": ["raw_task_payloads", "private_notes"],
    }.get(item_type, ["raw_payloads"])


def _search_terms(query: str) -> list[str]:
    return [term.lower() for term in re.findall(r"[A-Za-z0-9_]+", query) if term.strip()]


def _fts_query(terms: list[str], *, require_all: bool) -> str:
    operator = " AND " if require_all else " OR "
    return operator.join(f"{term}*" for term in terms)


def _search_result_from_row(row: dict[str, Any], query: str) -> dict[str, Any]:
    return {
        "item_id": row.get("item_id") or _canonical_item_id_from_search_doc(row),
        "doc_id": row["doc_id"],
        "root_key": row["root_key"],
        "lane_key": row["lane_key"],
        "kind": row["kind"],
        "stream": row["stream"],
        "event_date": row["event_date"],
        "event_at": row["event_at"],
        "title": row["title"],
        "summary": row["summary"],
        "snippet": _plain_snippet(" ".join(str(row.get(key) or "") for key in ("title", "summary", "status", "source_ref", "source_path")), query),
        "status": row["status"],
        "source_ref": row["source_ref"],
        "source_path": row["source_path"],
        "source_record_id": row["source_record_id"],
        "open_target": row["open_target"],
        "external_url": row["external_url"],
        "media_refs": _json_payload(row["media_refs_json"], []),
        "searchable_fields": _json_payload(row["searchable_fields_json"], []),
        "held_fields": _json_payload(row["held_fields_json"], []),
        "tags": _json_payload(row["tags_json"], []),
        "metadata": _json_payload(row["metadata_json"], {}),
        "rank": float(row.get("rank") or 0.0),
    }


def _plain_snippet(text: str, query: str, window: int = 90) -> str:
    compact = " ".join(text.split())
    if not compact:
        return ""
    terms = _search_terms(query)
    lowered = compact.lower()
    positions = [lowered.find(term) for term in terms if lowered.find(term) >= 0]
    if not positions:
        return compact[: window * 2]
    start = max(0, min(positions) - window)
    end = min(len(compact), min(positions) + window)
    prefix = "..." if start else ""
    suffix = "..." if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"


def _latest_search_docs(conn: sqlite3.Connection, root_key: str, lane_key: str, limit: int) -> list[dict[str, Any]]:
    filters = ["i.item_status = 'active'"]
    values: list[Any] = []
    if root_key:
        root_sql = _root_filter_sql(root_key)
        filters.append(root_sql)
        if "?" in root_sql:
            values.append(root_key)
    if lane_key:
        lane_sql = _lane_filter_sql(lane_key)
        filters.append(lane_sql)
        if "?" in lane_sql:
            values.append(lane_key)
    sql = f"""
        SELECT i.*, t.body_preview, t.search_text, t.text_policy, t.word_count, 0.0 AS rank
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.item_id
        LIMIT ?
    """
    values.append(limit)
    return [_search_doc_row_from_item(conn, dict(row)) for row in conn.execute(sql, values)]


def _newspaper_card(row: dict[str, Any]) -> dict[str, Any]:
    article_text = _newspaper_article_text(row)
    title = _newspaper_card_title(row, article_text)
    body_preview = _plain_snippet(article_text or str(row.get("summary") or ""), "", 260)
    return {
        "item_id": row.get("item_id") or _canonical_item_id_from_search_doc(row),
        "doc_id": row["doc_id"],
        "lane_key": row["lane_key"],
        "kind": row["kind"],
        "date": row["event_date"],
        "title": title,
        "summary": _newspaper_card_summary(row, article_text),
        "body_preview": body_preview,
        "status": row["status"],
        "source_ref": row["source_ref"],
        "source_label": _newspaper_source_label(row),
        "open_target": row["open_target"],
        "external_url": row["external_url"],
        "media_refs": _json_payload(row["media_refs_json"], []),
        "article_text": article_text,
        "privacy": "private",
        "annotation_state": _newspaper_annotation_state(row, article_text),
        "rating": _newspaper_rating(row, article_text),
    }


def _newspaper_source_label(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper":
        return "X private source"
    if root_key == "palimpsest" and lane_key == "meeting_transcriber":
        return "Meeting extractor"
    if root_key == "agent_ops":
        return "Agent Ops"
    return str(row.get("source_ref") or lane_key or root_key or "Suite")


def _newspaper_card_title(row: dict[str, Any], article_text: str) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper" and article_text:
        first = _plain_snippet(article_text, "", 70)
        return first or str(row.get("title") or "X post")
    if root_key == "agent_ops":
        return _agent_ops_plain_title(row)
    return str(row.get("title") or "Untitled")


def _newspaper_card_summary(row: dict[str, Any], article_text: str) -> str:
    if str(row.get("root_key") or "") == "agent_ops":
        return _agent_ops_plain_summary(row)
    if article_text:
        return _plain_snippet(article_text, "", 190)
    return str(row.get("summary") or "")


def _newspaper_annotation_state(row: dict[str, Any], article_text: str) -> str:
    lane_key = str(row.get("lane_key") or "")
    if lane_key in {"x_scraper", "meeting_transcriber"} and article_text:
        return "content_extracted_unrated"
    if lane_key in {"dated_timeline", "project_tree", "ai_chat_ingest"}:
        return "stats_generated_unrated"
    if str(row.get("root_key") or "") == "agent_ops":
        return "plain_language_generated_unrated"
    return "indexed_unrated"


def _newspaper_rating(row: dict[str, Any], article_text: str) -> dict[str, Any]:
    score = 0
    reasons = []
    if article_text:
        score += 2
        reasons.append("has_readable_content")
    if len(article_text.split()) >= 20:
        score += 1
        reasons.append("enough_text_for_card")
    if row.get("event_date"):
        score += 1
        reasons.append("dated")
    if row.get("open_target") or row.get("external_url"):
        score += 1
        reasons.append("open_target")
    return {
        "score": min(score, 5),
        "scale": 5,
        "state": "unrated_auto",
        "reasons": reasons,
    }


def _newspaper_article_text(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper":
        text = _x_post_text(str(row.get("source_record_id") or ""), str(row.get("external_url") or row.get("open_target") or ""))
        if text:
            return _clean_x_post_text(text)
    if root_key == "palimpsest" and lane_key == "meeting_transcriber":
        text = _meeting_newspaper_text(
            str(row.get("source_record_id") or ""),
            str(row.get("source_path") or ""),
        )
        if text:
            return text
    return str(row.get("summary") or "")


def _clean_x_post_text(text: str) -> str:
    lines = [line.strip() for line in text.splitlines()]
    cleaned: list[str] = []
    skip_next_name = False
    for line in lines:
        if not line:
            continue
        low = line.lower()
        if low in {"you reposted", "quote", "show more"}:
            skip_next_name = low == "you reposted"
            continue
        if skip_next_name:
            skip_next_name = False
            continue
        if line.startswith("@") or line == "-" or line == "·":
            continue
        if re.fullmatch(r"(?:\d+(?:\.\d+)?[KMB]?|[0-9,]+)", line, flags=re.IGNORECASE):
            continue
        if re.fullmatch(r"(?:\d+h|\d+d|may \d+|jun \d+|\d{1,2}:\d{2})", line, flags=re.IGNORECASE):
            continue
        if line.startswith("From "):
            continue
        cleaned.append(line)
    compact = " ".join(cleaned)
    compact = re.sub(r"\s+", " ", compact).strip()
    return compact or " ".join(line for line in lines if line)


def _agent_ops_plain_title(row: dict[str, Any]) -> str:
    lane = str(row.get("lane_key") or "").replace("_", " ")
    kind = str(row.get("kind") or "").replace("_", " ")
    summary = str(row.get("summary") or "")
    if summary:
        return _plain_snippet(summary, "", 75)
    return f"Agent Ops {lane or kind}".strip()


def _agent_ops_plain_summary(row: dict[str, Any]) -> str:
    metadata = _json_payload(row.get("metadata_json") or "{}", {})
    parts = []
    status = str(row.get("status") or "")
    if status:
        parts.append(f"Status: {status}.")
    summary = str(row.get("summary") or "")
    if summary:
        parts.append(summary)
    targets = metadata.get("targets") if isinstance(metadata, dict) else None
    if targets:
        parts.append("Touches: " + ", ".join(str(item) for item in targets[:4]) + ".")
    approval = metadata.get("approval_status") if isinstance(metadata, dict) else ""
    if approval:
        parts.append(f"Approval: {approval}.")
    return _plain_snippet(" ".join(parts), "", 190)


def _x_post_text(status_id: str, post_url: str = "") -> str:
    if not TWIT_DB.exists() or (not status_id and not post_url):
        return ""
    clauses = []
    values: list[str] = []
    if status_id:
        clauses.append("p.status_id = ?")
        values.append(status_id)
    if post_url:
        clauses.append("p.post_url = ?")
        values.append(post_url)
    sql = f"""
        SELECT pv.text
        FROM posts p
        JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
        WHERE {' OR '.join(clauses)}
        LIMIT 1
    """
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            row = x_conn.execute(sql, values).fetchone()
    except sqlite3.Error:
        return ""
    return str(row[0] or "").strip() if row else ""


def _meeting_newspaper_text(meeting_id: str, source_path: str = "") -> str:
    meeting_dir = MEETING_EXTRACTOR_ROOT / "library" / meeting_id if meeting_id else Path("")
    manifest_path = Path(source_path) if source_path else meeting_dir / "manifest.json"
    manifest = load_json(manifest_path, {}) if manifest_path.exists() else {}
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    breakdown_path = Path(str(artifacts.get("meeting_breakdown_md") or meeting_dir / "meeting_breakdown_mlx.md"))
    transcript_path = Path(str(artifacts.get("transcript_text") or meeting_dir / "transcripts_whisper" / f"{meeting_id}.audio.txt"))
    breakdown = _read_text_limited(breakdown_path, 6000)
    if breakdown:
        return _meeting_breakdown_summary(breakdown)
    transcript = _read_text_limited(transcript_path, 2500)
    return _plain_snippet(transcript, "", 900)


def _meeting_breakdown_summary(text: str) -> str:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("Generated from") or line.startswith("Screenshots are"):
            continue
        if line.startswith("- Source:") or "Screenshot:" in line:
            continue
        line = re.sub(r"`/Users/[^`]+`", "", line)
        line = re.sub(r"^(\d{2}:\d{2}:\d{2})(?:\s+to\s+\d{2}:\d{2}:\d{2})?\s*(?:\[[^\]]+\])?:?", r"At \1,", line)
        line = re.sub(r"\s+", " ", line).strip(" -")
        if line:
            lines.append(line)
        if len(" ".join(lines)) > 1700:
            break
    return " ".join(lines)[:1800].strip()


def _ai_usage_newspaper_cards(conn: sqlite3.Connection, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT substr(happened_at, 1, 10) AS event_date, COUNT(*) AS rows
        FROM items
        WHERE item_type = 'agent_session'
        GROUP BY substr(happened_at, 1, 10)
        ORDER BY event_date DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [
        {
            "doc_id": f"ai-usage:{row['event_date']}",
            "lane_key": "ai_chat_ingest",
            "kind": "ai_usage_day",
            "date": row["event_date"],
            "title": f"AI usage on {row['event_date']}",
            "summary": f"{int(row['rows'] or 0):,} canonical agent sessions",
            "status": "private metadata only",
            "source_ref": "items",
            "open_target": "",
            "external_url": "",
            "media_refs": [],
        }
        for row in rows
    ]


def palimpsest_code_lines(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(SUM(code_lines), 0) FROM code_metrics WHERE product = 'palimpsest'").fetchone()
    return int(row[0] or 0) if row else 0


def meeting_activities_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    activities_by_id: dict[str, dict[str, Any]] = {}
    records = (payload_row(conn, "meetings")["payload"] or {"records": []}).get("records", [])
    for record in records:
        meeting_id = str(record.get("meeting_id") or "")
        try:
            event_date = date.fromisoformat(meeting_id[:10])
        except ValueError:
            continue
        artifact_summary = record.get("artifact_summary", {}) or {}
        artifact_count = int(artifact_summary.get("artifact_count") or 0)
        local_manifest = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"
        source_path = str(local_manifest) if local_manifest.exists() else ""
        activities_by_id[meeting_id] = {
            "date": event_date.isoformat(),
            "event_at": event_date.isoformat(),
            "stream": "meeting",
            "title": _clean_title(meeting_id[11:]),
            "detail": "transcript ready" if artifact_count else "metadata only",
            "status": str(record.get("status", "")).replace("_", " "),
            "source_ref": "palimpsest_meeting_history",
            "source_path": source_path,
            "source_record_id": meeting_id,
            "open_target": source_path,
            "collected_at": str(record.get("generated_at") or ""),
        }

    live_index = load_json(MEETING_INDEX_PATH, {"meetings": []})
    live_meetings = live_index.get("meetings", []) if isinstance(live_index, dict) else []
    if live_meetings:
        for record in live_meetings:
            meeting_id = str(record.get("meeting_id") or "")
            try:
                event_date = date.fromisoformat(meeting_id[:10])
            except ValueError:
                continue
            manifest_path = str(record.get("manifest") or "")
            manifest = load_json(Path(manifest_path), {}) if manifest_path else {}
            artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
            counts = (manifest.get("counts") or manifest.get("manifest_summary", {}).get("counts") or {}) if isinstance(manifest, dict) else {}
            transcript_chars = int(counts.get("transcript_chars") or 0)
            if not transcript_chars and isinstance(artifacts, dict):
                transcript_chars = len(_read_text_limited(Path(str(artifacts.get("transcript_text") or "")), 10_000_000))
            source = manifest.get("source") or {} if isinstance(manifest, dict) else {}
            raw_archived = bool(source.get("raw_archived")) if isinstance(source, dict) else False
            artifact_status = meeting_artifact_status(artifacts if isinstance(artifacts, dict) else {})
            compressed_proxy = str((artifacts or {}).get("compressed_proxy") or "") if isinstance(artifacts, dict) else ""
            selected_screenshots = int((artifacts or {}).get("selected_screenshots") or counts.get("screenshots") or 0) if isinstance(artifacts, dict) else 0
            frame_count = int((artifacts or {}).get("bucket_count") or counts.get("frames_10s") or 0) if isinstance(artifacts, dict) else 0
            status = "transcript ready"
            if raw_archived:
                status += " · raw archived"
            if not artifact_status.get("ok"):
                status += " · missing artifacts"
            detail_bits = []
            if compressed_proxy:
                proxy_size = _path_size(compressed_proxy)
                detail_bits.append(f"video {_human_size(proxy_size)}" if proxy_size else "video path")
            if transcript_chars:
                detail_bits.append(f"transcript {transcript_chars:,} chars")
            if selected_screenshots:
                detail_bits.append(f"{selected_screenshots:,} screenshots")
            if frame_count:
                detail_bits.append(f"{frame_count:,} frames")
            activities_by_id[meeting_id] = {
                "date": event_date.isoformat(),
                "event_at": str(record.get("updated_at_utc") or event_date.isoformat()),
                "stream": "meeting",
                "title": _clean_title(meeting_id[11:]),
                "detail": " · ".join(detail_bits) if detail_bits else ("transcript ready" if transcript_chars else "transcript available"),
                "status": status,
                "source_ref": "meetings",
                "source_path": manifest_path,
                "source_record_id": meeting_id,
                "open_target": compressed_proxy or manifest_path,
                "collected_at": str(record.get("updated_at_utc") or ""),
            }
    return sorted(activities_by_id.values(), key=lambda item: item["date"])


def _activity_rows_from_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    rows.extend(meeting_activities_from_db(conn))
    rows.extend(x_activities_from_db())
    rows.extend(ai_chat_activities_from_private_records())
    normalized = []
    for row in rows:
        if not row.get("date"):
            continue
        token_fields = token_sanity_fields(row)
        normalized.append(
            {
                "date": str(row.get("date") or ""),
                "event_at": str(row.get("event_at") or row.get("date") or ""),
                "stream": str(row.get("stream") or "unknown"),
                "title": str(row.get("title") or "untitled")[:160],
                "detail": str(row.get("detail") or "")[:240],
                "status": str(row.get("status") or "")[:120],
                "source_ref": str(row.get("source_ref") or row.get("stream") or "unknown")[:160],
                "source_path": str(row.get("source_path") or "")[:500],
                "source_record_id": str(row.get("source_record_id") or "")[:240],
                "open_target": str(row.get("open_target") or row.get("external_url") or row.get("source_path") or "")[:500],
                "external_url": str(row.get("external_url") or "")[:500],
                "collected_at": str(row.get("collected_at") or "")[:80],
                "tags_json": json.dumps(sorted(set(row.get("tags") or []))),
                "token_count": int(row.get("token_count") or 0),
                "input_token_count": int(row.get("input_token_count") or 0),
                "output_token_count": int(row.get("output_token_count") or 0),
                "tool_token_count": int(row.get("tool_token_count") or 0),
                "thinking_token_count": int(row.get("thinking_token_count") or 0),
                "other_token_count": int(row.get("other_token_count") or 0),
                "word_count": int(row.get("word_count") or 0),
                "model": str(row.get("model") or "")[:160],
                "message_count": int(row.get("message_count") or 0),
                "is_archived": 1 if row.get("is_archived") else 0,
                "token_source": str(row.get("token_source") or "")[:120],
                "source_type": str(row.get("source_type") or row.get("stream") or "")[:120],
                "record_kind": str(row.get("record_kind") or "")[:80],
                "role": str(row.get("role") or "")[:80],
                "model_source": str(row.get("model_source") or "")[:120],
                "thread_key": str(row.get("thread_key") or "")[:160],
                "agent_kind": str(row.get("agent_kind") or "main")[:40],
                "agent_nickname": str(row.get("agent_nickname") or "")[:120],
                "parent_thread_id": str(row.get("parent_thread_id") or "")[:160],
                "input_messages": int(row.get("input_messages") or 0),
                "output_messages": int(row.get("output_messages") or 0),
                **token_fields,
            }
        )
    return normalized


def all_palimpsest_activities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    rows = conn.execute(
        """
        SELECT i.*, t.body_preview, t.word_count
        FROM items i
        LEFT JOIN item_text t ON t.item_id = i.item_id
        WHERE i.item_type IN ('tweet','meeting','agent_session','timeline_day')
          AND i.item_status = 'active'
        ORDER BY i.happened_at
        """
    ).fetchall()
    for row in rows:
        item = dict(row)
        root_key, lane_key, stream, kind = _item_projection_keys(str(item["item_type"]))
        tags = [
            tag["tag_value"]
            for tag in conn.execute("SELECT tag_value FROM item_tags WHERE item_id = ? ORDER BY tag_key,tag_value", (item["item_id"],))
        ]
        links = {
            link["link_kind"]: link["target"]
            for link in conn.execute("SELECT link_kind,target FROM item_links WHERE item_id = ?", (item["item_id"],))
        }
        happened = str(item.get("happened_at") or "")
        activity = {
            "date": happened[:10] if happened else "",
            "stream": stream,
            "title": item["item_title"],
            "detail": item["item_summary"] or item.get("body_preview") or "",
            "status": item["item_status"],
            "source_ref": item["source_name"],
            "event_at": happened,
            "source_path": item["source_path"],
            "source_record_id": item["source_id"],
            "open_target": links.get("open_target") or links.get("source") or "",
            "external_url": links.get("external_url") or "",
            "collected_at": item.get("captured_at") or "",
            "tags": tags,
            "token_count": _int_item_tag(conn, item["item_id"], "token_count"),
            "input_token_count": 0,
            "output_token_count": 0,
            "tool_token_count": 0,
            "thinking_token_count": 0,
            "other_token_count": 0,
            "word_count": int(item.get("word_count") or 0),
            "model": _str_item_tag(conn, item["item_id"], "model"),
            "message_count": _int_item_tag(conn, item["item_id"], "message_count"),
            "is_archived": False,
            "token_source": "",
            "source_type": item["item_type"],
            "record_kind": kind,
            "role": "",
            "model_source": "",
            "thread_key": _str_item_tag(conn, item["item_id"], "thread_key"),
            "agent_kind": _str_item_tag(conn, item["item_id"], "agent_kind") or "main",
            "agent_nickname": _str_item_tag(conn, item["item_id"], "agent_nickname"),
            "parent_thread_id": _str_item_tag(conn, item["item_id"], "parent_thread_id"),
            "input_messages": 0,
            "output_messages": 0,
        }
        activity.update(token_sanity_fields(activity))
        out.append(activity)
    return out


def _str_item_tag(conn: sqlite3.Connection, item_id: str, tag_key: str) -> str:
    row = conn.execute("SELECT tag_value FROM item_tags WHERE item_id = ? AND tag_key = ? LIMIT 1", (item_id, tag_key)).fetchone()
    return str(row[0] or "") if row else ""


def _int_item_tag(conn: sqlite3.Connection, item_id: str, tag_key: str) -> int:
    try:
        return int(_str_item_tag(conn, item_id, tag_key) or 0)
    except ValueError:
        return 0


def token_sanity_fields(row: dict[str, Any]) -> dict[str, Any]:
    input_tokens = int(row.get("input_token_count") or 0)
    output_tokens = int(row.get("output_token_count") or 0)
    tool_tokens = int(row.get("tool_token_count") or 0)
    thinking_tokens = int(row.get("thinking_token_count") or 0)
    other_tokens = int(row.get("other_token_count") or 0)
    provider_total = int(row.get("token_count") or 0)
    component_total = input_tokens + output_tokens + tool_tokens
    balance = provider_total - component_total
    if provider_total == 0 and component_total == 0:
        status = "unavailable"
    elif balance == 0:
        status = "reconciled"
    elif balance > 0:
        status = "provider_total_has_unclassified_tokens"
    else:
        status = "components_exceed_provider_total"
    return {
        "component_token_count": component_total,
        "token_balance": balance,
        "token_sanity": status,
    }


def x_activities_from_db(limit: int | None = None) -> list[dict[str, Any]]:
    if not TWIT_DB.exists():
        return []
    sql = """
        SELECT p.status_id, p.post_url, p.author_handle, p.latest_post_timestamp, p.first_seen_at,
               p.nsfw_candidate, p.tags_json,
               COUNT(c.id) AS comment_count,
               COALESCE(SUM(c.nsfw_candidate), 0) AS comment_nsfw_count,
               COALESCE(LENGTH(pv.text), 0) AS post_chars,
               COALESCE(LENGTH(pv.text) - LENGTH(REPLACE(pv.text, ' ', '')) + 1, 0) AS post_words
        FROM posts p
        LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
        LEFT JOIN comments c ON c.parent_post_id = p.id
        GROUP BY p.id
        ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC
    """
    if limit:
        sql += " LIMIT ?"
    rows: list[sqlite3.Row] = []
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            x_conn.row_factory = sqlite3.Row
            rows = list(x_conn.execute(sql, (limit,) if limit else ()))
    except sqlite3.Error:
        return []
    activities = []
    for row in rows:
        event_at = str(row["latest_post_timestamp"] or row["first_seen_at"] or "")
        event_date = _date_from_iso(event_at)
        if not event_date:
            continue
        nsfw_count = int(row["nsfw_candidate"] or 0) + int(row["comment_nsfw_count"] or 0)
        tags = _json_list(row["tags_json"])
        status_bits = ["local private", "x"]
        if nsfw_count:
            status_bits.append("nsfw candidate")
            tags.append("nsfw")
        activities.append(
            {
                "date": event_date,
                "event_at": event_at,
                "stream": "x",
                "title": f"{row['author_handle'] or 'X'} post",
                "detail": f"{int(row['comment_count'] or 0)} replies",
                "status": " · ".join(status_bits),
                "source_ref": "twitter",
                "source_type": "twitter_post",
                "collected_at": str(row["first_seen_at"] or ""),
                "external_url": str(row["post_url"] or ""),
                "open_target": str(row["post_url"] or ""),
                "source_record_id": str(row["status_id"] or ""),
                "tags": sorted(set(tags)),
                "word_count": 0,
                "token_count": 0,
            }
        )
    return activities


def ai_chat_activities_from_private_records(limit: int | None = None) -> list[dict[str, Any]]:
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            from suite.walls.assistant_usage.api import assistant_activities

            return assistant_activities(index_root=ASSISTANT_USAGE_INDEX_ROOT, limit=limit)
        except Exception:
            pass
    if not ASSISTANT_TIMELINE_RECORDS.exists():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event_date = _date_from_iso(str(row.get("event_at") or ""))
                if not event_date:
                    continue
                source_type = str(row.get("source_type") or row.get("source_id") or "ai_chat")
                source_label = readable_source_type(source_type)
                source_path = str(row.get("source_path") or row.get("lineage", {}).get("raw_source") or "")
                source_record_id = str(row.get("source_record_id") or row.get("record_id") or "")
                private_text = " ".join(str(row.get(key) or "") for key in ("title", "summary"))
                token_count = int(row.get("chat_token_count") or 0)
                input_token_count = int(row.get("input_token_count") or 0)
                output_token_count = int(row.get("output_token_count") or 0)
                tool_token_count = int(row.get("tool_token_count") or 0)
                thinking_token_count = int(row.get("thinking_token_count") or 0)
                other_token_count = int(row.get("other_token_count") or 0)
                words = int(row.get("chat_word_count") or 0)
                model = str(row.get("model") or "")
                message_count = int(row.get("message_count") or 0)
                token_source = str(row.get("token_source") or "missing")
                archived = bool(row.get("is_archived"))
                status_bits = [str(row.get("parser_status") or "parsed")]
                if model:
                    status_bits.append(model)
                if archived:
                    status_bits.append("archived")
                if token_source:
                    status_bits.append(token_source)
                is_usage_event = source_type == "codex_usage_event"
                if is_usage_event:
                    title = f"{source_label} token receipt"
                    detail = "provider token accounting event, not a chat message"
                    record_kind = "token_receipt"
                    role = ""
                elif message_count:
                    title = f"{source_label} private message/event"
                    detail = f"{message_count} private message/event{'s' if message_count != 1 else ''}"
                    record_kind = "message"
                    role = ""
                else:
                    title = f"{source_label} private metadata record"
                    detail = "private assistant metadata record"
                    record_kind = "metadata"
                    role = ""
                rows.append(
                    {
                        "date": event_date,
                        "event_at": str(row.get("event_at") or ""),
                        "stream": "ai_chat",
                        "title": title,
                        "detail": detail,
                        "status": " · ".join(status_bits),
                        "source_ref": "ai_chat",
                        "source_type": source_type,
                        "source_path": source_path,
                        "source_record_id": source_record_id,
                        "open_target": source_path,
                        "collected_at": str(row.get("captured_at") or ""),
                        "tags": classify_sensitive_tags(private_text),
                        "word_count": words,
                        "token_count": token_count,
                        "input_token_count": input_token_count,
                        "output_token_count": output_token_count,
                        "tool_token_count": tool_token_count,
                        "thinking_token_count": thinking_token_count,
                        "other_token_count": other_token_count,
                        "model": model,
                        "message_count": message_count,
                        "is_archived": archived,
                        "token_source": token_source,
                        "record_kind": record_kind,
                        "role": role,
                        "model_source": "legacy_private_timeline" if model else "",
                    }
                )
                if limit and len(rows) >= limit:
                    break
    except OSError:
        return []
    return rows


AI_VISIBLE_SOURCES = {
    "codex_usage_event": "Codex local",
    "codex_session_jsonl": "Codex local",
    "codex_app_support": "Codex local",
    "claude_code_jsonl": "Claude local",
    "claude_desktop_app_support": "Claude local",
    "chatgpt_web_export": "ChatGPT web export",
    "claude_web_export": "Claude web export",
}


def ai_visible_source(source_type: str) -> str:
    return AI_VISIBLE_SOURCES.get(source_type, "Unmapped assistant source")


def ai_period_usage_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    from suite.walls.assistant_usage.api import assistant_usage_for_period

    return assistant_usage_for_period(params=params, index_root=ASSISTANT_USAGE_INDEX_ROOT)


def _assistant_records_for_params(params: dict[str, list[str]]) -> list[dict[str, Any]]:
    if not ASSISTANT_TIMELINE_RECORDS.exists():
        return []
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    exact = _date_param(params, "date")
    year = _int_param(params, "year", 0) if "year" in params else 0
    month = _int_param(params, "month", 0) if "month" in params else 0
    rows: list[dict[str, Any]] = []
    try:
        with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event_date = _date_from_iso(str(row.get("event_at") or ""))
                if not event_date:
                    continue
                day = date.fromisoformat(event_date)
                if exact and day != exact:
                    continue
                if year and day.year != year:
                    continue
                if month and day.month != month:
                    continue
                if start and day < start:
                    continue
                if end and day > end:
                    continue
                rows.append(row)
    except OSError:
        return []
    return rows


def _assistant_raw_row(row: dict[str, Any], cache: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    path = str(row.get("source_path") or row.get("lineage", {}).get("raw_source") or "")
    record_id = str(row.get("source_record_id") or "")
    key = (path, record_id)
    if key in cache:
        return cache[key]
    raw: dict[str, Any] = {}
    source_type = str(row.get("source_type") or "")
    if path and record_id and source_type == "claude_code_jsonl":
        raw = _find_jsonl_row_by_id(Path(path), record_id)
    cache[key] = raw
    return raw


def _find_jsonl_row_by_id(path: Path, record_id: str) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(row.get("uuid") or row.get("id") or "") == record_id:
                    return row
    except OSError:
        return {}
    return {}


def _assistant_record_model(row: dict[str, Any], raw: dict[str, Any]) -> str:
    model = str(row.get("model") or "")
    if model:
        return model
    message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    model = str(raw.get("model") or raw.get("model_slug") or message.get("model") or message.get("model_slug") or "")
    return model or "model not recorded in source"


def _assistant_message_direction(row: dict[str, Any], raw: dict[str, Any]) -> tuple[int, int]:
    source_type = str(row.get("source_type") or "")
    if source_type == "codex_usage_event":
        return 0, 0
    role = ""
    if raw:
        message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
        role = str(message.get("role") or raw.get("type") or raw.get("role") or "")
    if not role:
        summary = str(row.get("display_summary") or "").lower()
        if " user message" in summary:
            role = "user"
        elif " assistant message" in summary:
            role = "assistant"
    if role == "user":
        return 1, 0
    if role == "assistant":
        return 0, 1
    count = int(row.get("message_count") or 0)
    return count, 0


def _period_label_from_params(params: dict[str, list[str]]) -> str:
    if params.get("date"):
        return (params.get("date") or [""])[0]
    if params.get("year") and params.get("month"):
        return f"{(params.get('year') or [''])[0]}-{int((params.get('month') or ['0'])[0]):02d}"
    if params.get("year"):
        return (params.get("year") or [""])[0]
    if params.get("from") or params.get("to"):
        return f"{(params.get('from') or [''])[0]}..{(params.get('to') or [''])[0]}"
    return "all"


SENSITIVE_TAG_KEYWORDS = {
    "nsfw": [
        "nsfw",
        "porn",
        "nude",
        "nudity",
        "sex worker",
        "sex workers",
        "prostitute",
        "escort",
        "erotic",
        "onlyfans",
        "busty",
        "xxx",
    ],
    "violence": ["murder", "riot", "war crime", "massacre"],
}


def classify_sensitive_tags(text: str) -> list[str]:
    lowered = text.lower()
    tags = []
    for tag, terms in SENSITIVE_TAG_KEYWORDS.items():
        if any(term in lowered for term in terms):
            tags.append(tag)
    return tags


def _json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item]
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if item]


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def estimate_tokens(char_count: int, words: int) -> int:
    if char_count <= 0 and words <= 0:
        return 0
    return max((char_count + 3) // 4, int(words * 1.33))


def readable_source_type(source_type: str) -> str:
    labels = {
        "claude_code_jsonl": "Claude local JSONL",
        "codex_session_jsonl": "Codex session",
        "chatgpt_web_export": "GPT web export",
        "claude_web_export": "Claude web export",
    }
    return labels.get(source_type, source_type.replace("_", " ").title())


def _date_from_iso(value: str) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return value[:10] if re.match(r"\d{4}-\d{2}-\d{2}", value) else ""


def source_refs_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return (payload_row(conn, "source_refs")["payload"] or {"refs": []}).get("refs", [])


def ref_num(refs: list[dict[str, Any]], category: str) -> int:
    for ref in refs:
        if ref.get("category") != category:
            continue
        shape = ref.get("shape", {}) or {}
        for key in ("jsonl_rows", "sources_count", "item_count", "tasks_count"):
            if key in shape:
                return int(shape.get(key) or 0)
        return int(ref.get("line_count") or 0)
    return 0


def status_payload() -> dict[str, Any]:
    record_uptime_sample()
    health = health_payload()
    lane_status = lanes_payload()
    brics = bric_board_payload()
    totals = {"live": 0, "partial": 0, "hold": 0, "total": 0}
    for counts in lane_status.get("lane_summary", {}).values():
        for key in totals:
            totals[key] += int(counts.get(key, 0) or 0)
    lane_rows = []
    for root in lane_status.get("roots", []):
        for item in root.get("lanes", []):
            lane_rows.append({**item, "root_label": root.get("label") or item.get("root_key")})
    return {
        "schema_version": "suite-status-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "health": health,
        "services": service_uptime_rows(),
        "uptime_window": uptime_window_payload(),
        "code_lines": code_lines_payload(),
        "lane_totals": totals,
        "lane_summary": lane_status.get("lane_summary", {}),
        "lanes": lane_rows,
        "bric_summary": {
            key: brics.get("summary", {}).get(key)
            for key in ("brick_count", "registered_bric_count", "branch_event_count", "code_backed_bric_count", "stale_count")
        },
        "source_modes": status_source_modes(),
        "storage": health.get("storage", DEFAULT_STORAGE),
    }


def status_source_modes() -> dict[str, str]:
    return {
        "services": "live PID files, process liveness, TCP listen probes, and process elapsed time; 7d percentages are from runtime/suite-v1.sqlite3 uptime_samples",
        "lanes": "materialized from suite-data-gate.json into runtime/suite-v1.sqlite3",
        "bric_summary": "materialized from switchboard/switchboard/evidence/brick-registry.json into runtime/suite-v1.sqlite3",
        "code_lines": "active file walk materialized into runtime/suite-v1.sqlite3 when source files change",
    }


def service_uptime_rows() -> list[dict[str, Any]]:
    window = uptime_window_payload()
    ports = gate_source().get("ports", {}) or {}
    services = [
        ("read-api", int(ports.get("read_api", 8790)), "/api/health"),
        ("switchboard-ui", int(ports.get("switchboard_ui", 8787)), ""),
        ("palimpsest-ui", int(ports.get("palimpsest_ui", 8788)), ""),
    ]
    rows = []
    for name, port, suffix in services:
        pid = _service_pid(name)
        alive = _pid_alive(pid)
        listening = _port_listening(port)
        uptime_seconds = _pid_uptime_seconds(pid) if alive else 0
        rows.append(
            {
                "service": name,
                "port": port,
                "pid": pid,
                "alive": alive,
                "listening": listening,
                "uptime_seconds": uptime_seconds,
                "uptime": _format_duration(uptime_seconds),
                "url": f"http://127.0.0.1:{port}{suffix}",
                "seven_day_uptime_percent": window.get("services", {}).get(name, {}).get("uptime_percent", 0.0),
                "seven_day_samples": window.get("services", {}).get(name, {}).get("samples", 0),
            }
        )
    return rows


def record_uptime_sample() -> None:
    now = datetime.now(UTC).isoformat()
    cutoff = (datetime.now(UTC).timestamp() - UPTIME_RETENTION_DAYS * 86400)
    try:
        with DB_WRITE_LOCK:
            with sqlite3.connect(database_path(), timeout=30, factory=ClosingConnection) as conn:
                conn.execute("PRAGMA busy_timeout = 30000")
                _create_schema(conn)
                for row in _service_probe_rows():
                    conn.execute(
                        """
                        INSERT INTO uptime_samples(sampled_at,service,port,pid,alive,listening,uptime_seconds)
                        VALUES(:sampled_at,:service,:port,:pid,:alive,:listening,:uptime_seconds)
                        """,
                        {"sampled_at": now, **row},
                    )
                cutoff_iso = datetime.fromtimestamp(cutoff, UTC).isoformat()
                conn.execute("DELETE FROM uptime_samples WHERE sampled_at < ?", (cutoff_iso,))
    except sqlite3.Error:
        return


def uptime_window_payload() -> dict[str, Any]:
    try:
        with sqlite3.connect(database_path(), factory=ClosingConnection) as conn:
            _create_schema(conn)
            cutoff_iso = datetime.fromtimestamp(datetime.now(UTC).timestamp() - UPTIME_RETENTION_DAYS * 86400, UTC).isoformat()
            rows = list(
                conn.execute(
                    """
                    SELECT service,
                           COUNT(*) AS samples,
                           SUM(CASE WHEN alive = 1 AND listening = 1 THEN 1 ELSE 0 END) AS up_samples,
                           MIN(sampled_at) AS first_sampled_at,
                           MAX(sampled_at) AS last_sampled_at
                    FROM uptime_samples
                    WHERE sampled_at >= ?
                    GROUP BY service
                    """,
                    (cutoff_iso,),
                )
            )
    except sqlite3.Error:
        rows = []
    services = {}
    for row in rows:
        samples = int(row[1] or 0)
        up_samples = int(row[2] or 0)
        services[str(row[0])] = {
            "samples": samples,
            "up_samples": up_samples,
            "uptime_percent": round((up_samples / samples * 100), 2) if samples else 0.0,
            "first_sampled_at": row[3],
            "last_sampled_at": row[4],
        }
    return {"retention_days": UPTIME_RETENTION_DAYS, "poll_seconds": UPTIME_POLL_SECONDS, "services": services}


def _service_probe_rows() -> list[dict[str, Any]]:
    ports = gate_source().get("ports", {}) or {}
    services = [
        ("read-api", int(ports.get("read_api", 8790))),
        ("switchboard-ui", int(ports.get("switchboard_ui", 8787))),
        ("palimpsest-ui", int(ports.get("palimpsest_ui", 8788))),
    ]
    rows = []
    for name, port in services:
        pid = _service_pid(name)
        alive = _pid_alive(pid)
        listening = _port_listening(port)
        rows.append(
            {
                "service": name,
                "port": port,
                "pid": pid,
                "alive": 1 if alive else 0,
                "listening": 1 if listening else 0,
                "uptime_seconds": _pid_uptime_seconds(pid) if alive else 0,
            }
        )
    return rows


def start_uptime_poller() -> None:
    def run() -> None:
        while True:
            record_uptime_sample()
            time.sleep(UPTIME_POLL_SECONDS)

    thread = threading.Thread(target=run, name="suite-uptime-poller", daemon=True)
    thread.start()


def status_page_html() -> str:
    payload = lanes_payload()
    refreshed_at = datetime.now(UTC).astimezone().strftime("%d/%m/%y %I:%M %p %Z")
    root_order = [str(root.get("root_key") or "") for root in payload.get("roots", [])]
    root_labels: dict[str, str] = {}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for root in payload.get("roots", []):
        root_key = str(root.get("root_key") or "")
        if not root_key:
            continue
        root_labels[root_key] = str(root.get("label") or root_key)
        grouped[root_key] = list(root.get("lanes") or [])

    service_rows = []
    for service in service_uptime_rows():
        seconds = int(service["uptime_seconds"] or 0)
        width = min(100, max(4, int(seconds / 86400 * 100))) if service["alive"] else 4
        state = "up" if service["alive"] and service["listening"] else "down"
        service_rows.append(
            "<tr>"
            f"<td>{html.escape(service['service'])}</td>"
            f"<td>{service['port']}</td>"
            f"<td>{html.escape(str(service['pid'] or '-'))}</td>"
            f"<td><span class='pill {state}'>{state}</span></td>"
            f"<td><div class='bar'><span style='width:{width}%'></span></div></td>"
            f"<td>{html.escape(service['uptime'])}</td>"
            f"<td>{service.get('seven_day_uptime_percent', 0):.1f}%</td>"
            "</tr>"
        )

    def display_label(root_key: str, label: str) -> str:
        root_label = root_labels.get(root_key, "")
        if root_label and label.startswith(f"{root_label} "):
            return label[len(root_label) + 1 :]
        return label

    dependency_map = {
        ("switchboard", "canonical_editor"): {"feeds": ["Project Trees", "Brickboard", "Hooks Record", "Hooks Ingest", "Git backbone"]},
        ("switchboard", "project_trees"): {"depends": ["Canonical Editor"]},
        ("switchboard", "brickboard"): {"depends": ["Canonical Editor"]},
        ("switchboard", "hooks_record"): {"depends": ["Canonical Editor"]},
        ("switchboard", "hooks_ingest"): {"depends": ["Canonical Editor"]},
        ("switchboard", "git_backbone"): {"depends": ["Canonical Editor"]},
        ("palimpsest", "lineage_privacy_health"): {"feeds": ["Timeline", "Project Tree", "X Scraper", "Meeting Transcriber", "RAG", "AI Chat Ingest"]},
        ("palimpsest", "dated_timeline"): {"depends": ["Lineage / Privacy / Data Health", "Meeting Transcriber", "X Scraper", "AI Chat Ingest"]},
        ("palimpsest", "project_tree"): {"depends": ["Lineage / Privacy / Data Health"]},
        ("palimpsest", "x_scraper"): {"depends": ["Lineage / Privacy / Data Health"]},
        ("palimpsest", "meeting_transcriber"): {"depends": ["Lineage / Privacy / Data Health"]},
        ("palimpsest", "rag_sources"): {"depends": ["Lineage / Privacy / Data Health", "AI Chat Ingest"]},
        ("palimpsest", "ai_chat_ingest"): {"depends": ["Lineage / Privacy / Data Health"]},
        ("agent_ops", "canonical_editor"): {"feeds": ["agentops.md", "research.md", "mistakes.md", "insultbench.md", "Talk to Agent", "Talk to Chrome", "Agent names + timestamps", "start.md"]},
        ("agent_ops", "agentops_md"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "research_md"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "mistakes_md"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "insultbench_md"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "talk_to_agent"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "talk_to_chrome"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "agent_timestamps"): {"depends": ["Canonical Editor"]},
        ("agent_ops", "start_md"): {"depends": ["Canonical Editor"]},
    }

    def dependency_html(root_key: str, lane_key: str) -> str:
        relation = dependency_map.get((root_key, lane_key), {})
        pieces = []
        depends = relation.get("depends", [])
        feeds = relation.get("feeds", [])
        if depends:
            pieces.append(" ".join(f"<span class='dep in'>&larr; {html.escape(item)}</span>" for item in depends))
        if feeds:
            pieces.append(" ".join(f"<span class='dep out'>{html.escape(item)} &rarr;</span>" for item in feeds))
        return "<br>".join(pieces) or "-"

    def table_for_root(root_key: str) -> str:
        rows = []
        for item in grouped.get(root_key, []):
            next_step = item.get("blocker") or item.get("make_running_action") or ""
            sources = item.get("materialized_files") or []
            source_html = "<br>".join(html.escape(str(source)) for source in sources) or "-"
            running = "yes" if item.get("running") else "no"
            lane_key = str(item.get("lane_key") or "")
            label = display_label(root_key, str(item.get("label") or item.get("lane_key") or ""))
            rows.append(
                "<tr>"
                f"<td>{html.escape(label)}</td>"
                f"<td><span class='pill {html.escape(str(item.get('state') or 'hold'))}'>{html.escape(str(item.get('state') or 'hold'))}</span></td>"
                f"<td>{running}</td>"
                f"<td>{html.escape(str(item.get('exposure_state') or ''))}</td>"
                f"<td class='deps'>{dependency_html(root_key, lane_key)}</td>"
                f"<td>{html.escape(str(next_step))}</td>"
                f"<td class='sources'>{source_html}</td>"
                "</tr>"
            )
        counts = payload.get("lane_summary", {}).get(root_key, {})
        summary = (
            f"{counts.get('live', 0)} live / "
            f"{counts.get('partial', 0)} partial / "
            f"{counts.get('hold', 0)} hold"
        )
        label = root_labels.get(root_key, root_key.replace("_", " ").title())
        summary_label = html.escape(label)
        if root_key == "switchboard":
            summary_label = f"<a href='/switchboard'>{summary_label}</a>"
        return (
            "<details open>"
            f"<summary><span>{summary_label}</span><span class='muted'>{html.escape(summary)}</span></summary>"
            "<table>"
            "<thead><tr><th>Feature</th><th>State</th><th>Running</th><th>Exposure</th><th>Dependencies</th><th>Blocker / Next Action</th><th>Data Sources</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
            "</details>"
        )

    root_tables = "".join(table_for_root(root_key) for root_key in root_order if grouped.get(root_key))
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Suite Status</title>
  <style>
    :root {{ color-scheme: dark; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0d12; color:#e5e7eb; }}
    body {{ margin:0; padding:24px; }}
    main {{ max-width:1180px; margin:0 auto; }}
    h1 {{ margin:0 0 8px; }}
    .muted {{ color:#9aa4b2; }}
    details {{ border:1px solid #273142; border-radius:8px; background:#111827; margin:14px 0; overflow:hidden; }}
    summary {{ cursor:pointer; display:flex; justify-content:space-between; gap:16px; padding:14px 16px; font-weight:700; }}
    table {{ width:100%; border-collapse:collapse; }}
    th,td {{ text-align:left; border-top:1px solid #273142; padding:9px 8px; vertical-align:top; }}
    th {{ color:#9aa4b2; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .pill {{ display:inline-block; border-radius:999px; padding:2px 9px; font-size:12px; border:1px solid #4b5563; }}
    .pill.live {{ color:#22c55e; background:#22c55e22; border-color:#22c55e66; }}
    .pill.partial {{ color:#eab308; background:#eab30822; border-color:#eab30866; }}
    .pill.hold {{ color:#f87171; background:#f8717122; border-color:#f8717166; }}
    .pill.up {{ color:#22c55e; background:#22c55e22; border-color:#22c55e66; }}
    .pill.down {{ color:#eab308; background:#eab30822; border-color:#eab30866; }}
    .bar {{ width:100%; height:12px; border-radius:999px; background:#1f2937; overflow:hidden; }}
    .bar span {{ display:block; height:100%; background:#22c55e; }}
    .toolbar {{ display:flex; align-items:center; gap:12px; margin:12px 0 18px; }}
    button {{ border:1px solid #3b82f6; background:#1d4ed8; color:#eff6ff; border-radius:6px; padding:7px 11px; font-weight:700; cursor:pointer; }}
    button:hover {{ background:#2563eb; }}
    .deps {{ min-width:170px; }}
    .dep {{ display:inline-block; margin:0 4px 4px 0; border-radius:999px; padding:2px 8px; font-size:12px; border:1px solid #334155; background:#0f172a; color:#cbd5e1; white-space:nowrap; }}
    .dep.out {{ border-color:#22c55e66; color:#bbf7d0; }}
    .dep.in {{ border-color:#60a5fa66; color:#bfdbfe; }}
    .sources {{ color:#cbd5e1; font-size:12px; line-height:1.45; }}
    a {{ color:#93c5fd; }}
  </style>
</head>
<body>
<main>
  <h1>Suite Status</h1>
  <p class="muted">Three root feature tables. Data sources are shown per feature row.</p>
  <div class="toolbar">
    <button type="button" onclick="window.location.reload()">Refresh data</button>
    <span class="muted">Loaded {html.escape(refreshed_at)}</span>
  </div>
  <h2>Uptime</h2>
  <table>
    <thead><tr><th>Service</th><th>Port</th><th>PID</th><th>Status</th><th>24h uptime bar</th><th>Uptime</th><th>7d logged</th></tr></thead>
    <tbody>{''.join(service_rows)}</tbody>
  </table>
  {root_tables}
  <p class="muted">API: <a href="/api/health">health</a> · <a href="/api/status">status JSON</a> · <a href="/api/lanes">lanes</a> · <a href="/api/switchboard/bric-board">Bric Board</a></p>
</main>
</body>
</html>"""


def switchboard_explain_page_html() -> str:
    lanes_payload_data = lanes_payload()
    code = code_lines_payload()
    companies = switchboard_companies_payload()
    brics = bric_board_payload()
    inventory = _switchboard_file_inventory()
    switchboard_root = next((root for root in lanes_payload_data.get("roots", []) if root.get("root_key") == "switchboard"), {"lanes": []})
    lane_metrics = code.get("lanes_by_product", {}).get("switchboard", {})
    feature_rows = []
    for lane in switchboard_root.get("lanes", []):
        lane_key = str(lane.get("lane_key") or "")
        metric = lane_metrics.get(lane_key, {})
        sources = "<br>".join(html.escape(str(item)) for item in (lane.get("materialized_files") or [])) or "-"
        feature_rows.append(
            "<tr>"
            f"<td>{html.escape(str(lane.get('label') or lane_key))}</td>"
            f"<td><span class='pill {html.escape(str(lane.get('state') or 'hold'))}'>{html.escape(str(lane.get('state') or 'hold'))}</span></td>"
            f"<td>{int(metric.get('files') or 0)}</td>"
            f"<td>{int(metric.get('total') or 0)}</td>"
            f"<td>{html.escape(_switchboard_lane_plain_english(lane_key))}</td>"
            f"<td class='sources'>{sources}</td>"
            "</tr>"
        )
    inventory_sections = "".join(_switchboard_inventory_section(group, files) for group, files in inventory["groups"].items())
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Switchboard Explained</title>
  <style>
    :root {{ color-scheme: dark; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0d12; color:#e5e7eb; }}
    body {{ margin:0; padding:24px; }}
    main {{ max-width:1180px; margin:0 auto; }}
    h1 {{ margin:0 0 8px; font-size:34px; }}
    h2 {{ margin-top:28px; }}
    p {{ color:#cbd5e1; line-height:1.55; }}
    a {{ color:#93c5fd; }}
    .grid {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:18px 0; }}
    .metric {{ border:1px solid #273142; background:#111827; border-radius:8px; padding:14px; }}
    .metric b {{ display:block; font-size:24px; }}
    .metric span {{ color:#9aa4b2; font-size:12px; }}
    .mini {{ color:#9aa4b2; font-size:12px; }}
    table {{ width:100%; border-collapse:collapse; background:#111827; border:1px solid #273142; border-radius:8px; overflow:hidden; }}
    th,td {{ text-align:left; border-top:1px solid #273142; padding:9px 8px; vertical-align:top; }}
    th {{ color:#9aa4b2; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .pill {{ display:inline-block; border-radius:999px; padding:2px 9px; font-size:12px; border:1px solid #4b5563; }}
    .pill.live {{ color:#22c55e; background:#22c55e22; border-color:#22c55e66; }}
    .pill.partial {{ color:#eab308; background:#eab30822; border-color:#eab30866; }}
    .pill.hold {{ color:#f87171; background:#f8717122; border-color:#f8717166; }}
    .sources {{ color:#cbd5e1; font-size:12px; line-height:1.45; overflow-wrap:anywhere; }}
    .steps {{ display:grid; gap:8px; }}
    .step {{ border:1px solid #273142; background:#111827; border-radius:8px; padding:12px; }}
    .chip {{ display:inline-block; border:1px solid #334155; background:#0f172a; color:#cbd5e1; border-radius:999px; padding:2px 8px; font-size:11px; }}
    .file-group {{ margin-top:14px; }}
    .file-path {{ font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; color:#bfdbfe; overflow-wrap:anywhere; }}
    .file-purpose {{ color:#d1d5db; }}
  </style>
</head>
<body>
<main>
  <p><a href="/">← Suite Status</a></p>
  <h1>Switchboard Explained</h1>
  <p>Switchboard is the Suite table for project maps, implementation bricks, task history, hooks, canonical edit state, and Git/pull safety. In simple words: it tells you what projects exist, what work bricks exist, what old tasks were completed, and which actions are still held.</p>
  <div class="grid">
    <div class="metric"><b>{len(companies.get('companies', []))}</b><span>companies</span></div>
    <div class="metric"><b>{sum(len(company.get('projects', [])) + len(company.get('service_only_refs', [])) for company in companies.get('companies', []))}</b><span>project/service rows</span></div>
    <div class="metric"><b>{brics.get('summary', {}).get('brick_count', 0)}</b><span>brics</span></div>
    <div class="metric"><b>{inventory.get('file_count', 0)}</b><span>Switchboard files</span></div>
  </div>
  <h2>End To End</h2>
  <div class="steps">
    <div class="step"><b>1. suite-data-gate.json decides the table.</b><p>It names the Switchboard feature rows, their live/hold state, privacy exposure, actions, and materialized source files.</p></div>
    <div class="step"><b>2. 8790 materializes the data into SQLite.</b><p>The read API imports safe JSON/file metadata into <code>runtime/suite-v1.sqlite3</code>. It does not mutate the old source ledgers.</p></div>
    <div class="step"><b>3. Switchboard UI reads 8790.</b><p>The UI asks 8790 for companies, Bric Board, gates, and code/file counts. If a lane is held, the UI should show it as held instead of pretending it can run.</p></div>
    <div class="step"><b>4. Files explain the system.</b><p>Contracts define the rules, walls implement the rules, adapters expose them to Switchboard, evidence JSON is the current safe data, and tests prove boundaries.</p></div>
  </div>
  <h2>Feature Table Files</h2>
  <table>
    <thead><tr><th>Feature</th><th>State</th><th>Files</th><th>Code Lines</th><th>Plain English</th><th>Data Sources</th></tr></thead>
    <tbody>{''.join(feature_rows)}</tbody>
  </table>
  <h2>Switchboard File Inventory</h2>
  <p>Every file under <code>switchboard/</code>, grouped by role. This is an explanation view only; it does not change any file.</p>
  <div class="grid">
    <div class="metric"><b>{inventory.get('file_count', 0)}</b><span>all files</span></div>
    <div class="metric"><b>{inventory.get('code_count', 0)}</b><span>code files</span></div>
    <div class="metric"><b>{inventory.get('json_count', 0)}</b><span>JSON/schema files</span></div>
    <div class="metric"><b>{inventory.get('test_count', 0)}</b><span>test files</span></div>
  </div>
  {inventory_sections}
</main>
</body>
</html>"""


def _switchboard_file_inventory() -> dict[str, Any]:
    base = ROOT / "switchboard"
    groups: dict[str, list[dict[str, Any]]] = {
        "Core contracts": [],
        "Runtime walls": [],
        "Adapters and routes": [],
        "Evidence and data JSON": [],
        "Tests": [],
        "UI and config": [],
        "Markdown and notes": [],
        "Generated/cache files": [],
        "Other files": [],
    }
    files: list[dict[str, Any]] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT).as_posix()
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        total_lines = _line_count(path)
        item = {
            "path": relative,
            "kind": _switchboard_file_kind(path),
            "size_bytes": size,
            "lines": total_lines,
            "purpose": _switchboard_file_purpose(relative),
        }
        files.append(item)
        groups.setdefault(item["kind"], []).append(item)
    return {
        "file_count": len(files),
        "code_count": sum(1 for item in files if Path(item["path"]).suffix in CODE_EXTENSIONS),
        "json_count": sum(1 for item in files if Path(item["path"]).suffix == ".json"),
        "test_count": sum(1 for item in files if "/tests/" in item["path"]),
        "groups": {name: rows for name, rows in groups.items() if rows},
    }


def _line_count(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            return sum(1 for _ in handle)
    except OSError:
        return 0


def _switchboard_file_kind(path: Path) -> str:
    text = path.relative_to(ROOT).as_posix()
    suffix = path.suffix.lower()
    if "__pycache__" in text or suffix == ".pyc":
        return "Generated/cache files"
    if "/suite/core/contracts/" in text:
        return "Core contracts"
    if "/suite/walls/" in text:
        return "Runtime walls"
    if "/switchboard/evidence/" in text or suffix == ".json":
        return "Evidence and data JSON"
    if "/suite/tests/" in text:
        return "Tests"
    if "/ui/" in text:
        return "UI and config"
    if "/switchboard/" in text and (text.endswith("_adapter.py") or "/api_routes/" in text or "/brics/" in text):
        return "Adapters and routes"
    if suffix in {".md", ".txt"}:
        return "Markdown and notes"
    return "Other files"


def _switchboard_file_purpose(relative: str) -> str:
    name = Path(relative).name
    if name == "project-tree-projection.json":
        return "Current safe company/project/service map used by 8790 and the Switchboard UI."
    if name == "brick-registry.json":
        return "Current Bric Board registry: brick ids, families, status, dependencies, and evidence."
    if name == "tasks-completed.md":
        return "Local historical completed-task notes; lineage only, not Bric Board truth."
    if name == "app.py" and "/ui/" in relative:
        return "Streamlit Switchboard UI: companies, projects, Bric Board, and scoped task ledger view."
    if name == "config.toml":
        return "Streamlit UI config."
    if name.endswith(".schema.json"):
        return "JSON schema contract: validates the shape of this Switchboard data/control object."
    if name.startswith("test_"):
        return "Regression test for the Switchboard contract or boundary named in the file."
    if relative.endswith("__init__.py"):
        return "Python package marker."
    if "__pycache__" in relative or relative.endswith(".pyc"):
        return "Generated Python bytecode cache; runtime artifact, not source of truth."
    if "/suite/walls/git_gateway/" in relative:
        return "Git safety wall: account routing, gates, transaction contracts, sync, commit, or secret scan."
    if "/suite/walls/project_tree/" in relative:
        return "Builds/validates the project tree data path."
    if "/suite/walls/work_ledger/" in relative:
        return "Work/task ledger rollup and bridge code."
    if "/suite/walls/approval_ledger/" in relative:
        return "Approval/action gate ledger code."
    if "/suite/walls/canonical_editor/" in relative:
        return "Canonical editor backend path definitions."
    if "/suite/walls/context_assembler/" in relative:
        return "Builds context packets from Switchboard records."
    if "/suite/walls/control_file/" in relative:
        return "Control-file contract implementation."
    if "/suite/walls/hook_injector/" in relative:
        return "Hook injection contract implementation."
    if name.endswith("_adapter.py"):
        return "Adapter that exposes a Switchboard wall or evidence object to the app/API layer."
    if "/api_routes/" in relative:
        return "API route helper for Switchboard ownership data."
    if "/brics/" in relative:
        return "Bric registry implementation code."
    if name.endswith(".py"):
        return "Switchboard Python source file."
    if name.endswith(".json"):
        return "Switchboard JSON data or configuration file."
    if name.endswith(".md"):
        return "Switchboard markdown note or local ledger text."
    return "Switchboard support file."


def _switchboard_inventory_section(group: str, files: list[dict[str, Any]]) -> str:
    rows = []
    for item in files:
        rows.append(
            "<tr>"
            f"<td class='file-path'>{html.escape(str(item['path']))}</td>"
            f"<td><span class='chip'>{html.escape(Path(str(item['path'])).suffix or 'file')}</span></td>"
            f"<td>{int(item.get('lines') or 0)}</td>"
            f"<td>{int(item.get('size_bytes') or 0):,}</td>"
            f"<td class='file-purpose'>{html.escape(str(item.get('purpose') or ''))}</td>"
            "</tr>"
        )
    return (
        f"<section class='file-group'><h2>{html.escape(group)} <span class='mini'>{len(files)} files</span></h2>"
        "<table><thead><tr><th>File</th><th>Type</th><th>Lines</th><th>Bytes</th><th>What it does</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></section>"
    )


def _human_datetime(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            return datetime.fromisoformat(text).strftime("%d/%m/%y")
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    return parsed.astimezone().strftime("%d/%m/%y %I:%M %p")


def _switchboard_task_card(row: dict[str, Any], index: int) -> str:
    title = html.escape(str(row.get("title") or "Untitled task"))
    timestamp = html.escape(_human_datetime(row.get("timestamp")))
    service = html.escape(str(row.get("service_id") or ""))
    agent = html.escape(str(row.get("agent") or ""))
    tool = html.escape(str(row.get("tool") or ""))
    task_id = html.escape(str(row.get("task_id") or ""))
    source = html.escape(str(row.get("source_path") or ""))
    summary = html.escape(str(row.get("summary") or ""))
    tags = [html.escape(str(tag)) for tag in (row.get("tags") or [])[:6]]
    changed_paths = [html.escape(str(path)) for path in (row.get("changed_paths") or [])[:18]]
    chips = "".join(f"<span class='chip'>#{tag}</span>" for tag in tags)
    id_chip = f"<span class='chip'>task {task_id}</span>" if task_id else ""
    meta = "".join(
        f"<span>{item}</span>"
        for item in (timestamp, service, f"agent: {agent}" if agent else "", f"tool: {tool}" if tool else "")
        if item
    )
    paths = "".join(f"<li>{path}</li>" for path in changed_paths) or "<li>-</li>"
    runtime_rows = _mini_table(row.get("runtime_services") or [], ("name", "host", "port", "purpose"))
    dependency_rows = _mini_table(row.get("dependencies") or [], ("kind", "name", "host", "port", "notes"))
    cross_rows = _mini_table(row.get("cross_dependencies") or [], ("kind", "name", "host", "port", "notes"))
    return (
        f"<details class='task-card' {'open' if index == 0 else ''}>"
        "<summary>"
        f"<div class='task-title'><span class='chev'>›</span><span>{title}</span>{id_chip}{chips}</div>"
        f"<div class='task-meta'>{meta}</div>"
        "</summary>"
        "<div class='task-body'>"
        f"<section><h3>Summary</h3><p>{summary or '-'}</p></section>"
        f"<section><h3>Changed Paths</h3><ul class='path-list'>{paths}</ul></section>"
        f"{'<section><h3>Runtime Services</h3>' + runtime_rows + '</section>' if runtime_rows else ''}"
        f"{'<section><h3>Dependencies</h3>' + dependency_rows + '</section>' if dependency_rows else ''}"
        f"{'<section><h3>Cross Dependencies</h3>' + cross_rows + '</section>' if cross_rows else ''}"
        f"<section><h3>Source</h3><p class='sources'>{source}</p></section>"
        "</div>"
        "</details>"
    )


def _mini_table(rows: list[dict[str, Any]], columns: tuple[str, ...]) -> str:
    if not rows:
        return ""
    head = "".join(f"<th>{html.escape(column.replace('_', ' ').title())}</th>" for column in columns)
    body = []
    for row in rows[:10]:
        body.append(
            "<tr>"
            + "".join(f"<td>{html.escape(str(row.get(column) or ''))}</td>" for column in columns)
            + "</tr>"
        )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _switchboard_lane_plain_english(lane_key: str) -> str:
    return {
        "pull_bundles": "Tracks old pulled/imported bundles. Real mutation stays gated.",
        "project_trees": "Company, project, service, and safe server-label map.",
        "brickboard": "Implementation brick registry: brick ids, families, status, next action.",
        "hooks_record": "Safe hook metadata and hook references.",
        "hooks_ingest": "Future hook ingest lane. Raw prompts stay held.",
        "canonical_editor": "Shared canonical status/edit surface used by other lanes.",
        "git_backbone": "Git contracts and preflight/status. Real Git mutation remains gated.",
    }.get(lane_key, "Switchboard feature row.")


def _service_pid(service: str) -> int | None:
    pid_path = ROOT / "runtime" / "pids" / f"{service}.pid"
    try:
        return int(pid_path.read_text().strip())
    except Exception:
        return None


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _port_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def _pid_uptime_seconds(pid: int | None) -> int:
    if not pid:
        return 0
    for field in ("etimes=", "etime="):
        try:
            result = subprocess.run(["ps", "-p", str(pid), "-o", field], check=True, capture_output=True, text=True)
        except Exception:
            continue
        seconds = _parse_ps_elapsed(result.stdout.strip())
        if seconds:
            return seconds
    return 0


def _parse_ps_elapsed(value: str) -> int:
    text = value.strip()
    if not text:
        return 0
    if text.isdigit():
        return max(0, int(text))
    days = 0
    if "-" in text:
        day_text, text = text.split("-", 1)
        if not day_text.isdigit():
            return 0
        days = int(day_text)
    parts = text.split(":")
    if len(parts) == 3:
        hours_text, minutes_text, seconds_text = parts
    elif len(parts) == 2:
        hours_text = "0"
        minutes_text, seconds_text = parts
    else:
        return 0
    if not all(part.isdigit() for part in (hours_text, minutes_text, seconds_text)):
        return 0
    return max(0, days * 86400 + int(hours_text) * 3600 + int(minutes_text) * 60 + int(seconds_text))


def _format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "0s"
    if seconds < 60:
        return f"{seconds}s"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def iter_code_metric_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for current, dirs, files in os.walk(ROOT):
        current_path = Path(current)
        try:
            current_relative = current_path.relative_to(ROOT)
        except ValueError:
            continue
        dirs[:] = [name for name in dirs if name not in LOC_EXCLUDED_PARTS and name != "__pycache__"]
        if any(part in LOC_EXCLUDED_PARTS for part in current_relative.parts):
            continue
        for name in sorted(files):
            path = current_path / name
            if path.suffix not in CODE_EXTENSIONS:
                continue
            relative = path.relative_to(ROOT)
            product, lane_key, layer = classify_code_path(relative)
            if product == "support":
                continue
            total_lines, code_lines = count_code_lines(path)
            rows.append(
                {
                    "path": relative.as_posix(),
                    "product": product,
                    "lane_key": lane_key,
                    "layer": layer,
                    "file_type": path.suffix.lstrip("."),
                    "total_lines": total_lines,
                    "code_lines": code_lines,
                }
            )
    return rows


def _switchboard_task_ledger_source_paths() -> list[Path]:
    paths: list[Path] = []
    ignored = {".git", "node_modules", "venv", ".venv", "__pycache__", "runtime", "private"}
    for root in SWITCHBOARD_TASK_LEDGER_ROOTS:
        if not root.exists():
            continue
        for current, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name not in ignored and not name.startswith(".")]
            if "completed-tasks.json" not in files:
                continue
            path = Path(current) / "completed-tasks.json"
            text = path.as_posix()
            if "/switchboard/evidence/completed-tasks.json" in text or text.endswith("/work/zapp/docs/evidence/completed-tasks.json"):
                paths.append(path)
    return sorted(paths, key=lambda item: item.as_posix())


def _switchboard_task_ledger_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in _switchboard_task_ledger_source_paths():
        payload = load_json(path, {})
        if not isinstance(payload, dict):
            continue
        source_path = _relative(path)
        service_id = str(payload.get("service_id") or "")
        project_root = str(payload.get("project_root") or "")
        for index, task in enumerate(payload.get("tasks", []) or []):
            if not isinstance(task, dict):
                continue
            duplicate_key = "|".join(
                str(task.get(key) or "").strip()
                for key in ("timestamp", "title", "summary")
            )
            row_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{source_path}:{index}:{duplicate_key}").hex
            rows.append(
                {
                    "task_row_id": row_id,
                    "legacy_task_id": str(task.get("task_id") or ""),
                    "source_path": source_path,
                    "source_index": index,
                    "service_id": service_id,
                    "project_root": project_root,
                    "timestamp": str(task.get("timestamp") or ""),
                    "title": str(task.get("title") or ""),
                    "summary": str(task.get("summary") or ""),
                    "version": str(task.get("version") or ""),
                    "agent": str(task.get("agent") or ""),
                    "tool": str(task.get("tool") or ""),
                    "tags_json": json.dumps(task.get("tags", []) or [], sort_keys=True),
                    "changed_paths_json": json.dumps(task.get("changed_paths", []) or [], sort_keys=True),
                    "notes_json": json.dumps(task.get("notes", []) or [], sort_keys=True),
                    "runtime_services_json": json.dumps(task.get("runtime_services", []) or [], sort_keys=True),
                    "dependencies_json": json.dumps(task.get("dependencies", []) or [], sort_keys=True),
                    "cross_dependencies_json": json.dumps(task.get("cross_dependencies", []) or [], sort_keys=True),
                    "duplicate_key": duplicate_key,
                }
            )
    return rows


def classify_code_path(path: Path) -> tuple[str, str, str]:
    parts = path.parts
    if parts[0] == "switchboard":
        if len(parts) > 1 and parts[1] == "ui":
            return ("switchboard", "ui", "frontend")
        lane = "tests" if "tests" in parts else _switchboard_lane(path)
        return ("switchboard", lane, "backend")
    if parts[0] == "palimpsest":
        if len(parts) > 1 and parts[1] == "ui":
            return ("palimpsest", "ui", "frontend")
        lane = "tests" if "tests" in parts else _palimpsest_lane(path)
        return ("palimpsest", lane, "backend")
    if parts[0] == "agent-ops":
        return ("agent_ops", "manager_files", "manager")
    if parts[0] in {"sysdocs", "documentation"}:
        return ("support", "docs", "manager")
    if path.name in {"suite_read_api.py", "suite_bootstrap.py"}:
        return ("suite_core", path.stem, "backend")
    if path.name == "start.sh":
        return ("suite_core", "runtime_start", "operations")
    return ("suite_core", "misc", "backend")


def _switchboard_lane(path: Path) -> str:
    text = path.as_posix()
    if "git_gateway" in text or "git_" in path.name:
        return "git_backbone"
    if "project_tree" in text or "project_projection" in text:
        return "project_trees"
    if "bric" in text or "registry" in text:
        return "brickboard"
    if "hook" in text:
        return "hooks_record"
    if "canonical" in text:
        return "canonical_editor"
    if "pull_bundle" in text:
        return "pull_bundles"
    if "context" in text or "agent_control" in text:
        return "agentic_control"
    return "switchboard_core"


def _palimpsest_lane(path: Path) -> str:
    text = path.as_posix()
    if "timeline" in text:
        return "dated_timeline"
    if "x" in path.name or "twit" in text:
        return "x_scraper"
    if "meeting" in text:
        return "meeting_transcriber"
    if "rag" in text:
        return "rag_sources"
    if "ai" in text or "conversation" in text:
        return "ai_chat_ingest"
    if "privacy" in text or "lineage" in text:
        return "lineage_privacy_health"
    if "tree" in text or "project" in text:
        return "project_tree"
    return "palimpsest_core"


def count_code_lines(path: Path) -> tuple[int, int]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        lines = path.read_text(errors="ignore").splitlines()
    code_lines = 0
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        code_lines += 1
    return len(lines), code_lines


def data_browser_page_html() -> str:
    refreshed_at = datetime.now(UTC).astimezone().strftime("%d/%m/%y %I:%M %p %Z")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Suite Data Browser</title>
  <style>
    :root {{ color-scheme: dark; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0d12; color:#e5e7eb; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; min-height:100vh; }}
    a {{ color:#93c5fd; }}
    header {{ border-bottom:1px solid #273142; padding:16px 20px; display:flex; align-items:flex-end; justify-content:space-between; gap:16px; background:#10151f; }}
    h1 {{ margin:0; font-size:24px; }}
    h2 {{ margin:0 0 10px; font-size:16px; }}
    .muted {{ color:#9aa4b2; }}
    .layout {{ display:grid; grid-template-columns:300px minmax(0,1fr); min-height:calc(100vh - 74px); }}
    aside {{ border-right:1px solid #273142; padding:16px; overflow:auto; background:#0f141d; }}
    main {{ padding:16px 18px 28px; min-width:0; overflow:auto; }}
    .db-tabs {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:14px; }}
    button, select, input {{ font:inherit; }}
    button {{ border:1px solid #334155; background:#172033; color:#e5e7eb; border-radius:6px; padding:7px 10px; cursor:pointer; }}
    button:hover, button.active {{ border-color:#60a5fa; background:#1d4ed8; color:#eff6ff; }}
    input, select {{ width:100%; border:1px solid #334155; background:#0b1220; color:#e5e7eb; border-radius:6px; padding:8px 9px; }}
    .table-list {{ display:flex; flex-direction:column; gap:6px; }}
    .table-button {{ display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; text-align:left; width:100%; }}
    .table-button span:first-child {{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
    .count {{ color:#9aa4b2; font-size:12px; }}
    .toolbar {{ display:grid; grid-template-columns:minmax(180px,340px) 110px 110px auto; gap:10px; align-items:end; margin:12px 0; }}
    .panel {{ border:1px solid #273142; border-radius:8px; background:#111827; margin-bottom:14px; overflow:hidden; }}
    .panel-head {{ padding:12px 14px; border-bottom:1px solid #273142; display:flex; justify-content:space-between; gap:12px; align-items:center; }}
    .panel-body {{ padding:12px 14px; }}
    .schema-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:8px; }}
    .col {{ border:1px solid #273142; border-radius:6px; padding:8px; background:#0b1220; min-width:0; }}
    .col b {{ display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
    .pill {{ display:inline-block; border:1px solid #475569; border-radius:999px; padding:1px 7px; color:#cbd5e1; font-size:12px; margin-top:4px; }}
    .table-wrap {{ overflow:auto; max-height:62vh; border-top:1px solid #273142; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ border-bottom:1px solid #273142; border-right:1px solid #1f2937; padding:7px 8px; text-align:left; vertical-align:top; max-width:380px; }}
    th {{ position:sticky; top:0; background:#172033; color:#cbd5e1; z-index:1; }}
    td {{ white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
    td:hover {{ white-space:normal; overflow:visible; background:#0b1220; }}
    .empty {{ padding:24px; color:#9aa4b2; }}
    .rel-list {{ display:flex; flex-wrap:wrap; gap:8px; }}
    .rel {{ border:1px solid #334155; border-radius:999px; padding:4px 9px; color:#cbd5e1; background:#0b1220; font-size:12px; }}
    @media (max-width: 820px) {{
      .layout {{ grid-template-columns:1fr; }}
      aside {{ border-right:0; border-bottom:1px solid #273142; max-height:42vh; }}
      .toolbar {{ grid-template-columns:1fr 1fr; }}
    }}
  </style>
</head>
<body>
<header>
  <div>
    <h1>Suite Data Browser</h1>
    <div class="muted">Read-only SQLite table discovery on port 8790. Loaded {html.escape(refreshed_at)}.</div>
  </div>
  <div class="muted"><a href="/status">Status</a> · <a href="/api/data/tables">JSON</a></div>
</header>
<div class="layout">
  <aside>
    <div class="db-tabs">
      <button type="button" data-db="suite" class="active">Suite DB</button>
      <button type="button" data-db="twitter">X DB</button>
    </div>
    <input id="tableFilter" placeholder="Filter tables">
    <div id="tableList" class="table-list" style="margin-top:12px"></div>
  </aside>
  <main>
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 id="tableTitle">Pick a table</h2>
          <div id="tableMeta" class="muted">Tables load from live SQLite metadata.</div>
        </div>
        <button type="button" id="refresh">Refresh</button>
      </div>
      <div class="panel-body">
        <div class="toolbar">
          <label><span class="muted">Search rows</span><input id="query" placeholder="LIKE search across text columns"></label>
          <label><span class="muted">Limit</span><select id="limit"><option>50</option><option>100</option><option>250</option><option>500</option></select></label>
          <label><span class="muted">Offset</span><input id="offset" type="number" min="0" value="0"></label>
          <button type="button" id="loadRows">Load rows</button>
        </div>
        <div id="schema" class="schema-grid"></div>
      </div>
      <div id="rows" class="table-wrap"><div class="empty">No table selected.</div></div>
    </section>
    <section class="panel">
      <div class="panel-head"><h2>Relationship Hints</h2><span class="muted">Shared column names, not declared foreign keys.</span></div>
      <div id="relationships" class="panel-body rel-list"></div>
    </section>
  </main>
</div>
<script>
const state = {{ db: "suite", tables: [], table: "" }};
const tableList = document.getElementById("tableList");
const tableFilter = document.getElementById("tableFilter");
const tableTitle = document.getElementById("tableTitle");
const tableMeta = document.getElementById("tableMeta");
const schema = document.getElementById("schema");
const rows = document.getElementById("rows");
const relationships = document.getElementById("relationships");

function esc(value) {{
  return String(value ?? "").replace(/[&<>"']/g, ch => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[ch]));
}}

async function json(url) {{
  const response = await fetch(url);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}}

function renderTables() {{
  const filter = tableFilter.value.trim().toLowerCase();
  const visible = state.tables.filter(t => t.name.toLowerCase().includes(filter));
  tableList.innerHTML = visible.map(t => `
    <button type="button" class="table-button ${{t.name === state.table ? "active" : ""}}" data-table="${{esc(t.name)}}">
      <span>${{esc(t.name)}}</span><span class="count">${{t.row_count}}</span>
    </button>
  `).join("") || `<div class="empty">No matching tables.</div>`;
  for (const button of tableList.querySelectorAll("button[data-table]")) {{
    button.addEventListener("click", () => loadTable(button.dataset.table));
  }}
}}

async function loadTables() {{
  tableList.innerHTML = `<div class="empty">Loading tables...</div>`;
  const payload = await json(`/api/data/tables?db=${{encodeURIComponent(state.db)}}`);
  state.tables = payload.tables || [];
  relationships.innerHTML = (payload.relationship_hints || []).map(r =>
    `<span class="rel">${{esc(r.left_table)}}.${{esc(r.column)}} -> ${{esc(r.right_table)}}.${{esc(r.column)}}</span>`
  ).join("") || `<span class="muted">No shared-column hints.</span>`;
  if (!state.table || !state.tables.some(t => t.name === state.table)) state.table = state.tables[0]?.name || "";
  renderTables();
  if (state.table) await loadTable(state.table);
}}

async function loadTable(name) {{
  state.table = name;
  renderTables();
  const params = new URLSearchParams({{
    db: state.db,
    table: name,
    q: document.getElementById("query").value,
    limit: document.getElementById("limit").value,
    offset: document.getElementById("offset").value || "0"
  }});
  rows.innerHTML = `<div class="empty">Loading rows...</div>`;
  const payload = await json(`/api/data/table?${{params.toString()}}`);
  tableTitle.textContent = `${{payload.db_label}} / ${{payload.table}}`;
  tableMeta.textContent = `${{payload.filtered_count}} shown from ${{payload.row_count}} rows · ${{payload.path}}`;
  schema.innerHTML = payload.columns.map(c => `
    <div class="col"><b>${{esc(c.name)}}</b><span class="pill">${{esc(c.type || "untyped")}}</span>${{c.pk ? " <span class='pill'>pk</span>" : ""}}${{c.notnull ? " <span class='pill'>not null</span>" : ""}}</div>
  `).join("");
  if (!payload.rows.length) {{
    rows.innerHTML = `<div class="empty">No rows for this query.</div>`;
    return;
  }}
  rows.innerHTML = `<table><thead><tr>${{payload.columns.map(c => `<th>${{esc(c.name)}}</th>`).join("")}}</tr></thead><tbody>
    ${{payload.rows.map(row => `<tr>${{payload.columns.map(c => `<td title="${{esc(row[c.name])}}">${{esc(row[c.name])}}</td>`).join("")}}</tr>`).join("")}}
  </tbody></table>`;
}}

for (const tab of document.querySelectorAll("[data-db]")) {{
  tab.addEventListener("click", async () => {{
    state.db = tab.dataset.db;
    state.table = "";
    document.querySelectorAll("[data-db]").forEach(item => item.classList.toggle("active", item === tab));
    await loadTables();
  }});
}}
tableFilter.addEventListener("input", renderTables);
document.getElementById("refresh").addEventListener("click", loadTables);
document.getElementById("loadRows").addEventListener("click", () => state.table && loadTable(state.table));
document.getElementById("query").addEventListener("keydown", event => {{ if (event.key === "Enter" && state.table) loadTable(state.table); }});
loadTables().catch(error => {{
  rows.innerHTML = `<div class="empty">${{esc(error.message)}}</div>`;
}});
</script>
</body>
</html>"""


def _data_db_config(alias: str) -> dict[str, Any] | None:
    configs = {
        "suite": {"label": "Suite DB", "path": database_path(), "ensure": True},
        "twitter": {"label": "X DB", "path": TWIT_DB, "ensure": False},
    }
    return configs.get(alias)


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _sqlite_readonly_connect(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30, factory=ClosingConnection)
    conn.row_factory = sqlite3.Row
    return conn


def _data_tables(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT name, type
        FROM sqlite_master
        WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'
        ORDER BY name
        """
    ).fetchall()
    tables = []
    for row in rows:
        name = str(row["name"])
        count_sql = f"SELECT COUNT(*) FROM {_quote_identifier(name)}"
        try:
            row_count = int(conn.execute(count_sql).fetchone()[0])
        except sqlite3.Error:
            row_count = 0
        tables.append({"name": name, "type": row["type"], "row_count": row_count, "system": name.startswith("search_documents_fts")})
    return tables


def _data_columns(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    columns = []
    for row in conn.execute(f"PRAGMA table_xinfo({_quote_identifier(table)})"):
        if int(row["hidden"] or 0):
            continue
        columns.append(
            {
                "name": row["name"],
                "type": row["type"],
                "notnull": bool(row["notnull"]),
                "default": row["dflt_value"],
                "pk": int(row["pk"] or 0),
            }
        )
    return columns


def _data_relationship_hints(conn: sqlite3.Connection, table_names: list[str]) -> list[dict[str, str]]:
    by_column: dict[str, list[str]] = {}
    for table in table_names:
        for column in _data_columns(conn, table):
            name = str(column["name"])
            if name.endswith("_json") or name in {"id", "payload_json", "freshness_json", "detail", "title"}:
                continue
            by_column.setdefault(name, []).append(table)
    hints = []
    for column, tables in sorted(by_column.items()):
        if len(tables) < 2:
            continue
        for index, left in enumerate(tables):
            for right in tables[index + 1 :]:
                hints.append({"column": column, "left_table": left, "right_table": right})
                if len(hints) >= 40:
                    return hints
    return hints


def data_tables_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    alias = (params.get("db") or ["suite"])[0]
    config = _data_db_config(alias)
    if not config:
        return 400, {"error": "unknown db", "allowed": ["suite", "twitter"]}
    if config["ensure"]:
        ensure_database()
    path = Path(config["path"])
    if not path.exists():
        return 404, {"error": "database missing", "path": _relative(path)}
    with _sqlite_readonly_connect(path) as conn:
        tables = _data_tables(conn)
        return 200, {
            "schema_version": "suite-data-browser-v1",
            "db": alias,
            "db_label": config["label"],
            "path": _relative(path),
            "tables": tables,
            "relationship_hints": _data_relationship_hints(conn, [table["name"] for table in tables if not table["system"]]),
        }


def data_table_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    alias = (params.get("db") or ["suite"])[0]
    table = (params.get("table") or [""])[0]
    query = (params.get("q") or [""])[0].strip()
    limit = min(500, max(1, _int_param(params, "limit", 50)))
    offset = max(0, _int_param(params, "offset", 0))
    config = _data_db_config(alias)
    if not config:
        return 400, {"error": "unknown db", "allowed": ["suite", "twitter"]}
    if config["ensure"]:
        ensure_database()
    path = Path(config["path"])
    if not path.exists():
        return 404, {"error": "database missing", "path": _relative(path)}
    with _sqlite_readonly_connect(path) as conn:
        table_names = {item["name"] for item in _data_tables(conn)}
        if table not in table_names:
            return 404, {"error": "unknown table", "table": table}
        columns = _data_columns(conn, table)
        if not columns:
            return 404, {"error": "table has no visible columns", "table": table}
        table_sql = _quote_identifier(table)
        where = ""
        values: list[Any] = []
        if query:
            text_columns = [column["name"] for column in columns if not str(column["type"]).upper().startswith(("BLOB",))]
            clauses = [f"CAST({_quote_identifier(column)} AS TEXT) LIKE ?" for column in text_columns]
            where = " WHERE " + " OR ".join(clauses)
            values = [f"%{query}%"] * len(clauses)
        row_count = int(conn.execute(f"SELECT COUNT(*) FROM {table_sql}").fetchone()[0])
        filtered_count = int(conn.execute(f"SELECT COUNT(*) FROM {table_sql}{where}", values).fetchone()[0])
        select_sql = f"SELECT * FROM {table_sql}{where} LIMIT ? OFFSET ?"
        result_rows = []
        for row in conn.execute(select_sql, values + [limit, offset]).fetchall():
            clean = {}
            for key in row.keys():
                value = row[key]
                if isinstance(value, bytes):
                    clean[key] = f"<blob {len(value)} bytes>"
                else:
                    clean[key] = value
            result_rows.append(clean)
        return 200, {
            "schema_version": "suite-data-browser-table-v1",
            "db": alias,
            "db_label": config["label"],
            "path": _relative(path),
            "table": table,
            "columns": columns,
            "row_count": row_count,
            "filtered_count": filtered_count,
            "limit": limit,
            "offset": offset,
            "rows": result_rows,
        }


def data_relationships_payload() -> tuple[int, dict[str, Any]]:
    ensure_database()
    path = database_path()
    if not path.exists():
        return 404, {"error": "database missing", "path": _relative(path)}
    with _sqlite_readonly_connect(path) as conn:
        tables = [table for table in _data_tables(conn) if not table["system"]]
        return 200, {
            "schema_version": "suite-data-relationships-v1",
            "db": "suite",
            "db_label": "Suite DB",
            "path": _relative(path),
            "tables": tables,
            "relationship_hints": _data_relationship_hints(conn, [table["name"] for table in tables]),
        }


def build_response(path: str, params: dict[str, list[str]] | None = None) -> tuple[int, dict[str, Any]]:
    params = params or {}
    if path in {"/api", "/api/health"}:
        return 200, health_payload()
    if path == "/api/status":
        return 200, status_payload()
    if path == "/api/search":
        return 200, search_payload(params)
    if path == "/api/items":
        return 200, items_payload(params)
    if path == "/api/search/items":
        return 200, item_search_payload(params)
    if path == "/api/searchability":
        return 200, searchability_payload(params)
    if path == "/api/data/relationships":
        return data_relationships_payload()
    if path == "/api/search/newspaper":
        return 200, newspaper_payload(params)
    if path == "/api/code-lines":
        return 200, code_lines_payload()
    if path == "/api/node":
        return 200, node_payload()
    if path == "/api/lanes":
        return 200, lanes_payload()
    if path == "/api/agent-ops/files":
        return 200, agent_ops_files_payload()
    if path.startswith("/api/lanes/"):
        parts = path.strip("/").split("/")
        if len(parts) == 3:
            return lanes_for_root_payload(parts[2])
        if len(parts) == 4:
            return lane_payload(parts[2], parts[3])
    if path == "/api/suite-data-gate":
        return 200, node_payload()
    if path == "/api/switchboard/companies":
        return 200, switchboard_companies_payload()
    if path == "/api/switchboard/bric-board":
        return 200, bric_board_payload()
    if path == "/api/switchboard/task-ledger":
        return 200, switchboard_task_ledger_payload()
    if path == "/api/palimpsest/streams":
        return 200, streams_payload()
    if path == "/api/palimpsest/fast-home":
        return 200, palimpsest_fast_home_payload(params)
    if path == "/api/palimpsest/assistant-source-inventory":
        with db_connect() as conn:
            return 200, {"schema_version": "suite-palimpsest-assistant-source-inventory-v1", "sources": source_inventory_payload(conn)}
    if path == "/api/palimpsest/source-refs":
        return 200, source_refs_payload()
    if path == "/api/palimpsest/activities":
        return 200, activities_payload(params)
    if path == "/api/palimpsest/activity-index":
        return 200, activity_index_payload()
    if path == "/api/palimpsest/calendar":
        return 200, calendar_payload(params)
    if path == "/api/palimpsest/token-stats":
        return 200, token_stats_payload()
    if path == "/api/palimpsest/ai-usage":
        return 200, ai_period_usage_payload(params)
    if path.startswith("/api/palimpsest/tool/"):
        return 200, tool_payload(path.rsplit("/", 1)[-1])
    if path.startswith("/api/palimpsest/meeting/"):
        return meeting_detail_payload(path.rsplit("/", 1)[-1])
    if path == "/api/palimpsest/actions":
        return 200, action_status_payload()
    return 404, {"error": "not found", "path": path}


class SuiteReadApiHandler(BaseHTTPRequestHandler):
    server_version = "SuiteReadAPI/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/palimpsest-fast":
            self._write_html_file(PALIMPSEST_FAST_HTML)
            return
        if parsed.path == "/api/palimpsest/media":
            self._write_media(parsed.query)
            return
        if parsed.path in {"/", "/status"}:
            self._write_html(200, status_page_html())
            return
        if parsed.path == "/switchboard":
            self._write_html(200, switchboard_explain_page_html())
            return
        status, payload = build_response(parsed.path, parse_qs(parsed.query))
        self._write_json(status, payload)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._write_json(400, {"error": "invalid json"})
            return
        status, payload = action_post_payload(parsed.path, body if isinstance(body, dict) else {})
        self._write_json(status, payload)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._write_headers()
        self.end_headers()

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _write_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self._write_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _write_html(self, status: int, body: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _write_html_file(self, path: Path) -> None:
        if not path.exists():
            self._write_html(404, "<!doctype html><title>Missing</title><p>Palimpsest fast UI file is missing.</p>")
            return
        self._write_html(200, path.read_text(encoding="utf-8"))

    def _write_media(self, query: str) -> None:
        params = parse_qs(query)
        raw_path = unquote((params.get("path") or [""])[0])
        try:
            path = Path(raw_path).expanduser().resolve()
            allowed_root = (MEETING_EXTRACTOR_ROOT / "library").resolve()
            path.relative_to(allowed_root)
        except (OSError, ValueError):
            self.send_error(403, "media path is outside Palimpsest meeting library")
            return
        if not path.exists() or not path.is_file():
            self.send_error(404, "media file not found")
            return
        content_type = _media_content_type(path)
        size = path.stat().st_size
        range_header = self.headers.get("Range", "")
        start = 0
        end = size - 1
        status = 200
        if range_header.startswith("bytes="):
            spec = range_header.removeprefix("bytes=").split(",", 1)[0]
            first, _, last = spec.partition("-")
            try:
                if first:
                    start = int(first)
                if last:
                    end = int(last)
                if start < 0 or end < start or start >= size:
                    raise ValueError
                end = min(end, size - 1)
                status = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _write_headers(self) -> None:
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")


def _media_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".mp4", ".m4v"}:
        return "video/mp4"
    if suffix == ".mov":
        return "video/quicktime"
    if suffix == ".m4a":
        return "audio/mp4"
    if suffix == ".wav":
        return "audio/wav"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    if suffix == ".vtt":
        return "text/vtt; charset=utf-8"
    if suffix == ".txt":
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def _with_node_meta(conn: sqlite3.Connection, payload: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    return {**_node_meta(conn, row), **payload, "freshness": row["freshness"]}


def _node_meta(conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    m = meta(conn)
    return {
        "node_type": m.get("node_type", NODE_TYPE),
        "node_id": m.get("node_id", NODE_ID),
        "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
        "storage": m.get("storage", DEFAULT_STORAGE),
        "generated_at": row.get("generated_at") or m.get("generated_at"),
    }


def _root_labels(cfg: dict[str, Any]) -> dict[str, str]:
    return {key: str(value.get("label") or key) for key, value in (cfg.get("root_items", {}) or {}).items()}


def _payload_generated_at_from_data(payload: Any) -> str | None:
    if isinstance(payload, dict):
        return payload.get("generated_at") or payload.get("generated")
    return None


def _held_actions(action_ids: list[str]) -> list[dict[str, str]]:
    return [{"action_id": action_id, "state": "hold"} for action_id in action_ids]


def _actions(action_ids: list[str]) -> list[dict[str, str]]:
    return [{"action_id": action_id, "state": "live"} for action_id in action_ids]


def _twit_metrics() -> list[dict[str, Any]]:
    stats = _twit_counts()
    return [
        {"label": "Posts", "value": stats["posts"]},
        {"label": "Comments", "value": stats["comments"]},
        {"label": "Thread chunks", "value": stats["thread_chunks"]},
        {"label": "Latest", "value": _human_datetime(stats["latest_post_timestamp"]) or "none"},
    ]


def _twit_counts() -> dict[str, Any]:
    db_path = TWIT_DB
    stats = {"posts": 0, "comments": 0, "thread_chunks": 0, "latest_post_timestamp": ""}
    if db_path.exists():
        try:
            with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
                stats["posts"] = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
                stats["comments"] = conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0]
                stats["thread_chunks"] = conn.execute("SELECT COUNT(*) FROM thread_chunks").fetchone()[0]
                latest = conn.execute(
                    "SELECT latest_post_timestamp FROM posts WHERE latest_post_timestamp IS NOT NULL ORDER BY latest_post_timestamp DESC LIMIT 1"
                ).fetchone()
                stats["latest_post_timestamp"] = latest[0] if latest else ""
        except sqlite3.Error:
            pass
    return stats


def _ai_chat_count_summary() -> dict[str, int]:
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            payload = json.loads(ASSISTANT_USAGE_LATEST.read_text(encoding="utf-8"))
            return {"records": int(payload.get("row_count") or 0)}
        except (OSError, ValueError, TypeError):
            pass
    if ASSISTANT_LATEST_MANIFEST.exists():
        try:
            payload = json.loads(ASSISTANT_LATEST_MANIFEST.read_text(encoding="utf-8"))
            return {"records": int(payload.get("chunk_count") or 0)}
        except (OSError, ValueError, TypeError):
            pass
    if ASSISTANT_TIMELINE_RECORDS.exists():
        try:
            with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8") as handle:
                return {"records": sum(1 for line in handle if line.strip())}
        except OSError:
            pass
    return {"records": 0}


def _ai_chat_metrics(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            payload = json.loads(ASSISTANT_USAGE_LATEST.read_text(encoding="utf-8"))
            sources = {item["source"]: item["records"] for item in payload.get("sources", []) or []}
            db_stats = _ai_chat_db_stats(conn)
            return [
                {"label": "Last pull rows", "value": int(payload.get("row_count") or 0)},
                {"label": "Token receipts", "value": db_stats["token_receipts"]},
                {"label": "Provider tokens", "value": db_stats["provider_tokens"]},
                {"label": "Sources", "value": len([value for value in sources.values() if int(value or 0)])},
            ]
        except (OSError, ValueError, TypeError):
            pass
    if ASSISTANT_LATEST_MANIFEST.exists():
        try:
            payload = json.loads(ASSISTANT_LATEST_MANIFEST.read_text(encoding="utf-8"))
            brics = payload.get("assistant_bric_manifests", {}) or {}
            gpt = brics.get("palimpsest-ai-ingest-gpt-openai", {}).get("counts", {}).get("ingested_records", 0)
            claude = brics.get("palimpsest-ai-ingest-claude", {}).get("counts", {}).get("ingested_records", 0)
            return [
                {"label": "GPT/OpenAI records", "value": int(gpt or 0)},
                {"label": "Claude records", "value": int(claude or 0)},
                {"label": "Total chunks", "value": int(payload.get("chunk_count") or 0)},
            ]
        except (OSError, ValueError, TypeError):
            pass
    return [{"label": "Status", "value": "ready for local pull"}]


def _ai_chat_db_stats(conn: sqlite3.Connection | None = None) -> dict[str, int]:
    close_conn = False
    if conn is None:
        conn = db_connect()
        close_conn = True
    try:
        item_ids = [str(row["item_id"]) for row in conn.execute("SELECT item_id FROM items WHERE item_type = 'agent_session'")]
        provider_tokens = sum(_int_item_tag(conn, item_id, "token_count") for item_id in item_ids)
        source_types = {value for item_id in item_ids if (value := _str_item_tag(conn, item_id, "source_type"))}
        source_sessions = {value for item_id in item_ids if (value := _str_item_tag(conn, item_id, "thread_key"))}
        return {
            "rows": len(item_ids),
            "messages": 0,
            "token_receipts": sum(1 for item_id in item_ids if _int_item_tag(conn, item_id, "token_count")),
            "provider_tokens": provider_tokens,
            "source_types": len(source_types),
            "source_sessions": len(source_sessions),
        }
    finally:
        if close_conn:
            conn.close()


def _ai_chat_pull_stats(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    latest = _latest_ai_chat_pull_output()
    stats = _parse_ai_chat_pull_output(latest.get("stdout_tail") or "")
    db_stats = _ai_chat_db_stats(conn)
    previous = _previous_ai_chat_pull_output(exclude_action_id=str(latest.get("action_id") or ""))
    previous_stats = _parse_ai_chat_pull_output(previous.get("stdout_tail") or "")
    current_rows = int(stats.get("row_count") or 0)
    previous_rows = int(previous_stats.get("row_count") or 0)
    stats.update(
        {
            "action_id": latest.get("action_id", ""),
            "status": latest.get("status", ""),
            "created_at": latest.get("created_at", ""),
            "updated_at": latest.get("updated_at", ""),
            "duration_seconds": _duration_seconds(latest.get("created_at"), latest.get("updated_at")),
            "new_rows_since_previous_pull": current_rows - previous_rows if previous_rows else None,
            "previous_row_count": previous_rows,
            "provider_tokens": db_stats["provider_tokens"],
            "token_receipts": db_stats["token_receipts"],
            "message_rows": db_stats["messages"],
            "source_sessions": db_stats["source_sessions"],
        }
    )
    return stats


def _latest_ai_chat_pull_output() -> dict[str, Any]:
    actions = [
        _action_status(path)
        for path in ACTIONS_DIR.glob("aichat-local-pull-*.json")
    ]
    return sorted(actions, key=lambda item: str(item.get("updated_at") or ""), reverse=True)[0] if actions else {}


def _previous_ai_chat_pull_output(*, exclude_action_id: str) -> dict[str, Any]:
    actions = [
        _action_status(path)
        for path in ACTIONS_DIR.glob("aichat-local-pull-*.json")
        if path.stem != exclude_action_id
    ]
    return sorted(actions, key=lambda item: str(item.get("updated_at") or ""), reverse=True)[0] if actions else {}


def _parse_ai_chat_pull_output(text: str) -> dict[str, Any]:
    if not text.strip():
        return {}
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\})\s*$", text, re.DOTALL)
        if not match:
            return {}
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            return {}
    quality = payload.get("quality") if isinstance(payload.get("quality"), dict) else {}
    return {
        "ok": bool(payload.get("ok") and quality.get("ok", True)),
        "written": bool(payload.get("written")),
        "row_count": int(payload.get("row_count") or quality.get("row_count") or 0),
        "source_counts": quality.get("source_counts") or {item.get("source"): item.get("records") for item in payload.get("sources", []) or [] if isinstance(item, dict)},
        "record_kind_counts": quality.get("record_kind_counts") or {},
        "raw_payload_field_count": int(quality.get("raw_payload_field_count") or 0),
        "missing_model_token_rows": int(quality.get("missing_model_token_rows") or 0),
        "input_hash": str(quality.get("input_hash") or ""),
    }


def _duration_seconds(start: Any, end: Any) -> int | None:
    start_dt = _parse_datetime(start)
    end_dt = _parse_datetime(end)
    if not start_dt or not end_dt:
        return None
    return max(0, int((end_dt - start_dt).total_seconds()))


def _start_ai_chat_action(web_export_root: Path) -> tuple[int, dict[str, Any]]:
    # One-shot pull that rebuilds the v2 assistant-usage index the UI actually
    # reads. Detached and non-looping: it reads the live sources once, writes the
    # timestamped private index, then exits. The read-API cache watches
    # ASSISTANT_USAGE_LATEST, so the UI reflects the new pull on next load.
    return _start_action(
        "aichat-local-pull",
        [
            str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3"),
            str(ASSISTANT_USAGE_BUILD),
            "build",
            "--web-export-dir",
            str(web_export_root),
            "--index-root",
            str(ASSISTANT_USAGE_INDEX_ROOT),
            "--write-private",
            "--verify",
            "--json",
        ],
        ROOT / "palimpsest",
        {"web_export_dir": str(web_export_root), "index_root": str(ASSISTANT_USAGE_INDEX_ROOT), "dot47": "blocked"},
    )


def _twit_env() -> dict[str, str]:
    return {
        "PYTHONPATH": str(TWIT_ROOT / "backend" / "src"),
        "TWIT_RUNTIME_DIR": str(TWIT_RUNTIME_DIR),
        "TWIT_EXPORT_DIR": str(TWIT_EXPORT_DIR),
        "TWIT_LEGACY_SOURCE_DIR": "/Users/p/Desktop/main/xscrapin/data/manual-scroll",
    }


def _start_action(
    action_type: str,
    cmd: list[str],
    cwd: Path,
    metadata: dict[str, Any],
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    missing = [part for part in (cmd[0],) if not Path(part).exists() and "/" in part]
    if missing:
        return 400, {"error": "missing executable", "missing": missing, "command": cmd}
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    action_id = f"{action_type}-{uuid.uuid4().hex[:10]}"
    out_path = ACTIONS_DIR / f"{action_id}.out.log"
    err_path = ACTIONS_DIR / f"{action_id}.err.log"
    now = datetime.now(UTC).isoformat()
    process_env = os.environ.copy()
    if env:
        process_env.update(env)
    with out_path.open("ab") as stdout, err_path.open("ab") as stderr:
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=process_env, stdout=stdout, stderr=stderr, start_new_session=True)
    payload = {
        "action_id": action_id,
        "action_type": action_type,
        "status": "running",
        "pid": proc.pid,
        "command": cmd,
        "cwd": str(cwd),
        "created_at": now,
        "updated_at": now,
        "stdout": str(out_path),
        "stderr": str(err_path),
        "metadata": metadata,
    }
    _write_action(payload)
    return 202, payload


def _write_action(payload: dict[str, Any]) -> None:
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    (ACTIONS_DIR / f"{payload['action_id']}.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _action_status(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"action_id": path.stem, "status": "unreadable", "updated_at": ""}
    pid = payload.get("pid")
    if payload.get("status") == "running" and not _pid_alive(int(pid) if pid else None):
        payload["status"] = "finished"
        payload["updated_at"] = datetime.now(UTC).isoformat()
        _write_action(payload)
    created = _parse_datetime(payload.get("created_at"))
    updated = _parse_datetime(payload.get("updated_at"))
    payload["age_seconds"] = int((datetime.now(UTC) - created).total_seconds()) if created else None
    payload["updated_seconds_ago"] = int((datetime.now(UTC) - updated).total_seconds()) if updated else None
    payload["display_name"] = _action_display_name(str(payload.get("action_type") or payload.get("action_id") or "action"))
    for key in ("stdout", "stderr"):
        log_path = Path(str(payload.get(key) or ""))
        if log_path.exists():
            try:
                log_text = log_path.read_text(encoding="utf-8", errors="replace")
                payload[f"{key}_tail"] = log_text[-2000:]
                if key == "stdout" and str(payload.get("action_type") or "") == "meeting-extract":
                    payload["_stdout_full_for_enrichment"] = log_text
            except OSError:
                payload[f"{key}_tail"] = ""
    if str(payload.get("action_type") or "") == "meeting-extract":
        payload.update(_meeting_action_outputs(payload))
        payload.pop("_stdout_full_for_enrichment", None)
    if str(payload.get("action_type") or "") == "aichat-local-pull":
        stats = _parse_ai_chat_pull_output(payload.get("stdout_tail") or "")
        if stats:
            payload["pull_stats"] = stats
    return payload


def _meeting_action_outputs(payload: dict[str, Any]) -> dict[str, Any]:
    meeting_id = ""
    for text in (
        payload.get("_stdout_full_for_enrichment") or "",
        payload.get("stdout_tail") or "",
        json.dumps(payload.get("metadata") or {}),
    ):
        match = re.search(r"(\d{4}-\d{2}-\d{2}_screen-recording-[A-Za-z0-9_.-]+)", text)
        if match:
            meeting_id = match.group(1)
            break
    if not meeting_id:
        meeting_id = _meeting_id_from_action_source(payload)
    if not meeting_id:
        return {}
    status, detail = meeting_detail_payload(meeting_id)
    if status != 200:
        return {"meeting_id": meeting_id}
    outputs = detail.get("output_targets", [])
    compressed = next((item for item in outputs if item.get("key") == "compressed_proxy"), None)
    return {
        "meeting_id": meeting_id,
        "output_video": compressed.get("path") if compressed else "",
        "output_video_exists": bool(compressed and compressed.get("exists")),
        "output_targets": outputs,
        "artifact_summary": detail.get("artifact_summary", {}),
    }


def _meeting_id_from_action_source(payload: dict[str, Any]) -> str:
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    source = str((metadata or {}).get("source") or "")
    if not source:
        return ""
    source_slug = _slug_text(Path(source).stem)
    date_match = re.search(r"(\d{4})-(\d{2})-(\d{2})", source_slug)
    if not date_match:
        return ""
    date_prefix = "-".join(date_match.groups())
    library = MEETING_EXTRACTOR_ROOT / "library"
    if not library.exists():
        return ""
    candidates = sorted(path.name for path in library.iterdir() if path.is_dir() and path.name.startswith(f"{date_prefix}_"))
    if len(candidates) == 1:
        return candidates[0]
    for candidate in candidates:
        _, _, rest = candidate.partition("_")
        if rest and (rest in source_slug or source_slug in rest):
            return candidate
    source_digits = re.sub(r"\D+", "", source_slug)
    for candidate in candidates:
        if source_digits and source_digits in re.sub(r"\D+", "", candidate):
            return candidate
    return candidates[0] if candidates else ""


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _action_display_name(action_type: str) -> str:
    return {
        "meeting-extract": "Meeting extraction",
        "x-collect-fresh": "X collect fresh",
        "twitter-collect-fresh": "X collect fresh",
        "xscrapin-export-existing": "Legacy X export",
        "aichat-local-pull": "AI chat local pull",
    }.get(action_type, action_type.replace("-", " ").title())


def _clean_title(text: str) -> str:
    cleaned = re.sub(r"[-_]+", " ", text).strip()
    return (cleaned[:48] + "...") if len(cleaned) > 51 else (cleaned or "untitled")


def _slug_text(text: str) -> str:
    normalized = text.lower().replace("\u202f", " ").replace("\xa0", " ")
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    return normalized


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _date_param(params: dict[str, list[str]], key: str) -> date | None:
    value = (params.get(key) or [""])[0]
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _int_param(params: dict[str, list[str]], key: str, default: int) -> int:
    value = (params.get(key) or [""])[0]
    try:
        return int(value)
    except ValueError:
        return default


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Suite v1 redacted read API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(gate_source().get("ports", {}).get("read_api") or 8790))
    parser.add_argument("--reload", action="store_true", help="Restart the read API worker when local source files change")
    args = parser.parse_args()
    if args.reload:
        run_reload_loop(args.host, args.port)
        return
    ensure_database()
    start_uptime_poller()
    server = ThreadingHTTPServer((args.host, args.port), SuiteReadApiHandler)
    print(f"Suite read API listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


def reload_watch_paths() -> list[Path]:
    return [
        ROOT / "runtime/services/suite_read_api.py",
        ROOT / "suite-data-gate.json",
        PALIMPSEST_FAST_HTML,
        ROOT / "switchboard/ui/app.py",
    ]


def reload_signature(paths: list[Path]) -> tuple[tuple[str, int, int], ...]:
    signature = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            signature.append((str(path), 0, 0))
            continue
        signature.append((str(path), int(stat.st_mtime_ns), int(stat.st_size)))
    return tuple(signature)


def run_reload_loop(host: str, port: int) -> None:
    paths = reload_watch_paths()
    child: subprocess.Popen[bytes] | None = None
    stopping = False

    def stop_child() -> None:
        nonlocal child
        if child is None or child.poll() is not None:
            child = None
            return
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        child = None

    def handle_stop(signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        stop_child()
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    last_signature = reload_signature(paths)
    print(f"Suite read API reload supervisor watching {len(paths)} files", flush=True)
    while not stopping:
        if child is None or child.poll() is not None:
            child = subprocess.Popen(
                [sys.executable, str(ROOT / "runtime/services/suite_read_api.py"), "--host", host, "--port", str(port)],
                cwd=str(ROOT),
                env=os.environ.copy(),
            )
            print(f"Suite read API worker PID {child.pid}", flush=True)
        time.sleep(1)
        current_signature = reload_signature(paths)
        if current_signature != last_signature:
            print("Suite read API source changed; reloading worker", flush=True)
            stop_child()
            last_signature = current_signature


if __name__ == "__main__":
    main()
