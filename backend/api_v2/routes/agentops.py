"""Explicit Agent Ops child/admin reads and append-only writes."""

from __future__ import annotations

from backend.agentops.api import write_api_payload
from backend.agentops.postgres import read_agentops_snapshot

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import AgentOpsWriteRequest
from ..read_cache import invalidate_calendar_days
from .common import domain_result


def list_entries(context: RequestContext) -> dict[str, object]:
    statuses = context.request.query_params.getlist("status") or ["active"]
    privacy = context.request.query_params.getlist("privacy") or [
        "private", "internal", "public_safe"
    ]
    connection = context.connection()
    try:
        entries = read_agentops_snapshot(connection, statuses=statuses, privacy_levels=privacy)
    except ValueError:
        raise ApiError(400, "invalid_agentops_filter", "Agent Ops filters are invalid", audit=True)
    finally:
        connection.close()
    return {
        "source_label": "source: child table/internal",
        "admin_exception": True,
        "rows": [entry.export_payload() for entry in entries],
    }


def write_entry(context: RequestContext):
    body = context.body
    assert isinstance(body, AgentOpsWriteRequest)
    payload = body.model_dump(exclude_none=True)
    header_key = context.request.headers.get("idempotency-key", "")
    if header_key != payload["idempotency_key"]:
        raise ApiError(
            409,
            "idempotency_mismatch",
            "Idempotency-Key must match body idempotency_key",
            audit=True,
        )
    connection = context.connection()
    try:
        status, result = write_api_payload(connection, payload)
        entry = result.get("entry") if isinstance(result, dict) else None
        father_id = entry.get("palimpsest_id") if isinstance(entry, dict) else None
        if status in {200, 201} and father_id:
            invalidate_calendar_days(
                context.config.extensions.get("redis_client"), connection, [str(father_id)]
            )
    finally:
        connection.close()
    return domain_result(status, result)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="agentops.entries.list", method="GET", path="/v2/agentops/entries",
        module="agentops", handler=list_entries, mutation=False, scopes=("admin",),
        response_schema="agentops-admin-snapshot",
        description="Explicitly labeled Agent Ops child/admin snapshot.",
    ))
    registry.register(RouteSpec(
        route_id="agentops.entries.create", method="POST", path="/v2/agentops/entries",
        module="agentops", handler=write_entry, mutation=True,
        scopes=("admin", "agentops.write"), request_model=AgentOpsWriteRequest,
        response_schema="agentops-entry", idempotency_required=True,
        confirmation_required=True, description="Append one durable Agent Ops table version.",
    ))
