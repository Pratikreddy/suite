#!/usr/bin/env python3
"""Suite v1 read API.

Small stdlib HTTP server for the current Suite v1 UI. JSON files are import
sources only; request handlers serve lane status and materialized projections
from the local SQLite database.
"""

from __future__ import annotations

import argparse
import calendar as cal
import html
import json
import os
import re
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
from urllib.parse import parse_qs, urlparse

from suite_bootstrap import agent_ops_file_status, ensure_install_layout


ROOT = Path(__file__).resolve().parent
for package_root in (ROOT / "palimpsest", ROOT / "switchboard"):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))
GATE_PATH = ROOT / "suite-data-gate.json"
PROJECT_TREE_PATH = ROOT / "switchboard" / "switchboard" / "evidence" / "project-tree-projection.json"
BRIC_REGISTRY_PATH = ROOT / "switchboard" / "switchboard" / "evidence" / "brick-registry.json"
MEETINGS_PATH = ROOT / "sysdocs" / "documentation" / "2026-06-01-suite-v1-meeting-library-full-sweep.json"
MEETING_EXTRACTOR_ROOT = ROOT / "palimpsest" / "meeting-extractor"
MEETING_INDEX_PATH = MEETING_EXTRACTOR_ROOT / "state" / "meetings_index.json"
SOURCE_REFS_PATH = ROOT / "sysdocs" / "documentation" / "2026-06-01-suite-v1-local-source-ref-index.json"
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
LOC_EXCLUDED_PARTS = frozenset({".git", "__pycache__", ".pytest_cache", "archive", "logs", "runtime"})
UPTIME_RETENTION_DAYS = 7
UPTIME_POLL_SECONDS = 60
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
    ensure_install_layout(ROOT)
    cfg = gate_source()
    db_path = database_path(cfg)
    if not _db_is_stale(db_path, cfg):
        return
    with DB_WRITE_LOCK:
        if not _db_is_stale(db_path, cfg):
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


def _db_is_stale(db_path: Path, cfg: dict[str, Any]) -> bool:
    if not db_path.exists():
        return True
    if _db_missing_table(db_path, "code_metrics") or _db_missing_columns(db_path, "code_metrics", {"lane_key"}):
        return True
    if _db_missing_table(db_path, "uptime_samples") or _db_missing_table(db_path, "timeline_activities"):
        return True
    if _db_missing_columns(
        db_path,
        "timeline_activities",
        {
            "event_at",
            "source_path",
            "source_record_id",
            "open_target",
            "external_url",
            "collected_at",
            "tags_json",
            "token_count",
            "input_token_count",
            "output_token_count",
            "tool_token_count",
            "thinking_token_count",
            "other_token_count",
            "word_count",
            "model",
            "message_count",
            "is_archived",
            "token_source",
            "source_type",
            "record_kind",
            "role",
            "model_source",
        },
    ):
        return True
    source_paths = {GATE_PATH, ROOT / "suite_read_api.py", ROOT / "palimpsest/ui/app.py", MEETING_INDEX_PATH, *PAYLOAD_SOURCES.values()}
    for external in (TWIT_DB, ASSISTANT_TIMELINE_RECORDS, ASSISTANT_USAGE_LATEST):
        if external.exists():
            source_paths.add(external)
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


def _create_schema(conn: sqlite3.Connection) -> None:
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
        CREATE TABLE IF NOT EXISTS timeline_activities(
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
            model_source TEXT NOT NULL DEFAULT ''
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
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_activities_date ON timeline_activities(event_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_activities_stream_date ON timeline_activities(stream,event_date)")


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
    conn.execute("DELETE FROM timeline_activities")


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


def _insert_timeline_activities(conn: sqlite3.Connection) -> None:
    rows = _activity_rows_from_sources(conn)
    conn.executemany(
        """
        INSERT INTO timeline_activities(
            event_date,event_at,stream,title,detail,status,source_ref,source_path,
            source_record_id,open_target,external_url,collected_at,tags_json,token_count,
            input_token_count,output_token_count,tool_token_count,thinking_token_count,other_token_count,word_count,
            model,message_count,is_archived,token_source,source_type
            ,record_kind,role,model_source
        )
        VALUES(
            :date,:event_at,:stream,:title,:detail,:status,:source_ref,:source_path,
            :source_record_id,:open_target,:external_url,:collected_at,:tags_json,:token_count,
            :input_token_count,:output_token_count,:tool_token_count,:thinking_token_count,:other_token_count,:word_count,
            :model,:message_count,:is_archived,:token_source,:source_type
            ,:record_kind,:role,:model_source
        )
        """,
        rows,
    )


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


def streams_payload() -> dict[str, Any]:
    with db_connect() as conn:
        stream_counts = {
            str(row["stream"]): int(row["count"] or 0)
            for row in conn.execute("SELECT stream, COUNT(*) AS count FROM timeline_activities GROUP BY stream")
        }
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
        rows = list(
            conn.execute(
                """
                SELECT event_date, stream,
                       SUM(token_count) AS tokens,
                       SUM(input_token_count) AS input_tokens,
                       SUM(output_token_count) AS output_tokens,
                       SUM(tool_token_count) AS tool_tokens,
                       SUM(thinking_token_count) AS thinking_tokens,
                       SUM(other_token_count) AS other_tokens,
                       SUM(input_token_count + output_token_count + tool_token_count) AS component_tokens,
                       SUM(word_count) AS words,
                       COUNT(*) AS rows
                FROM timeline_activities
                WHERE stream = 'ai_chat'
                GROUP BY event_date, stream
                ORDER BY event_date
                """
            )
        )
        daily = [
            {
                "date": row["event_date"],
                "stream": row["stream"],
                "tokens": int(row["tokens"] or 0),
                "input_tokens": int(row["input_tokens"] or 0),
                "output_tokens": int(row["output_tokens"] or 0),
                "tool_tokens": int(row["tool_tokens"] or 0),
                "thinking_tokens": int(row["thinking_tokens"] or 0),
                "other_tokens": int(row["other_tokens"] or 0),
                "component_tokens": int(row["component_tokens"] or 0),
                "token_balance": int(row["tokens"] or 0) - int(row["component_tokens"] or 0),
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
                "metrics": _ai_chat_metrics(),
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
    if path == "/api/palimpsest/actions/x/sync":
        return _start_action(
            "x-collect-fresh",
            [str(TWIT_PYTHON), "-m", "twit", "collect", "fresh", "--max-posts", "100"],
            TWIT_ROOT,
            {"source": "twit", "tool_root": str(TWIT_ROOT)},
            env=_twit_env(),
        )
    if path == "/api/palimpsest/actions/aichat/local-pull":
        return _start_ai_chat_action(Path.home() / "Downloads")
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
                **token_fields,
            }
        )
    return normalized


def all_palimpsest_activities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = list(
        conn.execute(
            """
            SELECT event_date AS date, stream, title, detail, status, source_ref
                 , event_at, source_path, source_record_id, open_target, external_url, collected_at, tags_json, token_count
                 , input_token_count, output_token_count, tool_token_count, thinking_token_count, other_token_count, word_count
                 , model, message_count, is_archived, token_source, source_type, record_kind, role, model_source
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
    payload = status_payload()
    lane_rows = []
    for root, counts in payload["lane_summary"].items():
        lane_rows.append(
            "<tr>"
            f"<td>{html.escape(root)}</td>"
            f"<td>{counts.get('live', 0)}</td>"
            f"<td>{counts.get('partial', 0)}</td>"
            f"<td>{counts.get('hold', 0)}</td>"
            f"<td>{counts.get('total', 0)}</td>"
            "</tr>"
        )
    lane_detail_rows = []
    for item in payload.get("lanes", []):
        blocker = item.get("blocker") or item.get("make_running_action") or ""
        lane_detail_rows.append(
            "<tr>"
            f"<td>{html.escape(str(item.get('root_label') or item.get('root_key') or ''))}</td>"
            f"<td>{html.escape(str(item.get('label') or item.get('lane_key') or ''))}</td>"
            f"<td>{html.escape(str(item.get('state') or ''))}</td>"
            f"<td>{'yes' if item.get('running') else 'no'}</td>"
            f"<td>{html.escape(str(item.get('exposure_state') or ''))}</td>"
            f"<td>{html.escape(str(blocker))}</td>"
            "</tr>"
        )
    service_rows = []
    for service in payload["services"]:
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
    source_mode_rows = []
    for key, mode in payload.get("source_modes", {}).items():
        source_mode_rows.append(
            "<tr>"
            f"<td>{html.escape(str(key))}</td>"
            f"<td>{html.escape(str(mode))}</td>"
            "</tr>"
        )
    code_rows = []
    code_payload = payload["code_lines"]
    for product, counts in code_payload["products"].items():
        code_rows.append(
            "<tr>"
            f"<td>{html.escape(product)}</td>"
            f"<td>{counts.get('backend', 0)}</td>"
            f"<td>{counts.get('frontend', 0)}</td>"
            f"<td>{counts.get('operations', 0)}</td>"
            f"<td>{counts.get('manager', 0)}</td>"
            f"<td>{counts.get('total', 0)}</td>"
            "</tr>"
        )
    lane_code_rows = []
    for product, lanes_for_product in code_payload["lanes_by_product"].items():
        for lane_key, counts in lanes_for_product.items():
            lane_code_rows.append(
                "<tr>"
                f"<td>{html.escape(product)}</td>"
                f"<td>{html.escape(lane_key)}</td>"
                f"<td>{counts.get('backend', 0)}</td>"
                f"<td>{counts.get('frontend', 0)}</td>"
                f"<td>{counts.get('operations', 0)}</td>"
                f"<td>{counts.get('manager', 0)}</td>"
                f"<td>{counts.get('total', 0)}</td>"
                "</tr>"
            )
    totals = payload["lane_totals"]
    brics = payload["bric_summary"]
    code_totals = code_payload["global"]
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
    h1,h2 {{ margin:0 0 12px; }}
    .muted {{ color:#9aa4b2; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin:18px 0; }}
    .card {{ border:1px solid #273142; border-radius:8px; padding:14px; background:#111827; }}
    .metric {{ font-size:30px; font-weight:700; margin-top:4px; }}
    table {{ width:100%; border-collapse:collapse; margin:10px 0 22px; }}
    th,td {{ text-align:left; border-bottom:1px solid #273142; padding:9px 8px; vertical-align:middle; }}
    th {{ color:#9aa4b2; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .pill {{ display:inline-block; border-radius:999px; padding:2px 9px; font-size:12px; border:1px solid #4b5563; }}
    .pill.up {{ color:#22c55e; background:#22c55e22; border-color:#22c55e66; }}
    .pill.down {{ color:#eab308; background:#eab30822; border-color:#eab30866; }}
    .bar {{ width:100%; height:12px; border-radius:999px; background:#1f2937; overflow:hidden; }}
    .bar span {{ display:block; height:100%; background:#22c55e; }}
    a {{ color:#93c5fd; }}
  </style>
</head>
<body>
<main>
  <h1>Suite Status</h1>
  <p class="muted">Served by the read API on port 8790. JSON contracts remain under <code>/api/*</code>.</p>
  <section class="grid">
    <div class="card"><div class="muted">Total bric lanes</div><div class="metric">{totals['total']}</div></div>
    <div class="card"><div class="muted">Live</div><div class="metric">{totals['live']}</div></div>
    <div class="card"><div class="muted">Partial</div><div class="metric">{totals['partial']}</div></div>
    <div class="card"><div class="muted">Hold</div><div class="metric">{totals['hold']}</div></div>
    <div class="card"><div class="muted">Bric Board</div><div class="metric">{brics.get('brick_count', 0)}</div></div>
  </section>
  <h2>Uptime</h2>
  <table>
    <thead><tr><th>Service</th><th>Port</th><th>PID</th><th>Status</th><th>24h uptime bar</th><th>Uptime</th><th>7d logged</th></tr></thead>
    <tbody>{''.join(service_rows)}</tbody>
  </table>
  <h2>Data Sources</h2>
  <table>
    <thead><tr><th>Section</th><th>Source</th></tr></thead>
    <tbody>{''.join(source_mode_rows)}</tbody>
  </table>
  <h2>Code Lines</h2>
  <table>
    <thead><tr><th>Product</th><th>Backend</th><th>Frontend</th><th>Ops</th><th>Manager</th><th>Total</th></tr></thead>
    <tbody>{''.join(code_rows)}</tbody>
    <tfoot><tr><th>Global</th><th>{code_totals['backend']}</th><th>{code_totals['frontend']}</th><th>{code_totals['operations']}</th><th>{code_totals['manager']}</th><th>{code_totals['total']}</th></tr></tfoot>
  </table>
  <h2>Code Lines By Lane</h2>
  <table>
    <thead><tr><th>Product</th><th>Lane</th><th>Backend</th><th>Frontend</th><th>Ops</th><th>Manager</th><th>Total</th></tr></thead>
    <tbody>{''.join(lane_code_rows)}</tbody>
  </table>
  <h2>Lane Summary</h2>
  <table>
    <thead><tr><th>Root</th><th>Live</th><th>Partial</th><th>Hold</th><th>Total</th></tr></thead>
    <tbody>{''.join(lane_rows)}</tbody>
  </table>
  <h2>Suite Lanes</h2>
  <table>
    <thead><tr><th>Root</th><th>Lane</th><th>State</th><th>Running</th><th>Exposure</th><th>Blocker / Next Action</th></tr></thead>
    <tbody>{''.join(lane_detail_rows)}</tbody>
  </table>
  <p class="muted">API: <a href="/api/health">health</a> · <a href="/api/status">status JSON</a> · <a href="/api/lanes">lanes</a> · <a href="/api/switchboard/bric-board">Bric Board</a></p>
</main>
</body>
</html>"""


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


def build_response(path: str, params: dict[str, list[str]] | None = None) -> tuple[int, dict[str, Any]]:
    params = params or {}
    if path in {"/api", "/api/health"}:
        return 200, health_payload()
    if path == "/api/status":
        return 200, status_payload()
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
    if path == "/api/palimpsest/streams":
        return 200, streams_payload()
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
        if parsed.path in {"/", "/status"}:
            self._write_html(200, status_page_html())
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

    def _write_headers(self) -> None:
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:8787")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")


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
        {"label": "Latest", "value": stats["latest_post_timestamp"] or "none"},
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


def _ai_chat_metrics() -> list[dict[str, Any]]:
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            payload = json.loads(ASSISTANT_USAGE_LATEST.read_text(encoding="utf-8"))
            sources = {item["source"]: item["records"] for item in payload.get("sources", []) or []}
            return [
                {"label": "Codex local records", "value": int(sources.get("Codex local", 0))},
                {"label": "Claude local records", "value": int(sources.get("Claude local", 0))},
                {"label": "Total usage rows", "value": int(payload.get("row_count") or 0)},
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
    args = parser.parse_args()
    ensure_database()
    start_uptime_poller()
    server = ThreadingHTTPServer((args.host, args.port), SuiteReadApiHandler)
    print(f"Suite read API listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
