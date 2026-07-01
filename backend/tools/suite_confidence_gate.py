#!/usr/bin/env python3
"""Live Suite confidence gate.

This is intentionally not a unit test. It checks the running Suite stack and
the live Postgres data contract in the same shape a human/operator or MCP
harness would care about.

Default mode prints JSON and exits 0 so it can be used for reports. Use
`--strict` to make any NO PASS gate exit non-zero.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import db as suite_db  # noqa: E402
from backend.mother.schema import CHILD_TABLE_ID_COLUMNS, CHILD_TABLE_NAMES  # noqa: E402
from backend.sync import action_queue, manager, palimpsest_projection  # noqa: E402


API = "http://127.0.0.1:8790"

TOOL_ENDPOINT = {
    "aichats": "aichat",
    "x": "x",
    "meetings": "meeting",
    "switchboard": "switchboard",
    "agentops": "agentops",
    "maps": "maps",
    "charts": "charts",
    "articles": "articles",
    "youtube": "youtube",
    "notes": "notes",
    "media": "media",
    "communications": "communications",
    "finances": "finance",
}


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def http_json(path: str, *, timeout: float = 20.0) -> tuple[int, dict[str, Any], float, str]:
    url = path if path.startswith("http") else f"{API}{path}"
    started = time.perf_counter()
    try:
        with urlopen(url, timeout=timeout) as response:  # noqa: S310 - local read-only probe
            payload = json.loads(response.read().decode("utf-8"))
            return int(response.status), payload, round((time.perf_counter() - started) * 1000, 2), ""
    except HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {}
        return int(exc.code), payload, round((time.perf_counter() - started) * 1000, 2), str(exc)
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        return 0, {}, round((time.perf_counter() - started) * 1000, 2), str(exc)[:500]


def table_counts(conn: Any, table: str) -> dict[str, Any]:
    pk = CHILD_TABLE_ID_COLUMNS[table]
    qtable = quote_ident(table)
    qpk = quote_ident(pk)
    total = int(conn.execute(f"SELECT COUNT(*) AS n FROM {qtable}").fetchone()["n"] or 0)
    distinct_fathers = int(
        conn.execute(f"SELECT COUNT(DISTINCT palimpsest_id) AS n FROM {qtable} WHERE COALESCE(palimpsest_id,'')<>''").fetchone()["n"]
        or 0
    )
    orphans = int(
        conn.execute(
            f"""
            SELECT COUNT(*) AS n
            FROM {qtable} c
            LEFT JOIN palimpsest p ON p.palimpsest_id=c.palimpsest_id
            WHERE p.palimpsest_id IS NULL
            """
        ).fetchone()["n"]
        or 0
    )
    duplicate_pk_groups = int(
        conn.execute(
            f"""
            SELECT COUNT(*) AS n
            FROM (
              SELECT {qpk}
              FROM {qtable}
              GROUP BY {qpk}
              HAVING COUNT(*) > 1
            ) d
            """
        ).fetchone()["n"]
        or 0
    )
    missing_required = int(
        conn.execute(
            f"""
            SELECT COUNT(*) AS n
            FROM {qtable}
            WHERE COALESCE({qpk},'')=''
               OR COALESCE(palimpsest_id,'')=''
               OR COALESCE(row_type,'')=''
               OR COALESCE(source_lane_id,'')=''
               OR COALESCE(source_record_id,'')=''
            """
        ).fetchone()["n"]
        or 0
    )
    return {
        "child_rows": total,
        "distinct_palimpsest_fathers": distinct_fathers,
        "duplicate_pk_groups": duplicate_pk_groups,
        "missing_required": missing_required,
        "orphans": orphans,
        "shape": "empty" if total == 0 else ("one_to_one" if total == distinct_fathers else "compressed_many_to_one"),
        "pass": duplicate_pk_groups == 0 and missing_required == 0 and orphans == 0,
    }


def child_table_gate() -> dict[str, Any]:
    with suite_db.connect_postgres() as conn:
        tables = {table: table_counts(conn, table) for table in CHILD_TABLE_NAMES}
    failed = [name for name, item in tables.items() if not item.get("pass")]
    return {
        "gate": "child_mother_father_identity",
        "status": "PASS" if not failed else "NO PASS",
        "failed_tables": failed,
        "tables": tables,
    }


def projection_gate() -> dict[str, Any]:
    result = palimpsest_projection.verify_live()
    failed = [name for name, item in result.get("tables", {}).items() if item.get("status") != "ok"]
    return {
        "gate": "palimpsest_compressed_projection",
        "status": "PASS" if result.get("status") == "ok" else "NO PASS",
        "failed_tables": failed,
        "summary": {
            name: {
                "status": item.get("status"),
                "child_rows": item.get("child_rows"),
                "distinct_palimpsest_fathers": item.get("distinct_palimpsest_fathers"),
                "shape": item.get("lane_shape"),
                "product_projection_exists": item.get("product_projection_exists"),
            }
            for name, item in result.get("tables", {}).items()
        },
    }


def mother_gate() -> dict[str, Any]:
    result = manager.verify_mother_metadata()
    bad = list(result.get("bad_tables") or [])
    return {
        "gate": "mother_registry_metadata",
        "status": "PASS" if result.get("status") == "ok" else "NO PASS",
        "bad_tables": bad,
        "tables_checked": result.get("tables_checked"),
    }


def api_gate() -> dict[str, Any]:
    checks: dict[str, Any] = {}
    father_paths = {
        "activities": "/api/palimpsest/activities?limit=1",
        "activity_index": "/api/palimpsest/activity-index",
        "newspaper": "/api/search/newspaper?limit=1",
        "annotation_overview": "/api/annotation/overview",
    }
    for name, path in father_paths.items():
        code, payload, latency, error = http_json(path)
        checks[name] = {
            "path": path,
            "http": code,
            "source_label": payload.get("source_label"),
            "latency_ms": latency,
            "error": error,
            "pass": code == 200 and payload.get("source_label") == "source: palimpsest father",
        }
    child_checks: dict[str, Any] = {}
    for table, tool in TOOL_ENDPOINT.items():
        code, payload, latency, error = http_json(f"/api/palimpsest/tool/{tool}", timeout=30)
        # Empty/admin source-detail tools are allowed to be child/internal, but
        # they must say so visibly for agents and humans.
        child_checks[table] = {
            "path": f"/api/palimpsest/tool/{tool}",
            "http": code,
            "source_label": payload.get("source_label"),
            "surface_kind": payload.get("surface_kind"),
            "latency_ms": latency,
            "error": error,
            "pass": code == 200 and payload.get("source_label") == "source: child table/internal",
        }
    failed = [f"father:{name}" for name, item in checks.items() if not item["pass"]]
    failed.extend(f"child:{name}" for name, item in child_checks.items() if not item["pass"])
    return {
        "gate": "api_source_contract",
        "status": "PASS" if not failed else "NO PASS",
        "failed": failed,
        "father_product_reads": checks,
        "child_source_detail_reads": child_checks,
    }


def infra_gate() -> dict[str, Any]:
    code, infra, latency, error = http_json("/api/infra/status")
    queue = action_queue.queue_status()
    redis = infra.get("redis", {}) if isinstance(infra, dict) else {}
    kafka = infra.get("kafka_redpanda", {}) if isinstance(infra, dict) else {}
    clickhouse = infra.get("clickhouse", {}) if isinstance(infra, dict) else {}
    redis_full = bool(redis.get("coverage_status") == "full" and redis.get("fallback") == "postgres_palimpsest")
    kafka_full = bool(queue.get("counts", {}).get("consumed", 0) and queue.get("counts", {}).get("dead_letter", 0) is not None and kafka.get("consumer_status") == "running")
    clickhouse_full = bool(clickhouse.get("mirror_status") == "full" and clickhouse.get("high_water_mark"))
    return {
        "gate": "redis_kafka_clickhouse_truth",
        "status": "PASS" if (code == 200 and redis_full and kafka_full and clickhouse_full) else "NO PASS",
        "infra_http": code,
        "latency_ms": latency,
        "error": error,
        "redis": {
            "reachable": redis.get("reachable"),
            "status": redis.get("status"),
            "full_read_cache_proven": redis_full,
            "note": "Reachable is not full Suite read cache.",
        },
        "kafka_redpanda": {
            "reachable": kafka.get("reachable"),
            "status": kafka.get("status"),
            "actions_tracked": queue.get("actions_tracked"),
            "counts": queue.get("counts"),
            "consumer_executor_proven": kafka_full,
            "note": "Producer/reachability is not full orchestration.",
        },
        "clickhouse": {
            "reachable": clickhouse.get("reachable"),
            "status": clickhouse.get("status"),
            "telemetry_enabled": clickhouse.get("telemetry_enabled"),
            "full_palimpsest_mirror_proven": clickhouse_full,
            "note": "Telemetry is not full analytical mirror.",
        },
    }


def telemetry_gate() -> dict[str, Any]:
    paths = {
        "annotation_telemetry": "/api/annotation/telemetry",
        "annotation_spend_history": "/api/annotation/spend-history?limit=1",
        "status": "/api/status",
    }
    checks = {}
    for name, path in paths.items():
        code, payload, latency, error = http_json(path, timeout=30)
        checks[name] = {
            "path": path,
            "http": code,
            "source_label": payload.get("source_label"),
            "latency_ms": latency,
            "error": error,
            "pass": code == 200,
        }
    global_cost = False
    global_latency = False
    global_cpu = False
    return {
        "gate": "global_cost_latency_cpu_ledger",
        "status": "PASS" if global_cost and global_latency and global_cpu else "NO PASS",
        "checks": checks,
        "global_cost_by_feature_page_workflow_model_user": global_cost,
        "global_latency_by_endpoint_workflow_model": global_latency,
        "global_cpu_process_extent_by_action": global_cpu,
        "note": "Partial annotation/OpenRouter/status telemetry exists; global ledger is not complete.",
    }


def annotation_gate() -> dict[str, Any]:
    runs_code, runs_payload, runs_latency, runs_error = http_json("/api/annotation/runs?limit=5")
    overview_code, overview, overview_latency, overview_error = http_json("/api/annotation/overview")
    cards = overview.get("cards", []) if isinstance(overview.get("cards"), list) else []
    coverage = {
        str(card.get("type") or ""): {
            "annotated": card.get("annotated"),
            "pending": card.get("pending"),
            "fields": card.get("fields"),
        }
        for card in cards
    }
    return {
        "gate": "annotation_metadata_labeling_versioning",
        "status": "NO PASS",
        "runs_api": {"http": runs_code, "source_label": runs_payload.get("source_label"), "row_count": runs_payload.get("row_count"), "latency_ms": runs_latency, "error": runs_error},
        "overview": {"http": overview_code, "source_label": overview.get("source_label"), "latency_ms": overview_latency, "error": overview_error},
        "coverage": coverage,
        "note": "Run history API exists, but dense annotation/version registry/all-lane coverage is not complete.",
    }


def build_report() -> dict[str, Any]:
    gates = [
        child_table_gate(),
        mother_gate(),
        projection_gate(),
        api_gate(),
        infra_gate(),
        telemetry_gate(),
        annotation_gate(),
    ]
    denied = [gate["gate"] for gate in gates if gate.get("status") != "PASS"]
    return {
        "schema_version": "suite-live-confidence-gate-v1",
        "generated_at": utc_now(),
        "completion_permission": "DENIED" if denied else "GRANTED",
        "denied_gates": denied,
        "gates": gates,
    }


def print_table(report: dict[str, Any]) -> None:
    print(f"completion_permission: {report['completion_permission']}")
    print("| Gate | Status | Note |")
    print("|---|---|---|")
    for gate in report.get("gates", []):
        note = gate.get("note") or ""
        if not note and gate.get("failed"):
            note = "failed: " + ", ".join(str(item) for item in gate.get("failed", [])[:6])
        if not note and gate.get("failed_tables"):
            note = "failed tables: " + ", ".join(str(item) for item in gate.get("failed_tables", [])[:6])
        print(f"| {gate.get('gate')} | {gate.get('status')} | {str(note).replace('|', '/')} |")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run live Suite confidence gate")
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when completion permission is denied")
    args = parser.parse_args(argv)
    report = build_report()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print_table(report)
    return 1 if args.strict and report.get("completion_permission") != "GRANTED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
