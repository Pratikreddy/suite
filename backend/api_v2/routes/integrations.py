"""Seven explicit routes for generated Obsidian, Pratikr, and site-event flows."""

from __future__ import annotations

from typing import Mapping

from backend.collectors.contracts import CollectorContractError, ProviderError
from backend.integrations import IntegrationConflict, IntegrationContractError
from backend.integrations.obsidian import create_export, status as obsidian_status
from backend.integrations.pratikr import (
    bundle_status,
    create_bundle,
    event_status,
    pull_events,
)
from backend.integrations.repository import get_receipt, receipt_response

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import ObsidianExportRequest, PratikrBundleRequest, PratikrEventPullRequest


def _conflict(exc: Exception) -> ApiError:
    code = getattr(exc, "code", "integration_failed")
    if code.endswith("unconfigured") or isinstance(exc, ProviderError):
        return ApiError(503, code, "integration is not configured or available", audit=True)
    if isinstance(exc, (IntegrationContractError, CollectorContractError, ValueError)):
        return ApiError(400, code, "integration request is invalid", audit=True)
    return ApiError(409, code, "integration request conflicts with current state", audit=True)


def _config(context: RequestContext, key: str):
    return context.config.extensions.get(key)


def _provider(context: RequestContext):
    providers = context.config.extensions.get("collector_providers", {})
    return providers.get("website_events") if isinstance(providers, Mapping) else None


def get_obsidian_status(context: RequestContext):
    conn = context.connection()
    try:
        return obsidian_status(conn, _config(context, "obsidian_config"))
    finally:
        conn.close()


def create_obsidian_export(context: RequestContext):
    assert isinstance(context.body, ObsidianExportRequest)
    conn = context.connection()
    try:
        result = create_export(
            conn, _config(context, "obsidian_config"), include_media=context.body.include_media,
            idempotency_key=context.request.headers.get("idempotency-key", ""),
        )
        return HandlerResult(result, 200 if result["replayed"] else 201)
    except (IntegrationConflict, IntegrationContractError, ValueError) as exc:
        raise _conflict(exc)
    finally:
        conn.close()


def get_obsidian_export(context: RequestContext):
    conn = context.connection()
    try:
        row = get_receipt(conn, context.request.path_params.get("export_id", ""))
        conn.rollback()
        if not row or str(row["lane"]) != "obsidian":
            raise ApiError(404, "obsidian_export_not_found", "export was not found")
        return receipt_response(row)
    except IntegrationContractError as exc:
        raise _conflict(exc)
    finally:
        conn.close()


def get_pratikr_status(context: RequestContext):
    conn = context.connection()
    try:
        return bundle_status(conn, _config(context, "pratikr_bundle_config"))
    finally:
        conn.close()


def create_pratikr_bundle(context: RequestContext):
    assert isinstance(context.body, PratikrBundleRequest)
    conn = context.connection()
    try:
        result = create_bundle(
            conn, _config(context, "pratikr_bundle_config"), kinds=context.body.kinds,
            include_media=context.body.include_media,
            idempotency_key=context.request.headers.get("idempotency-key", ""),
        )
        return HandlerResult(result, 200 if result["replayed"] else 201)
    except (IntegrationConflict, IntegrationContractError, ValueError) as exc:
        raise _conflict(exc)
    finally:
        conn.close()


def get_pratikr_events_status(context: RequestContext):
    conn = context.connection()
    try:
        return event_status(conn, _provider(context))
    finally:
        conn.close()


def pull_pratikr_events(context: RequestContext):
    assert isinstance(context.body, PratikrEventPullRequest)
    conn = context.connection()
    try:
        result = pull_events(
            conn, _provider(context), limit=context.body.limit,
            idempotency_key=context.request.headers.get("idempotency-key", ""),
        )
        return HandlerResult(result, 200 if result["replayed"] else 201)
    except (ProviderError, CollectorContractError, ValueError) as exc:
        raise _conflict(exc)
    finally:
        conn.close()


def register(registry: RouteRegistry) -> None:
    specs = (
        RouteSpec("obsidian.status", "GET", "/v2/integrations/obsidian/status", "integrations", get_obsidian_status, False, ("read",), response_schema="suite-obsidian-export-v1"),
        RouteSpec("obsidian.export.create", "POST", "/v2/integrations/obsidian/exports", "integrations", create_obsidian_export, True, ("export",), ObsidianExportRequest, "suite-consumption-export-receipt-v1", idempotency_required=True, confirmation_required=True),
        RouteSpec("obsidian.export.get", "GET", "/v2/integrations/obsidian/exports/{export_id}", "integrations", get_obsidian_export, False, ("read",), response_schema="suite-consumption-export-receipt-v1"),
        RouteSpec("pratikr.status", "GET", "/v2/integrations/pratikr/status", "integrations", get_pratikr_status, False, ("read",), response_schema="suite-pratikr-public-bundle-v1"),
        RouteSpec("pratikr.bundle.create", "POST", "/v2/integrations/pratikr/bundles", "integrations", create_pratikr_bundle, True, ("export",), PratikrBundleRequest, "suite-consumption-export-receipt-v1", idempotency_required=True, confirmation_required=True),
        RouteSpec("pratikr.events.pull", "POST", "/v2/integrations/pratikr/events/pull", "integrations", pull_pratikr_events, True, ("admin", "collectors.write"), PratikrEventPullRequest, "collector-run", idempotency_required=True, confirmation_required=True),
        RouteSpec("pratikr.events.status", "GET", "/v2/integrations/pratikr/events/status", "integrations", get_pratikr_events_status, False, ("admin",), response_schema="pratikr-events-status-v1"),
    )
    for spec in specs:
        registry.register(spec)
