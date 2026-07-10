"""Provider-neutral servant catalogue reads."""

from __future__ import annotations

from backend.model_catalogue.service import (
    ModelCatalogueError,
    list_assignments,
    list_call_receipts,
    list_models,
)

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec


def catalogue(context: RequestContext):
    provider = str(context.request.query_params.get("provider") or "").strip().lower()
    availability = str(context.request.query_params.get("availability") or "").strip().lower()
    try:
        limit = int(context.request.query_params.get("limit") or 500)
    except ValueError:
        raise ApiError(400, "invalid_limit", "limit must be an integer", audit=True)
    connection = context.connection()
    try:
        return list_models(
            connection,
            provider=provider,
            availability=availability,
            limit=limit,
        )
    except ModelCatalogueError:
        raise ApiError(400, "invalid_model_catalogue_request", "model filters are invalid", audit=True)
    finally:
        connection.close()


def assignments(context: RequestContext):
    if context.request.query_params:
        raise ApiError(400, "invalid_model_assignment_request", "assignment list takes no filters", audit=True)
    connection = context.connection()
    try:
        return list_assignments(connection)
    finally:
        connection.close()


def receipts(context: RequestContext):
    try:
        limit = int(context.request.query_params.get("limit") or 200)
    except ValueError:
        raise ApiError(400, "invalid_limit", "limit must be an integer", audit=True)
    connection = context.connection()
    try:
        return list_call_receipts(connection, limit=limit)
    except ModelCatalogueError:
        raise ApiError(400, "invalid_model_receipts_request", "receipt limit is invalid", audit=True)
    finally:
        connection.close()


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="models.catalogue", method="GET", path="/v2/models",
        module="models_catalogue", handler=catalogue, mutation=False, scopes=(),
        auth_required=False,
        response_schema="suite-model-catalogue-v1",
        description="Provider-neutral callable-model catalogue from servant storage.",
    ))
    registry.register(RouteSpec(
        route_id="models.assignments", method="GET", path="/v2/models/assignments",
        module="models_catalogue", handler=assignments, mutation=False, scopes=(),
        auth_required=False,
        response_schema="suite-model-assignments-v1",
        description="Explicit model-to-gate assignments, separate from catalogue identity.",
    ))
    registry.register(RouteSpec(
        route_id="models.receipts", method="GET", path="/v2/models/receipts",
        module="models_catalogue", handler=receipts, mutation=False, scopes=(),
        auth_required=False,
        response_schema="suite-model-call-receipts-v1",
        description="Sanitized model call, token, cost, and latency receipts from servant storage.",
    ))
