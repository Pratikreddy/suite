"""Liveness and truthful PostgreSQL-backed status routes."""

from __future__ import annotations

import json
from pathlib import Path

from psycopg2.extras import RealDictCursor

from ..context import RequestContext
from ..manifest import RouteRegistry, RouteSpec


def live(context: RequestContext) -> dict[str, object]:
    return {
        "status": "ok",
        "service": context.config.server_version,
        "durable_truth": "postgresql.palimpsest",
    }


def status(context: RequestContext) -> dict[str, object]:
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT current_database() AS database_name,
                       (SELECT count(*) FROM suite_data_registry) AS registry_rows,
                       (SELECT count(*) FROM palimpsest WHERE state = 'active') AS active_father_rows,
                       (SELECT count(*) FROM agentops) AS agentops_rows
                """
            )
            row = dict(cursor.fetchone())
        connection.rollback()
    finally:
        connection.close()
    runtime: dict[str, object] = {}
    heartbeat_dir = context.config.extensions.get("heartbeat_dir")
    if heartbeat_dir:
        try:
            payload = json.loads((Path(str(heartbeat_dir)) / "orchestrator.json").read_text(encoding="utf-8"))
            components = payload.get("components") if isinstance(payload, dict) else {}
            whis = components.get("whis_responder") if isinstance(components, dict) else {}
            broker = components.get("broker_consumer") if isinstance(components, dict) else {}
            runtime = {
                "orchestrator": {
                    "ready": bool(payload.get("ready")),
                    "observed_at": str(payload.get("observed_at") or ""),
                },
                "whis_responder": {
                    "ready": bool((whis or {}).get("ready")),
                    "status": str((whis or {}).get("status") or "unavailable"),
                    "send_enabled": bool((whis or {}).get("send_enabled")),
                    "reply_count": int((whis or {}).get("reply_count") or 0),
                    "last_error": str((whis or {}).get("last_error") or "")[:240],
                },
                "broker_consumer": {
                    "ready": bool((broker or {}).get("ready")),
                    "group_state": str((broker or {}).get("group_state") or ""),
                    "ownership_state": str((broker or {}).get("ownership_state") or ""),
                    "member_count": int((broker or {}).get("member_count") or 0),
                },
            }
        except (OSError, ValueError, TypeError):
            runtime = {"orchestrator": {"ready": False, "observed_at": ""}}
    return {
        "status": "ok",
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        **row,
        "runtime": runtime,
    }


def register(registry: RouteRegistry) -> None:
    registry.register(
        RouteSpec(
            route_id="health.live",
            method="GET",
            path="/v2/health/live",
            module="health",
            handler=live,
            mutation=False,
            scopes=(),
            auth_required=False,
            description="Process liveness only; does not claim database readiness.",
        )
    )
    registry.register(
        RouteSpec(
            route_id="health.status",
            method="GET",
            path="/v2/health/status",
            module="health",
            handler=status,
            mutation=False,
            scopes=("read",),
            description="Read-only database and Father status.",
        )
    )
