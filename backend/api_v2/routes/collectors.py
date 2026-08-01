"""Collector control-plane status and bounded runs."""

from __future__ import annotations

from dataclasses import asdict
from typing import Mapping

from psycopg2.extras import RealDictCursor

from backend.collectors.service import preflight_collector, run_collector

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import CollectorRunRequest


def status(context: RequestContext) -> dict[str, object]:
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT source.collector_source_id, source.lane,
                       source.provider AS provider_name,
                       source.configuration_key, source.status::text, source.last_started_at,
                       source.last_finished_at,
                       checkpoint.cursor, checkpoint.generation AS checkpoint_version,
                       checkpoint.last_successful_run_id
                FROM collector_sources AS source
                LEFT JOIN collector_checkpoints AS checkpoint USING(collector_source_id)
                ORDER BY source.lane, source.provider, source.collector_source_id
                """
            )
            rows = [dict(row) for row in cursor.fetchall()]
        connection.rollback()
    finally:
        connection.close()
    return {"source_label": "source: child table/internal", "rows": rows}


def execute(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, CollectorRunRequest)
    providers = context.config.extensions.get("collector_providers", {})
    if not isinstance(providers, Mapping) or body.source_lane_id not in providers:
        raise ApiError(503, "collector_provider_unavailable", "collector provider unavailable")
    provider = providers[body.source_lane_id]
    connection = context.connection()
    try:
        if body.mode == "preflight":
            state = preflight_collector(connection, body.source_lane_id, provider)
            return HandlerResult(
                data={"lane": body.source_lane_id, "status": state, "provider_called": False}
            )
        result = run_collector(
            connection,
            body.source_lane_id,
            provider,
            idempotency_key=context.request.headers.get("idempotency-key", ""),
            limit=body.limit,
        )
        return HandlerResult(data=asdict(result), status_code=201 if not result.replayed else 200)
    except ValueError:
        raise ApiError(400, "invalid_collector_request", "collector request is invalid", audit=True)
    finally:
        connection.close()


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="collectors.status", method="GET", path="/v2/collectors/status",
        module="collectors", handler=status, mutation=False, scopes=("admin",),
        response_schema="collector-status", description="Collector source/checkpoint admin status.",
    ))
    registry.register(RouteSpec(
        route_id="collectors.execute", method="POST", path="/v2/collectors/execute",
        module="collectors", handler=execute, mutation=True,
        scopes=("admin", "collectors.write"), request_model=CollectorRunRequest,
        response_schema="collector-run", idempotency_required=True,
        confirmation_required=True, description="Preflight or run one bounded injected collector.",
    ))
