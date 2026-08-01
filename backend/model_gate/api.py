"""Framework-neutral model-gate API payload functions."""

from __future__ import annotations

import uuid
from typing import Any, Mapping

from .contracts import (
    ModelGateConflictError,
    ModelGateDatabaseError,
    ModelGateValidationError,
    SpendAuthorization,
    SpendAuthorizationError,
    WalletGate,
)
from .providers import ModelProvider
from .service import (
    get_receipt,
    review_model_gate,
    run_model_gate,
    status_counts,
    validate_model_gate_request,
)


def _error(exc: Exception, *, operation: str) -> tuple[int, dict[str, Any]]:
    if isinstance(exc, SpendAuthorizationError):
        return 403, {"ok": False, "error": "model_gate_spend_denied", "detail": str(exc)}
    if isinstance(exc, ModelGateValidationError):
        return 400, {"ok": False, "error": f"invalid_model_gate_{operation}", "detail": str(exc)}
    if isinstance(exc, ModelGateConflictError):
        return 409, {"ok": False, "error": f"model_gate_{operation}_conflict", "detail": str(exc)}
    return 503, {
        "ok": False,
        "error": "model_gate_database_unavailable",
        "detail": str(exc),
    }


def validate_api_payload(
    connection: Any,
    body: Mapping[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    try:
        request = validate_model_gate_request(connection, body or {})
        return 200, {
            "ok": True,
            "valid": True,
            "request_hash": request.request_hash,
            "source_packet_hash": request.source_packet_hash,
            "output_schema_hash": request.output_schema_hash,
            "provider_called": False,
            "durable_write": False,
        }
    except (ModelGateValidationError, ModelGateConflictError, ModelGateDatabaseError) as exc:
        return _error(exc, operation="validation")


def run_api_payload(
    connection: Any,
    body: Mapping[str, Any] | None,
    provider: ModelProvider,
    *,
    authorization: SpendAuthorization = SpendAuthorization(),
    wallet: WalletGate = WalletGate(),
    allow_network: bool = False,
) -> tuple[int, dict[str, Any]]:
    try:
        result = run_model_gate(
            connection,
            body or {},
            provider,
            authorization=authorization,
            wallet=wallet,
            allow_network=allow_network,
        )
        return (201 if result.created else 200), {
            "ok": True,
            "created": result.created,
            "idempotent_replay": not result.created,
            "provider_called": result.provider_called,
            "receipt": dict(result.receipt),
            "durable_source": "postgresql.model_gate_receipts",
            "father_projection": "accepted_review_only",
        }
    except (ModelGateValidationError, ModelGateConflictError, ModelGateDatabaseError) as exc:
        return _error(exc, operation="run")


def review_api_payload(
    connection: Any,
    body: Mapping[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    try:
        result = review_model_gate(connection, body or {})
        return (201 if result.created else 200), {
            "ok": True,
            "created": result.created,
            "idempotent_replay": not result.created,
            "projection_status": result.projection_status,
            "review": dict(result.review),
        }
    except (ModelGateValidationError, ModelGateConflictError, ModelGateDatabaseError) as exc:
        return _error(exc, operation="review")


def receipt_api_payload(connection: Any, receipt_id: str) -> tuple[int, dict[str, Any]]:
    try:
        receipt = get_receipt(connection, uuid.UUID(receipt_id))
        if receipt is None:
            return 404, {"ok": False, "error": "model_gate_receipt_not_found"}
        return 200, {
            "ok": True,
            "source_label": "source: child table/internal",
            "receipt": receipt,
        }
    except (ValueError, ModelGateValidationError) as exc:
        return 400, {"ok": False, "error": "invalid_model_gate_receipt", "detail": str(exc)}
    except ModelGateDatabaseError as exc:
        return _error(exc, operation="receipt")
    except Exception:
        return 503, {"ok": False, "error": "model_gate_database_unavailable"}


def status_api_payload(connection: Any) -> tuple[int, dict[str, Any]]:
    try:
        return 200, {
            "ok": True,
            "source_label": "source: child table/internal",
            "provider_total_tokens_are_authoritative": True,
            "rows": list(status_counts(connection)),
        }
    except ModelGateDatabaseError as exc:
        return _error(exc, operation="status")
    except Exception:
        return 503, {"ok": False, "error": "model_gate_database_unavailable"}
