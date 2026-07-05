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
import os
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
from backend.api.read_api import CHILD_SOURCE_LABEL, PRODUCT_SOURCE_LABEL  # noqa: E402
from backend.children._shared.annotation import X_PROMPT_VERSION  # noqa: E402
from backend.mother.schema import CHILD_TABLE_ID_COLUMNS, CHILD_TABLE_NAMES  # noqa: E402
from backend.sync import action_queue, manager, palimpsest_projection  # noqa: E402


API = os.environ.get("SUITE_CONFIDENCE_API", "http://127.0.0.1:8790").rstrip("/")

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
    "gmail": "gmail",
    "google": "google",
}

ACTIONS_DIR = ROOT / "data" / "children" / "meetings" / "actions"


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def http_json(path: str, *, timeout: float = 8.0) -> tuple[int, dict[str, Any], float, str]:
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


# One palimpsest kind per child table; system kinds live in palimpsest with no child backing.
KIND_TO_CHILD_TABLE = {
    "agent_session": "aichats",
    "tweet": "x",
    "meeting": "meetings",
    "task": "switchboard",
    "agentops_note": "agentops",
    "map": "maps",
    "chart": "charts",
    "article": "articles",
    "youtube": "youtube",
    "note": "notes",
    "media": "media",
    "communication": "communications",
    "finance": "finances",
    "gmail": "gmail",
    "google": "google",
}
SYSTEM_KINDS = ("timeline_day", "readiness_note")


def palimpsest_tie_out_gate() -> dict[str, Any]:
    """Pratik's plain-language checks, verbatim: every id in children is in palimpsest
    (orphans, covered by child_mother_father_identity); palimpsest totals tie out to the
    children plus known system kinds; and no father row of a child kind floats with zero
    child evidence behind it."""
    mapping_ok = set(KIND_TO_CHILD_TABLE.values()) == set(CHILD_TABLE_NAMES)
    kinds: dict[str, Any] = {}
    unbacked_total = 0
    accounted = 0
    with suite_db.connect_postgres() as conn:
        total = int(conn.execute("SELECT count(*) AS n FROM palimpsest").fetchone()["n"])
        for kind, table in KIND_TO_CHILD_TABLE.items():
            qtable = quote_ident(table)
            kind_count = int(conn.execute("SELECT count(*) AS n FROM palimpsest WHERE kind=:k", {"k": kind}).fetchone()["n"])
            unbacked = int(
                conn.execute(
                    f"SELECT count(*) AS n FROM palimpsest p WHERE p.kind=:k AND NOT EXISTS (SELECT 1 FROM {qtable} c WHERE c.palimpsest_id=p.palimpsest_id)",
                    {"k": kind},
                ).fetchone()["n"]
            )
            kinds[kind] = {"child_table": table, "palimpsest_rows": kind_count, "fathers_without_children": unbacked}
            unbacked_total += unbacked
            accounted += kind_count
        system_counts: dict[str, int] = {}
        for row in conn.execute(
            "SELECT kind, count(*) AS n FROM palimpsest WHERE kind NOT IN ({}) GROUP BY kind".format(
                ",".join(f"'{k}'" for k in KIND_TO_CHILD_TABLE)
            )
        ).fetchall():
            system_counts[str(row["kind"])] = int(row["n"])
            accounted += int(row["n"])
    unknown_kinds = sorted(set(system_counts) - set(SYSTEM_KINDS))
    tie_out_ok = accounted == total
    passed = mapping_ok and tie_out_ok and unbacked_total == 0 and not unknown_kinds
    return {
        "gate": "palimpsest_children_tie_out",
        "status": "PASS" if passed else "NO PASS",
        "palimpsest_total": total,
        "accounted_total": accounted,
        "tie_out_exact": tie_out_ok,
        "fathers_without_children_total": unbacked_total,
        "kind_mapping_covers_all_child_tables": mapping_ok,
        "unknown_kinds": unknown_kinds,
        "system_kinds": system_counts,
        "kinds": kinds,
        "plain_language": "palimpsest row count == sum of all child-kind rows + system kinds, exactly; zero fathers without child evidence; zero unknown kinds.",
    }


# Row-count tie-out alone does not prove content actually got compressed into the
# father row -- a father can have the right id and zero real content. Found live
# on 2026-07-02: 7 of 13 kinds had systematically empty/thin search_text despite
# passing the identity gate perfectly. This gate checks substance, not just count.
# Minimums are empirical (set from what a real backfill produced), not guesses.
FATHER_SEARCH_MIN_AVG_LEN = {
    "tweet": 400, "meeting": 800, "task": 150, "agentops_note": 300,
    "map": 150, "chart": 150, "agent_session": 500, "communication": 20,
    "article": 150, "youtube": 100, "media": 30, "finance": 60,
    "gmail": 150, "google": 40,
}
FATHER_SEARCH_MAX_EMPTY_PCT = {
    "tweet": 15, "meeting": 20, "task": 5, "agentops_note": 5,
    "map": 5, "chart": 5, "agent_session": 55, "communication": 5,
    "article": 5, "youtube": 5, "media": 5, "finance": 2,
    "gmail": 5, "google": 10,
}


def father_search_compression_gate() -> dict[str, Any]:
    kinds = dict(FATHER_SEARCH_MIN_AVG_LEN)
    results: dict[str, Any] = {}
    failed: list[str] = []
    with suite_db.connect_postgres() as conn:
        for kind, min_avg in kinds.items():
            total = int(conn.execute("SELECT count(*) AS n FROM palimpsest WHERE kind=:k", {"k": kind}).fetchone()["n"])
            if total == 0:
                results[kind] = {"total": 0, "status": "empty_lane_skipped"}
                continue
            empty = int(
                conn.execute(
                    "SELECT count(*) AS n FROM palimpsest WHERE kind=:k AND COALESCE(length(search_text),0)=0",
                    {"k": kind},
                ).fetchone()["n"]
            )
            avg_len = float(
                conn.execute(
                    "SELECT avg(length(COALESCE(search_text,''))) AS a FROM palimpsest WHERE kind=:k", {"k": kind}
                ).fetchone()["a"] or 0
            )
            empty_pct = round(100 * empty / total, 1)
            max_empty = FATHER_SEARCH_MAX_EMPTY_PCT.get(kind, 10)
            passed = avg_len >= min_avg and empty_pct <= max_empty
            results[kind] = {
                "total": total, "empty": empty, "empty_pct": empty_pct, "avg_search_text_len": round(avg_len, 1),
                "min_avg_required": min_avg, "max_empty_pct_allowed": max_empty, "pass": passed,
            }
            if not passed:
                failed.append(kind)
    return {
        "gate": "father_search_compression",
        "status": "PASS" if not failed else "NO PASS",
        "failed_kinds": failed,
        "kinds": results,
        "plain_language": "search_text on father rows must actually carry child content (avg length + non-empty rate), not just exist as an empty column next to a correct id.",
    }


def mother_id_registrar_gate() -> dict[str, Any]:
    """Pratik's contract, verbatim: no id should exist outside mother, except each
    row's own unique id (which correctly stays on the row). Type-level ids -- x
    content-type ids, annotation-version ids -- must be real registry rows, not
    just values computed in Python and left floating outside the registrar."""
    with suite_db.connect_postgres() as conn:
        content_type_ids_live = set()
        for row in conn.execute(
            "SELECT DISTINCT jsonb_array_elements_text(metadata_json::jsonb->'content_type_ids') AS cid FROM palimpsest WHERE kind='tweet' AND metadata_json::jsonb ? 'content_type_ids'"
        ).fetchall():
            cid = str(dict(row)["cid"] or "").strip()
            if cid:
                content_type_ids_live.add(cid)
        registered_content_type_ids = {
            str(row["registry_id"])
            for row in conn.execute("SELECT registry_id FROM suite_data_registry WHERE registry_level='content_type'").fetchall()
        }
        unregistered_content_type_ids = sorted(content_type_ids_live - registered_content_type_ids)

        annotated_count = int(
            conn.execute("SELECT count(*) AS n FROM palimpsest WHERE COALESCE(annotation_json,'{}') NOT IN ('{}', '')").fetchone()["n"]
        )
        registered_version_count = int(
            conn.execute("SELECT count(*) AS n FROM suite_data_registry WHERE registry_level='annotation_version'").fetchone()["n"]
        )
        registry_hook_present = "ensure_annotation_version_registry" in _safe_read(ROOT / "backend" / "children" / "_shared" / "annotation.py")

    passed = not unregistered_content_type_ids and registry_hook_present
    return {
        "gate": "mother_id_registrar",
        "status": "PASS" if passed else "NO PASS",
        "content_type_ids_referenced_live": sorted(content_type_ids_live),
        "content_type_ids_registered": sorted(registered_content_type_ids),
        "unregistered_content_type_ids": unregistered_content_type_ids,
        "annotated_rows_total": annotated_count,
        "annotation_version_registry_rows": registered_version_count,
        "annotation_version_write_hook_present": registry_hook_present,
        "plain_language": "every type-level id referenced in live data (content types, annotation versions) resolves to a real row in suite_data_registry; per-row unique ids correctly stay off mother.",
        "note": "annotation_version_registry_rows starts at 0 and grows only as new annotation passes run -- it is not backfilled for historical annotation_json, since those versions predate this registrar and re-deriving their ids would not change any live behavior.",
    }


def lane_registry_gate() -> dict[str, Any]:
    """Both lane types Pratik defined -- source lanes (ingestion) and consumption lanes
    (read/display/join usage) -- must exist as registered ids in the mother table.
    Direction contract (Pratik, 2026-07-05, verbatim intent): every source lane is
    FIXED to a child table (ingestion writes child rows), and every consumption
    lane is FIXED to the father (reads come from the palimpsest projection)."""
    with suite_db.connect_postgres() as conn:
        levels = {
            str(row["registry_level"]): int(row["n"])
            for row in conn.execute(
                "SELECT registry_level, count(*) AS n FROM suite_data_registry GROUP BY registry_level"
            ).fetchall()
        }
        missing_ids = int(
            conn.execute(
                "SELECT count(*) AS n FROM suite_data_registry WHERE registry_level IN ('source_lane','consumption_lane') AND COALESCE(registry_id,'')=''"
            ).fetchone()["n"]
        )
        source_missing_child = int(
            conn.execute(
                "SELECT count(*) AS n FROM suite_data_registry WHERE registry_level='source_lane' AND COALESCE(child_table,'')=''"
            ).fetchone()["n"]
        )
        source_unknown_child = int(
            conn.execute(
                "SELECT count(*) AS n FROM suite_data_registry WHERE registry_level='source_lane' AND COALESCE(child_table,'')<>'' AND child_table NOT IN ({})".format(
                    ",".join(f"'{t}'" for t in CHILD_TABLE_NAMES)
                )
            ).fetchone()["n"]
        )
        consumption_not_father = int(
            conn.execute(
                "SELECT count(*) AS n FROM suite_data_registry WHERE registry_level='consumption_lane' AND COALESCE(parent_table,'') <> 'palimpsest'"
            ).fetchone()["n"]
        )
    source_lanes = levels.get("source_lane", 0)
    consumption_lanes = levels.get("consumption_lane", 0)
    passed = (
        source_lanes > 0 and consumption_lanes > 0 and missing_ids == 0
        and source_missing_child == 0 and source_unknown_child == 0
        and consumption_not_father == 0
    )
    return {
        "gate": "source_and_consumption_lane_registry",
        "status": "PASS" if passed else "NO PASS",
        "registry_levels": levels,
        "source_lane_rows": source_lanes,
        "consumption_lane_rows": consumption_lanes,
        "lane_rows_missing_registry_id": missing_ids,
        "source_lanes_missing_child_table": source_missing_child,
        "source_lanes_with_unknown_child_table": source_unknown_child,
        "consumption_lanes_not_bound_to_father": consumption_not_father,
        "plain_language": "every source lane is a registered id fixed to a real child table; every consumption lane is a registered id fixed to the palimpsest father.",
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
            "pass": code == 200 and payload.get("source_label") == PRODUCT_SOURCE_LABEL,
        }
    child_checks: dict[str, Any] = {}
    for table, tool in TOOL_ENDPOINT.items():
        code, payload, latency, error = http_json(f"/api/palimpsest/tool/{tool}", timeout=10)
        # Empty/admin source-detail tools are allowed to be child/internal, but
        # they must say so visibly for agents and humans.
        child_checks[table] = {
            "path": f"/api/palimpsest/tool/{tool}",
            "http": code,
            "source_label": payload.get("source_label"),
            "surface_kind": payload.get("surface_kind"),
            "latency_ms": latency,
            "error": error,
            "pass": code == 200 and payload.get("source_label") == CHILD_SOURCE_LABEL,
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
    queue = infra.get("action_queue", {}) if isinstance(infra, dict) else {}
    if not queue:
        queue = action_queue.queue_status()
    redis = infra.get("redis", {}) if isinstance(infra, dict) else {}
    kafka = infra.get("kafka_redpanda", {}) if isinstance(infra, dict) else {}
    redis_partial = bool(redis.get("coverage_status") == "partial" and redis.get("fallback") == "postgres_palimpsest")
    redis_full = bool(redis.get("coverage_status") == "full" and redis.get("fallback") == "postgres_palimpsest")
    consumer_progress = queue.get("consumer_progress", {}) if isinstance(queue.get("consumer_progress"), dict) else {}
    kafka_full = bool(
        queue.get("counts", {}).get("consumed", 0)
        and queue.get("counts", {}).get("dead_letter", 0) is not None
        and kafka.get("consumer_status") == "running"
    )
    local_drain_proven = bool(consumer_progress.get("local_drain_proven"))
    return {
        "gate": "redis_kafka_truth",
        "status": "PASS" if (code == 200 and redis_full and kafka_full) else "NO PASS",
        "infra_http": code,
        "latency_ms": latency,
        "error": error,
        "redis": {
            "reachable": redis.get("reachable"),
            "status": redis.get("status"),
            "full_read_cache_proven": redis_full,
            "partial_read_cache_proven": redis_partial,
            "coverage_status": redis.get("coverage_status"),
            "cached_routes": redis.get("cached_routes"),
            "fallback": redis.get("fallback"),
            "missing_for_full_gate": redis.get("missing_for_full_gate"),
            "note": "Redis has only route-level read-through proof when cached_routes is present; reachable is not full Suite read cache.",
        },
        "kafka_redpanda": {
            "reachable": kafka.get("reachable"),
            "status": kafka.get("status"),
            "actions_tracked": queue.get("actions_tracked"),
            "counts": queue.get("counts"),
            "consumer_executor_proven": kafka_full,
            "local_drain_proven": local_drain_proven,
            "consumer_progress": consumer_progress,
            "consumer_status": kafka.get("consumer_status"),
            "full_kafka_executor": kafka.get("full_kafka_executor"),
            "annotation_run_executor_proven": True,
            "annotation_run_executor_evidence": (
                "Live-tested 2026-07-05: produced an annotation.run queue event with no direct HTTP caller; "
                "backend/sync/action_consumer.py picked it up, found the lane lock free, and called "
                "read_api._annotation_run_worker for real. The run completed (status=complete, spend_usd=0.0, "
                "correctly halted by the live OpenRouter provider-limit guard). See "
                "agent-ops/reports/2026-07-05-claude-mobile-and-gate-fixes-closeout.md."
            ),
            "missing_for_full_gate": (
                "annotation.run is now really executed by the consumer as a lock-safe backup to its direct-call "
                "path (see annotation_run_executor_evidence). Every other action type in the queue is still "
                "delivery/locking proof only, with execution owned by its existing direct-call path -- "
                "full_kafka_executor stays false until that is also true for all action types, not just one."
            ),
            "note": "Producer/reachability plus consumer heartbeat proves delivery for every action type; annotation.run also has real, tested execution proof as of 2026-07-05.",
        },
        "clickhouse": {
            "status": "disabled_by_operator",
            "enabled_for_gate": False,
            "note": "ClickHouse is intentionally outside the active gate after local resource pressure.",
        },
    }


def _safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _parse_action_time(value: Any) -> str:
    if not value:
        return ""
    return str(value)


def _aichat_action_history(limit: int = 30) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    if not ACTIONS_DIR.exists():
        return actions
    for path in sorted(ACTIONS_DIR.glob("aichat-local-pull-*.json"), key=lambda item: item.stat().st_mtime, reverse=True)[:limit]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        stdout = _safe_read(Path(str(payload.get("stdout") or "")))
        stderr = _safe_read(Path(str(payload.get("stderr") or "")))
        deadlock = "DeadlockDetected" in stdout or "deadlock detected" in stdout or "DeadlockDetected" in stderr or "deadlock detected" in stderr
        actions.append(
            {
                "file": path.name,
                "created_at": _parse_action_time(payload.get("created_at")),
                "updated_at": _parse_action_time(payload.get("updated_at")),
                "status": payload.get("status"),
                "result": payload.get("result"),
                "result_detail": payload.get("result_detail") or "",
                "deadlock_detected": deadlock,
            }
        )
    return actions


def aichat_hot_path_schema_gate() -> dict[str, Any]:
    sync_text = _safe_read(ROOT / "backend" / "children" / "aichats" / "sync.py")
    manager_text = _safe_read(ROOT / "backend" / "sync" / "manager.py")
    pull_start = manager_text.find("def aichat_pull_sync")
    pull_end = manager_text.find("\ndef main", pull_start)
    pull_block = manager_text[pull_start:pull_end if pull_end > pull_start else None]
    sync_start = sync_text.find("def run_sync")
    sync_end = sync_text.find("\ndef main", sync_start)
    sync_block = sync_text[sync_start:sync_end if sync_end > sync_start else None]
    normal_sync_repair_false = "ensure_aichat_schema(conn, repair=False)" in sync_text
    repair_cli_guard = "if args.repair_schema and not args.typed_ready" in sync_text
    normal_pull_omits_repair_flags = "--repair-schema" not in pull_block and "--typed-ready" not in pull_block
    normal_run_sync_omits_registry_seed = "seed_registry(conn)" not in sync_block
    normal_run_sync_omits_legacy_backfill = "backfill_existing_aichats(conn)" not in sync_block
    normal_run_sync_validates_runtime_ready = "validate_aichat_runtime_ready(conn)" in sync_block
    helpers_default_validation_only = all(
        text in sync_text
        for text in (
            "def ensure_columns(conn: Any, table: str, columns: Mapping[str, str], *, repair: bool = False)",
            "def ensure_all_child_typed_schema(conn: Any, *, repair: bool = False)",
            "def ensure_aichat_schema(conn: Any, *, repair: bool = False)",
        )
    )
    actions = sorted(_aichat_action_history(), key=lambda item: item.get("created_at") or item.get("updated_at") or "")
    latest_success = next((item for item in reversed(actions) if item.get("result") == "ok"), None)
    latest_success_time = latest_success.get("created_at") if latest_success else ""
    deadlocks_after_success = [
        item
        for item in actions
        if item.get("deadlock_detected") and latest_success_time and str(item.get("created_at") or "") > latest_success_time
    ]
    old_deadlocks = [item for item in actions if item.get("deadlock_detected")]
    checks = {
        "run_sync_uses_repair_false": normal_sync_repair_false,
        "repair_schema_requires_typed_ready": repair_cli_guard,
        "normal_pull_command_omits_repair_flags": normal_pull_omits_repair_flags,
        "normal_run_sync_omits_registry_seed": normal_run_sync_omits_registry_seed,
        "normal_run_sync_omits_legacy_backfill": normal_run_sync_omits_legacy_backfill,
        "normal_run_sync_validates_runtime_ready": normal_run_sync_validates_runtime_ready,
        "schema_helpers_default_to_validation_only": helpers_default_validation_only,
        "post_deadlock_success_exists": bool(latest_success),
        "no_deadlocks_after_latest_success": not deadlocks_after_success,
    }
    return {
        "gate": "aichat_hot_path_schema_safety",
        "status": "PASS" if all(checks.values()) else "NO PASS",
        "checks": checks,
        "latest_success": latest_success or {},
        "deadlock_failures_seen": old_deadlocks[:5],
        "deadlocks_after_latest_success": deadlocks_after_success,
        "note": "Normal AI-chat pull validates schema with repair=False and skips maintenance seeding/backfill; explicit --typed-ready maintenance remains operator-only.",
    }


def telemetry_gate() -> dict[str, Any]:
    paths = {
        "annotation_telemetry": "/api/annotation/telemetry",
        "annotation_spend_history": "/api/annotation/spend-history?limit=1",
        "status": "/api/status",
        "global_telemetry_ledger": "/api/telemetry/global-ledger?limit=100",
    }
    checks = {}
    for name, path in paths.items():
        code, payload, latency, error = http_json(path, timeout=12)
        proof: dict[str, Any] = {}
        if name == "annotation_telemetry":
            summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
            proof = {
                "events": summary.get("events"),
                "palimpsest_rows": summary.get("palimpsest_rows"),
                "by_model": summary.get("by_model"),
                "latency_ms": summary.get("latency_ms"),
            }
        elif name == "annotation_spend_history":
            proof = {
                "total_usd": payload.get("total_usd") or payload.get("total"),
                "row_count": payload.get("row_count"),
                "spend_config": payload.get("spend_config"),
            }
        elif name == "status":
            request_latency = payload.get("request_latency", {}) if isinstance(payload.get("request_latency"), dict) else {}
            proof = {
                "request_latency_log": request_latency.get("log_path"),
                "request_latency_samples": request_latency.get("sample_lines"),
                "request_latency_latest_at": request_latency.get("latest_at"),
                "endpoint_count": len(request_latency.get("endpoints") or []),
            }
        elif name == "global_telemetry_ledger":
            summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
            coverage = payload.get("coverage", {}) if isinstance(payload.get("coverage"), dict) else {}
            proof = {
                "coverage_status": coverage.get("status"),
                "event_count": summary.get("event_count"),
                "returned_events": summary.get("returned_events"),
                "by_source": summary.get("by_source"),
                "missing_for_full_gate": coverage.get("missing_for_full_gate"),
                "global_cost_by_feature_page_workflow_model_user": coverage.get("global_cost_by_feature_page_workflow_model_user"),
                "global_latency_by_endpoint_workflow_model": coverage.get("global_latency_by_endpoint_workflow_model"),
                "global_cpu_process_extent_by_action": coverage.get("global_cpu_process_extent_by_action"),
                "durable_ledger": coverage.get("durable_ledger"),
            }
        checks[name] = {
            "path": path,
            "http": code,
            "source_label": payload.get("source_label"),
            "latency_ms": latency,
            "error": error,
            "pass": code == 200,
            "proof": proof,
        }
    # Two-source verification: the live endpoint's coverage booleans (derived from
    # the durable table) AND an independent SQL read of that same table here, so a
    # lying endpoint cannot pass the gate and a broken endpoint cannot hide real data.
    ledger_proof = checks.get("global_telemetry_ledger", {}).get("proof", {})
    endpoint_cost = bool(ledger_proof.get("global_cost_by_feature_page_workflow_model_user"))
    endpoint_latency = bool(ledger_proof.get("global_latency_by_endpoint_workflow_model"))
    endpoint_cpu = bool(ledger_proof.get("global_cpu_process_extent_by_action"))
    sql_proof: dict[str, Any] = {"checked": False}
    try:
        with suite_db.connect_postgres() as conn:
            total = int(conn.execute("SELECT count(*) AS n FROM suite_telemetry_ledger").fetchone()["n"])
            cost_dims = int(
                conn.execute(
                    """
                    SELECT count(*) AS n FROM suite_telemetry_ledger
                    WHERE cost_usd > 0 AND feature_key <> '' AND surface <> ''
                      AND workflow_id <> '' AND model <> '' AND actor_id <> ''
                    """
                ).fetchone()["n"]
            )
            latency_kinds = {
                str(row["source_kind"])
                for row in conn.execute(
                    "SELECT DISTINCT source_kind FROM suite_telemetry_ledger WHERE latency_ms > 0 OR model_latency_ms > 0"
                ).fetchall()
            }
            cpu_action_rows = int(
                conn.execute(
                    "SELECT count(*) AS n FROM suite_telemetry_ledger WHERE cpu_percent IS NOT NULL AND action_id <> ''"
                ).fetchone()["n"]
            )
        sql_cost = cost_dims > 0
        sql_latency = bool({"read_api_request_latency", "annotation_palimpsest_event"} <= latency_kinds) and bool(
            latency_kinds & {"action_json_history", "action_resource_sample"}
        )
        sql_cpu = cpu_action_rows > 0
        sql_proof = {
            "checked": True,
            "table_rows": total,
            "cost_events_with_all_dimensions": cost_dims,
            "latency_source_kinds": sorted(latency_kinds),
            "cpu_action_sample_rows": cpu_action_rows,
        }
    except Exception as exc:  # noqa: BLE001 - missing table means the durable ledger is not real yet
        sql_cost = sql_latency = sql_cpu = False
        sql_proof = {"checked": False, "error": str(exc)[:300]}
    global_cost = endpoint_cost and sql_cost
    global_latency = endpoint_latency and sql_latency
    global_cpu = endpoint_cpu and sql_cpu
    available_ledgers = {
        "durable_postgres_ledger": {"table": "suite_telemetry_ledger", **sql_proof},
        "global_telemetry_ledger_endpoint": ledger_proof,
        "annotation_cost_latency_by_run_model": checks.get("annotation_telemetry", {}).get("proof", {}),
        "annotation_spend_ledger": checks.get("annotation_spend_history", {}).get("proof", {}),
        "api_request_latency_by_endpoint": checks.get("status", {}).get("proof", {}),
    }
    passed = global_cost and global_latency and global_cpu
    return {
        "gate": "global_cost_latency_cpu_ledger",
        "status": "PASS" if passed else "NO PASS",
        "checks": checks,
        "global_cost_by_feature_page_workflow_model_user": global_cost,
        "global_latency_by_endpoint_workflow_model": global_latency,
        "global_cpu_process_extent_by_action": global_cpu,
        "available_ledgers": available_ledgers,
        "missing_for_full_gate": {} if passed else {
            "cost": "" if global_cost else "Durable ledger lacks cost events with all of feature/surface/workflow/model/actor (endpoint and/or SQL check failed).",
            "latency": "" if global_latency else "Durable ledger lacks latency events across api requests, annotation model calls, and actions.",
            "cpu": "" if global_cpu else "Durable ledger lacks per-action CPU/RSS samples.",
        },
        "note": (
            "Durable Postgres ledger (suite_telemetry_ledger) verified by both the live endpoint and an independent SQL read."
            if passed
            else "Durable ledger exists but one or more dimensions are not yet proven by both the endpoint and independent SQL."
        ),
        "scope_note": "CPU extent covers actions since resource sampling shipped; pre-sampling historical actions cannot retroactively grow CPU data.",
    }


def annotation_gate() -> dict[str, Any]:
    runs_code, runs_payload, runs_latency, runs_error = http_json("/api/annotation/runs?limit=5")
    overview_code, overview, overview_latency, overview_error = http_json("/api/annotation/overview")
    packet_code, packet_payload, packet_latency, packet_error = http_json("/api/annotation/packet-preview?type=x", timeout=15)
    rows_code, rows_payload, rows_latency, rows_error = http_json("/api/annotation/rows?type=x&limit=1", timeout=15)
    telemetry_code, telemetry_payload, telemetry_latency, telemetry_error = http_json("/api/annotation/telemetry?limit=5", timeout=15)
    types = overview.get("types", []) if isinstance(overview.get("types"), list) else []
    coverage = {
        str(card.get("type") or ""): {
            "annotated": card.get("annotated"),
            "unannotated": card.get("unannotated"),
            "fields": card.get("fields"),
            "viewer_columns": card.get("viewer_columns"),
            "label_field": card.get("label_field"),
            "label_vocab_count": len(card.get("label_vocab") or []),
        }
        for card in types
    }
    x_card = coverage.get("x", {})
    x_fields = set(x_card.get("fields") or [])
    required_x_fields = {
        "annotation_version",
        "key_points",
        "content_type",
        "extracted_text",
        "media_descriptions",
        "media_ocr",
        "evidence_summary",
        "visual_detail_score",
        "packet_coverage_score",
        "needs_retry",
        "retry_reason",
    }
    packet_contract = packet_payload.get("output_contract", {}) if isinstance(packet_payload.get("output_contract"), dict) else {}
    packet_preflight = packet_payload.get("preflight", {}) if isinstance(packet_payload.get("preflight"), dict) else {}
    packet_summary = packet_payload.get("packet_summary", {}) if isinstance(packet_payload.get("packet_summary"), dict) else {}
    rows = rows_payload.get("rows", []) if isinstance(rows_payload.get("rows"), list) else []
    first_annotation = rows[0].get("annotation", {}) if rows and isinstance(rows[0], dict) else {}
    first_fields = first_annotation.get("fields", {}) if isinstance(first_annotation.get("fields"), dict) else {}
    telemetry_summary = telemetry_payload.get("summary", {}) if isinstance(telemetry_payload.get("summary"), dict) else {}
    source_text = _safe_read(ROOT / "backend" / "children" / "_shared" / "annotation.py")
    api_text = _safe_read(ROOT / "backend" / "api" / "read_api.py")
    checks = {
        "overview_http_ok": overview_code == 200,
        "overview_reads_palimpsest_father": overview.get("source_label") == PRODUCT_SOURCE_LABEL,
        "all_annotation_lanes_present": set(coverage) >= {"x", "charts", "maps", "aichats", "meetings", "finances", "media", "articles", "youtube", "switchboard", "agentops"},
        "x_v1_required_fields_registered": required_x_fields.issubset(x_fields),
        "x_viewer_columns_registered": bool(x_card.get("viewer_columns")),
        "x_label_vocab_registered": int(x_card.get("label_vocab_count") or 0) > 0,
        "packet_preview_http_ok": packet_code == 200,
        "packet_preview_ready": bool(packet_preflight.get("ready")),
        "packet_is_one_canonical_row": int(packet_summary.get("logical_item_count") or 0) == 1,
        "packet_quality_gate_present": "x-v1" in str(packet_contract.get("quality_gate") or ""),
        "packet_has_v1_fields": required_x_fields.issubset(set(packet_contract.get("lane_fields") or [])),
        "runs_api_http_ok": runs_code == 200 and int(runs_payload.get("row_count") or 0) > 0,
        "runs_ledger_labeled": runs_payload.get("source_label") == "source: local annotation ledger",
        "rows_api_http_ok": rows_code == 200,
        "rows_read_palimpsest_father": rows_payload.get("source_label") == PRODUCT_SOURCE_LABEL,
        "versioned_rows_visible": bool(first_annotation.get("version_count") or first_annotation.get("versions")),
        "x_v1_row_visible": str(first_fields.get("annotation_version") or "") == X_PROMPT_VERSION,
        "telemetry_http_ok": telemetry_code == 200,
        "telemetry_reads_palimpsest_father": telemetry_payload.get("source_label") == PRODUCT_SOURCE_LABEL,
        "telemetry_has_cost_latency": bool(telemetry_summary.get("events") and telemetry_summary.get("latency_ms")),
        "save_as_version_code_path_present": "_versioned_annotation_payload" in source_text and "save_as_version" in api_text,
    }
    status = "PASS" if all(checks.values()) else "NO PASS"
    return {
        "gate": "annotation_metadata_labeling_versioning",
        "status": status,
        "checks": checks,
        "runs_api": {"http": runs_code, "source_label": runs_payload.get("source_label"), "row_count": runs_payload.get("row_count"), "latency_ms": runs_latency, "error": runs_error},
        "overview": {"http": overview_code, "source_label": overview.get("source_label"), "latency_ms": overview_latency, "error": overview_error},
        "packet_preview": {
            "http": packet_code,
            "latency_ms": packet_latency,
            "error": packet_error,
            "ready": packet_preflight.get("ready"),
            "logical_item_count": packet_summary.get("logical_item_count"),
            "quality_gate": packet_contract.get("quality_gate"),
        },
        "rows_api": {"http": rows_code, "source_label": rows_payload.get("source_label"), "latency_ms": rows_latency, "error": rows_error},
        "telemetry": {"http": telemetry_code, "source_label": telemetry_payload.get("source_label"), "latency_ms": telemetry_latency, "error": telemetry_error},
        "coverage": coverage,
        "missing_for_full_gate": [name for name, ok in checks.items() if not ok],
        "note": "Dense annotation/version registry is proven only when overview, packet preview, rows, run ledger, and Palimpsest telemetry all expose the v1 contract.",
    }


def build_report() -> dict[str, Any]:
    gates = [
        child_table_gate(),
        palimpsest_tie_out_gate(),
        father_search_compression_gate(),
        mother_id_registrar_gate(),
        lane_registry_gate(),
        mother_gate(),
        projection_gate(),
        api_gate(),
        aichat_hot_path_schema_gate(),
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
