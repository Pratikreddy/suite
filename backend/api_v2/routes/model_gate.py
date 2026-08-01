"""Validated model-gate reads, provider calls, and human review transitions."""

from __future__ import annotations

from typing import Mapping

from backend.model_gate.api import (
    receipt_api_payload,
    review_api_payload,
    run_api_payload,
    status_api_payload,
    validate_api_payload,
)
from backend.model_gate.contracts import SpendAuthorization, WalletGate

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import ModelGatePayload
from .common import domain_result


def status(context: RequestContext):
    connection = context.connection()
    try:
        code, payload = status_api_payload(connection)
    finally:
        connection.close()
    return domain_result(code, payload)


def receipt(context: RequestContext):
    connection = context.connection()
    try:
        code, payload = receipt_api_payload(
            connection, str(context.request.path_params.get("receipt_id") or "")
        )
    finally:
        connection.close()
    return domain_result(code, payload)


def validate(context: RequestContext):
    body = context.body
    assert isinstance(body, ModelGatePayload)
    connection = context.connection()
    try:
        code, payload = validate_api_payload(connection, body.payload)
    finally:
        connection.close()
    return domain_result(code, payload)


def run(context: RequestContext):
    body = context.body
    assert isinstance(body, ModelGatePayload)
    provider_name = str(body.payload.get("provider") or "")
    model_config = context.config.extensions.get("model_gate", {})
    if not isinstance(model_config, Mapping):
        raise ApiError(503, "model_gate_unavailable", "model gate is unavailable")
    providers = model_config.get("providers", {})
    if not isinstance(providers, Mapping) or provider_name not in providers:
        raise ApiError(503, "model_provider_unavailable", "model provider is unavailable")
    authorization = model_config.get("spend_authorization", SpendAuthorization())
    wallet = model_config.get("wallet", WalletGate())
    allow_network = model_config.get("allow_network", False)
    if not isinstance(authorization, SpendAuthorization) or not isinstance(wallet, WalletGate):
        raise ApiError(503, "model_gate_config_invalid", "model gate is unavailable")
    if not isinstance(allow_network, bool):
        raise ApiError(503, "model_gate_config_invalid", "model gate is unavailable")
    connection = context.connection()
    try:
        code, payload = run_api_payload(
            connection,
            body.payload,
            providers[provider_name],
            authorization=authorization,
            wallet=wallet,
            allow_network=allow_network,
        )
    finally:
        connection.close()
    return domain_result(code, payload)


def review(context: RequestContext):
    body = context.body
    assert isinstance(body, ModelGatePayload)
    connection = context.connection()
    try:
        code, payload = review_api_payload(connection, body.payload)
    finally:
        connection.close()
    return domain_result(code, payload)


def register_status(registry: RouteRegistry) -> None:
    """Keep the Enrichment page's approved read contract; old writes stay absent."""

    registry.register(RouteSpec(
        route_id="model_gate.status", method="GET", path="/v2/model-gate/status",
        module="model_gate", handler=status, mutation=False, scopes=("admin",),
        response_schema="model-gate-status", description="Model receipt status counts (admin detail).",
    ))


def register(registry: RouteRegistry) -> None:
    register_status(registry)
    registry.register(RouteSpec(
        route_id="model_gate.receipt.get", method="GET",
        path="/v2/model-gate/receipts/{receipt_id}", module="model_gate",
        handler=receipt, mutation=False, scopes=("admin",),
        response_schema="model-gate-receipt", description="One internal model receipt; secrets are redacted.",
    ))
    registry.register(RouteSpec(
        route_id="model_gate.validate", method="POST", path="/v2/model-gate/validate",
        module="model_gate", handler=validate, mutation=False, scopes=("admin",),
        request_model=ModelGatePayload, response_schema="model-gate-validation",
        csrf_for_session=False, description="Read-only exact packet/schema/hash validation; no provider call.",
    ))
    registry.register(RouteSpec(
        route_id="model_gate.run", method="POST", path="/v2/model-gate/run",
        module="model_gate", handler=run, mutation=True,
        scopes=("admin", "spend", "model_gate.run"), request_model=ModelGatePayload,
        response_schema="model-gate-receipt", idempotency_required=True,
        confirmation_required=True, description="Explicitly authorized provider call and durable receipt.",
    ))
    registry.register(RouteSpec(
        route_id="model_gate.review", method="POST", path="/v2/model-gate/review",
        module="model_gate", handler=review, mutation=True,
        scopes=("admin", "review"), request_model=ModelGatePayload,
        response_schema="model-gate-review", idempotency_required=True,
        confirmation_required=True, description="Append a human review and project accepted Father truth.",
    ))
