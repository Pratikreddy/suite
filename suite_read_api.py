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
from collections import Counter
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from suite_bootstrap import agent_ops_file_status, ensure_install_layout


ROOT = Path(__file__).resolve().parent
GATE_PATH = ROOT / "suite-data-gate.json"
PROJECT_TREE_PATH = ROOT / "switchboard" / "switchboard" / "evidence" / "project-tree-projection.json"
BRIC_REGISTRY_PATH = ROOT / "switchboard" / "switchboard" / "evidence" / "brick-registry.json"
MEETINGS_PATH = ROOT / "sysdocs" / "documentation" / "2026-06-01-suite-v1-meeting-library-full-sweep.json"
SOURCE_REFS_PATH = ROOT / "sysdocs" / "documentation" / "2026-06-01-suite-v1-local-source-ref-index.json"
SCHEMA_VERSION = "suite-node-read-api-v1"
LANE_SCHEMA_VERSION = "suite-lane-status-v1"
NODE_ID = "suite-v1-local-manager"
NODE_TYPE = "manager"
PRIVACY_DEFAULT = "private"
DEFAULT_STORAGE = {"engine": "sqlite", "path": "runtime/suite-v1.sqlite3"}
PAYLOAD_SOURCES = {
    "suite_data_gate": GATE_PATH,
    "project_tree": PROJECT_TREE_PATH,
    "bric_registry": BRIC_REGISTRY_PATH,
    "meetings": MEETINGS_PATH,
    "source_refs": SOURCE_REFS_PATH,
}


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
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        _create_schema(conn)
        _clear_rows(conn)
        _insert_meta(conn, cfg)
        _insert_lanes(conn, cfg)
        _insert_payloads(conn, cfg)


def _db_is_stale(db_path: Path, cfg: dict[str, Any]) -> bool:
    if not db_path.exists():
        return True
    source_paths = {GATE_PATH, *PAYLOAD_SOURCES.values()}
    for root in (cfg.get("root_items", {}) or {}).values():
        for relative in root.get("materialized_files", []) or []:
            source_paths.add(ROOT / relative)
        for lane in (root.get("lanes", {}) or {}).values():
            for relative in lane.get("materialized_files", []) or []:
                source_paths.add(ROOT / relative)
    db_mtime = db_path.stat().st_mtime
    return any(path.exists() and path.stat().st_mtime > db_mtime for path in source_paths)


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


def _clear_rows(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM meta")
    conn.execute("DELETE FROM lanes")
    conn.execute("DELETE FROM payloads")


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
    conn = sqlite3.connect(database_path())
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
        activities = meeting_activities_from_db(conn)
        refs = source_refs_from_db(conn)
        streams = [
            {"key": "meeting", "plain_name": "Meetings", "count": len(activities), "dated": True},
            {"key": "x", "plain_name": "Posts (X)", "count": ref_num(refs, "x-archive"), "dated": False},
            {"key": "reservoir", "plain_name": "Reservoir", "count": ref_num(refs, "personal-reservoir"), "dated": False},
            {"key": "timeline", "plain_name": "Timeline rows", "count": ref_num(refs, "timeline-records"), "dated": False},
            {"key": "rag", "plain_name": "RAG sources", "count": ref_num(refs, "rag-source-manifest"), "dated": False},
        ]
        return {
            **_node_meta(conn, payload_row(conn, "source_refs")),
            "streams": streams,
            "freshness": {
                "meetings": payload_row(conn, "meetings")["freshness"],
                "source_refs": payload_row(conn, "source_refs")["freshness"],
            },
        }


def activities_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    with db_connect() as conn:
        activities = meeting_activities_from_db(conn)
        start = _date_param(params, "from")
        end = _date_param(params, "to")
        if start:
            activities = [item for item in activities if date.fromisoformat(item["date"]) >= start]
        if end:
            activities = [item for item in activities if date.fromisoformat(item["date"]) <= end]
        row = payload_row(conn, "meetings")
        return {**_node_meta(conn, row), "activities": activities, "freshness": row["freshness"]}


def calendar_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    with db_connect() as conn:
        today = date.today()
        year = _int_param(params, "year", today.year)
        month = _int_param(params, "month", today.month)
        _, days_in_month = cal.monthrange(year, month)
        counts = Counter(item["date"] for item in meeting_activities_from_db(conn))
        day_counts: dict[str, dict[str, int]] = {}
        for day in range(1, days_in_month + 1):
            key = date(year, month, day).isoformat()
            n = counts.get(key, 0)
            if n:
                day_counts[key] = {"meeting": n}
        row = payload_row(conn, "meetings")
        return {**_node_meta(conn, row), "year": year, "month": month, "day_counts": day_counts, "freshness": row["freshness"]}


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
                "actions": _held_actions(["scan_desktop", "record", "add_path"]),
            },
            "x": {
                "plain_what": "X/Twitter and private reservoir counts. Raw row text stays private.",
                "metrics": [
                    {"label": "Posts", "value": ref_num(refs, "x-archive")},
                    {"label": "Reservoir notes", "value": ref_num(refs, "personal-reservoir")},
                    {"label": "RAG sources", "value": ref_num(refs, "rag-source-manifest")},
                ],
                "actions": _held_actions(["scrape_sync_x"]),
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
                "metrics": [{"label": "Status", "value": "pending backend"}],
                "actions": _held_actions(["local_pull", "dot47_pull", "add_export_root"]),
            },
        }
        if tool not in tools:
            return {"error": "unknown tool", "tool": tool}
        row = payload_row(conn, "source_refs")
        return {**_node_meta(conn, row), "tool": tool, **tools[tool], "freshness": row["freshness"]}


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


def meeting_activities_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    records = (payload_row(conn, "meetings")["payload"] or {"records": []}).get("records", [])
    activities: list[dict[str, Any]] = []
    for record in records:
        meeting_id = str(record.get("meeting_id") or "")
        try:
            event_date = date.fromisoformat(meeting_id[:10])
        except ValueError:
            continue
        artifact_summary = record.get("artifact_summary", {}) or {}
        activities.append(
            {
                "date": event_date.isoformat(),
                "stream": "meeting",
                "title": _clean_title(meeting_id[11:]),
                "detail": f"{artifact_summary.get('artifact_count', 0)} artifacts",
                "status": str(record.get("status", "")).replace("_", " "),
            }
        )
    return sorted(activities, key=lambda item: item["date"])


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
        "lane_totals": totals,
        "lane_summary": lane_status.get("lane_summary", {}),
        "lanes": lane_rows,
        "bric_summary": {
            key: brics.get("summary", {}).get(key)
            for key in ("brick_count", "registered_bric_count", "branch_event_count", "code_backed_bric_count", "stale_count")
        },
        "storage": health.get("storage", DEFAULT_STORAGE),
    }


def service_uptime_rows() -> list[dict[str, Any]]:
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
            }
        )
    return rows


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
            "</tr>"
        )
    totals = payload["lane_totals"]
    brics = payload["bric_summary"]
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
    <thead><tr><th>Service</th><th>Port</th><th>PID</th><th>Status</th><th>24h uptime bar</th><th>Uptime</th></tr></thead>
    <tbody>{''.join(service_rows)}</tbody>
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
    try:
        result = subprocess.run(["ps", "-p", str(pid), "-o", "etimes="], check=True, capture_output=True, text=True)
        return max(0, int(result.stdout.strip() or "0"))
    except Exception:
        return 0


def _format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "0s"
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


def build_response(path: str, params: dict[str, list[str]] | None = None) -> tuple[int, dict[str, Any]]:
    params = params or {}
    if path in {"/api", "/api/health"}:
        return 200, health_payload()
    if path == "/api/status":
        return 200, status_payload()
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
    if path == "/api/palimpsest/calendar":
        return 200, calendar_payload(params)
    if path.startswith("/api/palimpsest/tool/"):
        return 200, tool_payload(path.rsplit("/", 1)[-1])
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
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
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
    server = ThreadingHTTPServer((args.host, args.port), SuiteReadApiHandler)
    print(f"Suite read API listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
