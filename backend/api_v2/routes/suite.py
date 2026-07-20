"""Redis-first Suite architecture overview backed by Mother and PostgreSQL."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from psycopg2 import sql
from psycopg2.extras import RealDictCursor

from backend.search.cache import RedisUnavailable

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..read_cache import cache_key, redis_first_read


_FATHER = "palimpsest"
_LATEST_COLUMNS = ("event_at", "captured_at", "updated_at", "created_at")


def _heartbeat(context: RequestContext) -> dict[str, Any]:
    heartbeat_dir = context.config.extensions.get("heartbeat_dir")
    if not heartbeat_dir:
        return {}
    try:
        payload = json.loads(
            (Path(str(heartbeat_dir)) / "orchestrator.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _redis_ready(context: RequestContext) -> bool:
    client = context.config.extensions.get("redis_client")
    if client is None:
        return False
    try:
        return client.execute("PING") in {b"PONG", "PONG"}
    except RedisUnavailable:
        return False


def _registered_tables(cursor: RealDictCursor) -> list[str]:
    cursor.execute(
        """
        SELECT DISTINCT registry.child_table
        FROM suite_data_registry AS registry
        JOIN pg_tables AS physical
          ON physical.schemaname = 'public'
         AND physical.tablename = registry.child_table
        WHERE registry.is_active
          AND registry.child_table IS NOT NULL
          AND registry.child_table <> ''
        ORDER BY registry.child_table
        """
    )
    names = [str(row["child_table"]) for row in cursor.fetchall()]
    return [_FATHER, *(name for name in names if name != _FATHER)]


def _columns(cursor: RealDictCursor, names: list[str]) -> dict[str, list[str]]:
    cursor.execute(
        """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = ANY(%s)
        ORDER BY table_name, ordinal_position
        """,
        (names,),
    )
    result = {name: [] for name in names}
    for row in cursor.fetchall():
        result.setdefault(str(row["table_name"]), []).append(str(row["column_name"]))
    return result


def _registry_rows(cursor: RealDictCursor, table: str) -> list[dict[str, Any]]:
    cursor.execute(
        """
        SELECT registry_level::text, child_table, row_type, source_lane_id,
               consumption_lane_id, relationship_lane_id, data_id_column,
               cardinality::text, description, rules
        FROM suite_data_registry
        WHERE is_active AND child_table = %s
        ORDER BY registry_level::text, row_type NULLS LAST,
                 source_lane_id NULLS LAST, consumption_lane_id NULLS LAST
        """,
        (table,),
    )
    return [dict(row) for row in cursor.fetchall()]


def _table_summary(
    cursor: RealDictCursor,
    name: str,
    columns: list[str],
    registry_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    active_clause = sql.SQL(" WHERE state = 'active'") if "state" in columns else sql.SQL("")
    cursor.execute(
        sql.SQL("SELECT count(*)::bigint AS rows FROM {}{}").format(
            sql.Identifier(name), active_clause
        )
    )
    row_count = int(cursor.fetchone()["rows"])

    father_rows = row_count if name == _FATHER else 0
    if name != _FATHER and "palimpsest_id" in columns:
        cursor.execute(
            sql.SQL(
                "SELECT count(DISTINCT palimpsest_id)::bigint AS rows FROM {} "
                "WHERE palimpsest_id IS NOT NULL"
            ).format(sql.Identifier(name))
        )
        father_rows = int(cursor.fetchone()["rows"])

    cursor.execute("SELECT pg_total_relation_size(%s::regclass)::bigint AS bytes", (name,))
    size_bytes = int(cursor.fetchone()["bytes"])

    latest_column = next((column for column in _LATEST_COLUMNS if column in columns), "")
    freshness: dict[str, Any] = {
        "latest_at": "",
        "last_24h_rows": None,
        "delta_basis": "unavailable: no registered timestamp column",
    }
    if latest_column:
        cursor.execute(
            sql.SQL(
                "SELECT max({stamp}) AS latest_at, "
                "count(*) FILTER (WHERE {stamp} >= clock_timestamp() - interval '24 hours')::bigint "
                "AS last_24h_rows FROM {table}"
            ).format(stamp=sql.Identifier(latest_column), table=sql.Identifier(name))
        )
        fresh = dict(cursor.fetchone())
        freshness = {
            "latest_at": str(fresh.get("latest_at") or ""),
            "last_24h_rows": int(fresh.get("last_24h_rows") or 0),
            "delta_basis": f"{latest_column} in PostgreSQL",
        }

    child_id = next(
        (str(row.get("data_id_column") or "") for row in registry_rows if row.get("data_id_column")),
        "",
    )
    compression = None
    if name != _FATHER:
        compression = {
            "child_rows": row_count,
            "father_rows": father_rows,
            "child_rows_per_father": round(row_count / father_rows, 2) if father_rows else None,
            "shape": (
                "empty"
                if row_count == 0
                else "one_to_one"
                if row_count == father_rows
                else "compressed_many_to_one"
            ),
        }
    return {
        "name": name,
        "role": "father timeline/search spine" if name == _FATHER else "child data table",
        "source_label": (
            "source: palimpsest father" if name == _FATHER else "source: child table/internal"
        ),
        "surface_kind": (
            "product father projection" if name == _FATHER else "internal/admin child detail"
        ),
        "child_read_exception": (
            ""
            if name == _FATHER
            else "This screen shows schema and counts only; normal product content reads Father."
        ),
        "row_count": row_count,
        "row_count_basis": "exact PostgreSQL count",
        "compression": compression,
        "size_bytes": size_bytes,
        "joins_to": "" if name == _FATHER else "palimpsest.palimpsest_id",
        "join_column": "" if name == _FATHER else "palimpsest_id",
        "child_id_column": child_id,
        "column_count": len(columns),
        "columns": columns,
        "relations": (
            []
            if name == _FATHER
            else [{"from": f"{name}.palimpsest_id", "to": "palimpsest.palimpsest_id"}]
        ),
        "freshness": freshness,
    }


def _registry_child(table: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    row_types = sorted({str(row["row_type"]) for row in rows if row.get("row_type")})
    source_lanes = sorted({str(row["source_lane_id"]) for row in rows if row.get("source_lane_id")})
    consumption_lanes = sorted(
        {str(row["consumption_lane_id"]) for row in rows if row.get("consumption_lane_id")}
    )
    relationships = sorted(
        {str(row["relationship_lane_id"]) for row in rows if row.get("relationship_lane_id")}
    )
    levels: dict[str, int] = {}
    for row in rows:
        level = str(row.get("registry_level") or "")
        levels[level] = levels.get(level, 0) + 1
    child_id = next(
        (str(row.get("data_id_column") or "") for row in rows if row.get("data_id_column")),
        "",
    )
    return {
        "table": table,
        "label": table,
        "parent_table": _FATHER,
        "parent_kind": table,
        "child_id_column": child_id,
        "default_row_type": row_types[0] if row_types else "",
        "row_types": row_types,
        "join_column": "palimpsest_id",
        "joins_to": "palimpsest.palimpsest_id",
        "mother_registry_counts": {
            "table": 1 if rows else 0,
            "row_type": levels.get("row_type", 0),
            "source_lane": levels.get("source_lane", 0),
            "consumption_lane": levels.get("consumption_lane", 0),
            "id_rule": sum(1 for row in rows if row.get("data_id_column")),
        },
        "source_lane_count": len(source_lanes),
        "consumption_lane_count": len(consumption_lanes),
        "relationship_lane_count": len(relationships),
        "source_lanes": [
            {
                "lane_id": lane,
                "label": lane.replace("_", " ").title(),
                "mechanism": "registered source lane",
                "status": "active",
            }
            for lane in source_lanes
        ],
        "consumption_lanes": [
            {
                "lane_id": lane,
                "label": lane.replace("_", " ").title(),
                "mechanism": "Father consumption lane",
                "status": "active",
            }
            for lane in consumption_lanes
        ],
        "field_groups": [],
        "latency": {"status": "measured through API request receipts", "trackers": []},
    }


def overview(context: RequestContext) -> dict[str, Any]:
    if context.request.query_params:
        raise ApiError(400, "invalid_suite_overview_filter", "Suite overview accepts no filters")

    def load() -> dict[str, Any]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                names = _registered_tables(cursor)
                column_map = _columns(cursor, names)
                registry_map = {
                    name: _registry_rows(cursor, name) for name in names
                }
                tables = [
                    _table_summary(cursor, name, column_map.get(name, []), registry_map[name])
                    for name in names
                ]
            connection.rollback()
        finally:
            connection.close()

        heartbeat = _heartbeat(context)
        components = heartbeat.get("components") if isinstance(heartbeat.get("components"), dict) else {}
        broker = components.get("broker_consumer") if isinstance(components, dict) else {}
        orchestrator_ready = bool(heartbeat.get("ready"))
        redis_ready = _redis_ready(context)
        return {
            "schema_version": "suite-overview-v2",
            "source_label": "source: PostgreSQL Mother, Father, and registered Child schema",
            "services": [
                {
                    "service": "web",
                    "port": 8788,
                    "alive": True,
                    "uptime": "ready",
                    "uptime_source": "managed ./suite runtime",
                },
                {
                    "service": "orchestrator",
                    "port": "-",
                    "alive": orchestrator_ready,
                    "uptime": "ready" if orchestrator_ready else "down",
                    "uptime_source": "managed heartbeat",
                },
            ],
            "infra": {
                "redis": {
                    "reachable": redis_ready,
                    "configured": context.config.extensions.get("redis_client") is not None,
                    "full_read_cache": redis_ready,
                    "coverage_status": "Suite overview Redis-first",
                    "role": "This overview reads Redis first and falls back to PostgreSQL.",
                },
                "kafka_redpanda": {
                    "reachable": bool((broker or {}).get("ready")),
                    "configured": True,
                    "consumer_status": "running" if (broker or {}).get("ready") else "unavailable",
                    "consumer_executor_proven": bool((broker or {}).get("ready")),
                    "role": (
                        f"one managed consumer; group state {str((broker or {}).get('group_state') or 'unknown')}"
                    ),
                },
            },
            "global_telemetry": {
                "coverage": {
                    "status": "servant table not present",
                    "missing_for_full_gate": {
                        "cost": "suite_telemetry_ledger is not installed",
                        "latency": "suite_telemetry_ledger is not installed",
                        "cpu": "suite_telemetry_ledger is not installed",
                    },
                },
                "summary": {
                    "event_count": 0,
                    "total_cost_usd": 0,
                    "latency_ms": {},
                    "cpu_snapshot_events": 0,
                    "by_source": {},
                },
            },
            "code_lines": None,
            "data_model": {
                "schema_version": "suite-data-model-v2",
                "parent_table": _FATHER,
                "tables": tables,
            },
        }

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("suite.overview", {"contract": "mother-father-child-v2"}),
        loader=load,
        ttl_seconds=30,
    )


def table_detail(context: RequestContext) -> dict[str, Any]:
    if context.request.query_params:
        raise ApiError(400, "invalid_suite_table_filter", "Suite table detail accepts no filters")
    table = str(context.request.path_params.get("table") or "").strip()

    def load() -> dict[str, Any]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                allowed = set(_registered_tables(cursor))
                if table not in allowed or table == _FATHER:
                    raise ApiError(404, "suite_table_not_registered", "Suite Child table is not registered")
                column_map = _columns(cursor, [table])
                rows = _registry_rows(cursor, table)
            connection.rollback()
        finally:
            connection.close()
        child = _registry_child(table, rows)
        return {
            "schema_version": "suite-table-detail-v2",
            "table": table,
            "source_label": "source: child table/internal",
            "columns": [{"name": name} for name in column_map.get(table, [])],
            "registry": {
                "schema_version": "suite-mother-table-contract-v2",
                "mother_table": "suite_data_registry",
                "children": [child],
                "violations": [],
            },
        }

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("suite.table", {"table": table, "contract": "mother-v2"}),
        loader=load,
        ttl_seconds=60,
    )


def register(registry: RouteRegistry) -> None:
    registry.register(
        RouteSpec(
            route_id="suite.overview",
            method="GET",
            path="/v2/suite/overview",
            module="suite",
            handler=overview,
            mutation=False,
            scopes=(),
            auth_required=False,
            response_schema="suite-overview-v2",
            description="Redis-first exact Mother/Father/Child architecture overview with PostgreSQL fallback.",
        )
    )
    registry.register(
        RouteSpec(
            route_id="suite.table.detail",
            method="GET",
            path="/v2/suite/tables/{table}",
            module="suite",
            handler=table_detail,
            mutation=False,
            scopes=(),
            auth_required=False,
            response_schema="suite-table-detail-v2",
            description="Mother-allowlisted Child schema and lane registration; no product rows are returned.",
        )
    )
