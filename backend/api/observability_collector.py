#!/usr/bin/env python3
"""One-shot, read-only Suite observability snapshot collector."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    from backend.mother.schema import CHILD_TABLE_NAMES
except Exception:
    CHILD_TABLE_NAMES = ("aichats", "communications", "x", "maps", "charts", "switchboard", "agentops", "articles", "meetings", "youtube", "media", "notes")

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "suite-observability-snapshot-v1"


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def tail(path: Path, limit: int = 5000) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(handle.tell() - 768_000, 0))
            data = handle.read().decode("utf-8", errors="ignore")
    except OSError:
        return []
    return [line for line in data.splitlines() if line.strip()][-limit:]


def percentile(values: list[int], point: int) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return int(ordered[round((len(ordered) - 1) * point / 100)])


def route_latency(source_root: Path) -> dict[str, Any]:
    log_path = source_root / "runtime" / "logs" / "read-api.log"
    pattern = re.compile(r"^(?P<ts>\S+)\s+(?P<method>\S+)\s+(?P<path>\S+)\s+(?P<ms>\d+)ms\s+engine=(?P<engine>\S+)")
    lines = tail(log_path)
    buckets: dict[str, dict[str, Any]] = {}
    latest = ""
    for line in lines:
        match = pattern.match(line)
        if not match:
            continue
        endpoint = urlparse(match.group("path")).path or match.group("path")
        key = f"{match.group('method')} {endpoint}"
        ms = int(match.group("ms"))
        latest = max(latest, match.group("ts"))
        bucket = buckets.setdefault(key, {"method": match.group("method"), "endpoint": endpoint, "count": 0, "total_ms": 0, "max_ms": 0, "last_ms": 0, "latest_at": "", "engine": "", "_samples": []})
        bucket["count"] += 1
        bucket["total_ms"] += ms
        bucket["max_ms"] = max(bucket["max_ms"], ms)
        bucket["last_ms"] = ms
        bucket["latest_at"] = match.group("ts")
        bucket["engine"] = match.group("engine")
        bucket["_samples"].append(ms)
    endpoints = []
    for bucket in buckets.values():
        samples = bucket.pop("_samples")
        bucket["avg_ms"] = round(bucket["total_ms"] / max(bucket["count"], 1), 1)
        bucket["p50_ms"] = percentile(samples, 50)
        bucket["p95_ms"] = percentile(samples, 95)
        endpoints.append(bucket)
    endpoints.sort(key=lambda item: (item["p95_ms"], item["count"]), reverse=True)
    return {"log_path": rel(log_path, source_root), "sample_lines": len(lines), "latest_at": latest, "endpoints": endpoints[:40]}


def db_config(source_root: Path) -> dict[str, Any]:
    return load_json(source_root / "runtime" / "suite-db.json", {"engine": "sqlite", "sqlite_path": "runtime/db/suite-v1.5.sqlite3"})


def psql_rows(pg: dict[str, Any], sql: str, columns: list[str]) -> tuple[list[dict[str, Any]], str]:
    if not shutil.which("psql"):
        return [], "psql not found"
    env = {**os.environ, "PGPASSWORD": str(pg.get("password") or ""), "PGOPTIONS": "-c default_transaction_read_only=on -c statement_timeout=5000"}
    cmd = ["psql", "-X", "-q", "-t", "-A", "-F", "\t", "-h", str(pg.get("host") or "127.0.0.1"), "-p", str(pg.get("port") or 5432), "-U", str(pg.get("user") or ""), "-d", str(pg.get("dbname") or ""), "-c", sql]
    proc = subprocess.run(cmd, text=True, capture_output=True, env=env, timeout=10)
    if proc.returncode != 0:
        return [], " ".join(proc.stderr.strip().split())[:220]
    rows = []
    for line in proc.stdout.splitlines():
        if line.strip():
            parts = line.split("\t")
            rows.append({column: parts[index] if index < len(parts) else "" for index, column in enumerate(columns)})
    return rows, ""


def pg_snap(source_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    cfg = db_config(source_root)
    if str(cfg.get("engine") or "sqlite").lower() != "postgres":
        return {"engine": "sqlite", "read": False, "reason": "engine is not postgres"}, [], []
    pg = cfg.get("postgres") or {}
    table_sql = "SELECT c.relname,COALESCE(s.n_live_tup,c.reltuples)::bigint,pg_total_relation_size(c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_stat_user_tables s ON s.relid=c.oid WHERE n.nspname='public' AND c.relkind='r' ORDER BY pg_total_relation_size(c.oid) DESC"
    table_rows, table_error = psql_rows(pg, table_sql, ["table", "rows", "bytes"])
    ext_rows, ext_error = psql_rows(pg, "SELECT 1 FROM pg_extension WHERE extname='pg_stat_statements'", ["exists"])
    statement_rows: list[dict[str, Any]] = []
    statement_error = ext_error
    if ext_rows:
        stmt_sql = "SELECT queryid,calls,round(total_exec_time::numeric,1),round(mean_exec_time::numeric,1),rows,left(regexp_replace(query,'\\s+',' ','g'),220) FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 15"
        statement_rows, statement_error = psql_rows(pg, stmt_sql, ["queryid", "calls", "total_ms", "mean_ms", "rows", "sample_query"])
    query_stats = {"engine": "postgres", "read": bool(ext_rows and not statement_error), "pg_stat_statements_available": bool(ext_rows), "error": statement_error, "top_statements": statement_rows}
    tables = [{"table": row["table"], "rows": int(float(row["rows"] or 0)), "bytes": int(row["bytes"] or 0)} for row in table_rows]
    return query_stats, tables, ([] if not table_error else [{"table": "_catalog", "error": table_error}])


def sqlite_tables(source_root: Path) -> list[dict[str, Any]]:
    cfg = db_config(source_root)
    db_path = source_root / str(cfg.get("sqlite_path") or "runtime/db/suite-v1.5.sqlite3")
    if not db_path.exists():
        return [{"table": "_sqlite", "error": f"missing {rel(db_path, source_root)}", "rows": 0, "bytes": 0}]
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        names = [row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        try:
            sizes = {row["name"]: int(row["bytes"] or 0) for row in conn.execute("SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name")}
        except sqlite3.Error:
            sizes = {}
        rows = []
        for name in names:
            try:
                count = int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] or 0)
            except sqlite3.Error:
                count = 0
            rows.append({"table": name, "rows": count, "bytes": sizes.get(name, 0)})
        return sorted(rows, key=lambda item: item["bytes"], reverse=True)


def orphan_counts(source_root: Path, tables: list[str]) -> list[dict[str, Any]]:
    cfg = db_config(source_root)
    if str(cfg.get("engine") or "").lower() == "postgres":
        pg = cfg.get("postgres") or {}
        rows = []
        for table in CHILD_TABLE_NAMES:
            if table in tables:
                data, error = psql_rows(pg, f'SELECT COUNT(*) FROM "{table}" c LEFT JOIN palimpsest p ON p.palimpsest_id=c.palimpsest_id WHERE p.palimpsest_id IS NULL', ["orphans"])
                rows.append({"table": table, "orphan_count": int(data[0]["orphans"] or 0) if data else None, "error": error})
        return rows
    db_path = source_root / str(cfg.get("sqlite_path") or "runtime/db/suite-v1.5.sqlite3")
    if not db_path.exists():
        return []
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        out = []
        for table in CHILD_TABLE_NAMES:
            try:
                count = conn.execute(f'SELECT COUNT(*) FROM "{table}" c LEFT JOIN palimpsest p ON p.palimpsest_id=c.palimpsest_id WHERE p.palimpsest_id IS NULL').fetchone()[0]
                out.append({"table": table, "orphan_count": int(count or 0), "error": ""})
            except sqlite3.Error as exc:
                out.append({"table": table, "orphan_count": None, "error": str(exc)[:160]})
        return out


def file_fact(path: Path, root: Path) -> dict[str, Any]:
    stat = path.stat() if path.exists() else None
    return {"path": rel(path, root), "exists": bool(stat), "bytes": stat.st_size if stat else 0, "mtime": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat() if stat else ""}


def source_lanes(source_root: Path) -> dict[str, Any]:
    gate = load_json(source_root / "suite-data-gate.json", {})
    version = str(gate.get("suite_version") or "1.5")
    actions = []
    for path in sorted((source_root / "runtime" / "actions").glob("*.json")):
        data = load_json(path, {})
        action_id = str(data.get("action_id") or path.stem)
        actions.append({"key": re.sub(r"[^a-z0-9]", "", action_id.lower()), "status": str(data.get("status") or data.get("state") or ""), "updated_at": str(data.get("updated_at") or data.get("completed_at") or data.get("created_at") or ""), "path": rel(path, source_root)})
    now = datetime.now(UTC)
    lanes = []
    for root_key, root_info in (gate.get("root_items") or {}).items():
        for lane_id, lane in (root_info.get("lanes") or {}).items():
            files = [file_fact(source_root / str(item).replace("{suite_version}", version), source_root) for item in lane.get("materialized_files", [])]
            lane_actions = []
            for action in lane.get("actions", []):
                target = re.sub(r"[^a-z0-9]", "", str(action.get("action_id") or "").lower())
                lane_actions.extend(row for row in actions if target and row["key"].startswith(target))
            lane_actions.sort(key=lambda row: row["updated_at"], reverse=True)
            last_ok = next((row["updated_at"] for row in lane_actions if row["status"] in {"finished", "succeeded", "success", "live"}), "")
            last_fail = next((row["updated_at"] for row in lane_actions if row["status"] in {"failed", "error", "blocked"}), "")
            accessible = any(item["exists"] for item in files) or bool(lane_actions)
            blocker = str(lane.get("blocker") or "")
            state = str(lane.get("state") or root_info.get("state") or "")
            status = "live" if accessible and state == "live" and not last_fail else "lagging" if accessible else "not_machine_accessible"
            status = ("degraded" if accessible else "blocked") if blocker else status
            lag_seconds = None
            if last_ok:
                try:
                    lag_seconds = int((now - datetime.fromisoformat(last_ok)).total_seconds())
                except ValueError:
                    pass
            lanes.append({"source_lane_id": f"{root_key}.{lane_id}", "source_family": root_key, "gate_state": state, "status": status, "machine_accessible": accessible, "blocker": blocker, "last_success_at": last_ok, "last_failure_at": last_fail, "lag_seconds": lag_seconds, "materialized_files": files, "action_count": len(lane_actions), "latest_action_status": lane_actions[0]["status"] if lane_actions else ""})
    return {"gate_path": "suite-data-gate.json", "lanes": lanes}


def process_snapshot(source_root: Path) -> dict[str, Any]:
    rows = []
    for path in sorted((source_root / "runtime").glob("**/*.pid")):
        pid = path.read_text(errors="ignore").strip().splitlines()[0] if path.exists() else ""
        if not pid.isdigit():
            continue
        proc = subprocess.run(["ps", "-p", pid, "-o", "pid=,pcpu=,rss=,etime=,command="], text=True, capture_output=True, timeout=5)
        parts = proc.stdout.strip().split(None, 4) if proc.returncode == 0 and proc.stdout.strip() else []
        rows.append({"pid_file": rel(path, source_root), "pid": int(pid), "live": bool(parts), "pcpu": parts[1] if len(parts) > 1 else "", "rss_kb": parts[2] if len(parts) > 2 else "", "etime": parts[3] if len(parts) > 3 else "", "command": parts[4][:220] if len(parts) > 4 else ""})
    return {"processes": rows}


def append_jsonl(output_root: Path, kind: str, data: Any, generated_at: str, source_root: Path) -> Path:
    path = output_root / "runtime" / "observability" / f"{kind}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"schema_version": SCHEMA, "kind": kind, "generated_at": generated_at, "source_root": str(source_root), "data": data}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", default=os.environ.get("SUITE_OBSERVABILITY_SOURCE_ROOT", str(ROOT)))
    parser.add_argument("--output-root", default=str(ROOT))
    args = parser.parse_args()
    source_root = Path(args.source_root).expanduser().resolve()
    output_root = Path(args.output_root).expanduser().resolve()
    generated_at = datetime.now(UTC).isoformat()
    query_stats, pg_tables, pg_errors = pg_snap(source_root)
    tables = pg_tables or sqlite_tables(source_root)
    table_names = [str(row.get("table") or "") for row in tables]
    snapshots = {
        "route_latency": route_latency(source_root),
        "db_queries": query_stats,
        "table_storage": {"tables": tables, "catalog_errors": pg_errors, "orphan_counts": orphan_counts(source_root, table_names)},
        "source_lanes": source_lanes(source_root),
        "system_processes": process_snapshot(source_root),
    }
    paths = {kind: rel(append_jsonl(output_root, kind, data, generated_at, source_root), output_root) for kind, data in snapshots.items()}
    summary = {"generated_at": generated_at, "output_paths": paths, "route_endpoints": len(snapshots["route_latency"]["endpoints"]), "tables": len(tables), "source_lanes": len(snapshots["source_lanes"]["lanes"]), "pg_stat_statements_read": bool(query_stats.get("read"))}
    append_jsonl(output_root, "collector_runs", summary, generated_at, source_root)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
