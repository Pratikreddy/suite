"""Liveness and truthful PostgreSQL-backed status routes."""

from __future__ import annotations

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
    return {
        "status": "ok",
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        **row,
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
