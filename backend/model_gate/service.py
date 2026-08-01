"""Transactional model-gate run, duplicate, review, stale, and projection service."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Mapping

from backend.db.ids import palimpsest_id, registry_id
from backend.projection import ChildIdentity, FatherProjection, project_child
from backend.projection.contracts import sha256_json as projection_hash

from .contracts import (
    PRIVACY_RANK,
    ModelGateConflictError,
    ModelGateDatabaseError,
    ModelGateRunRequest,
    ModelGateValidationError,
    ReviewRequest,
    SpendAuthorization,
    SpendAuthorizationError,
    WalletGate,
    canonical_json,
    canonical_size,
    require_decimal,
    sha256_json,
)
from .ids import output_id, output_type_stable_id, receipt_id, review_id
from .postgres import ensure_idle
from .providers import ModelProvider, ProviderCallFailure, ProviderResult, provider_policy
from .schemas import (
    FatherOutput,
    OutputSchemaFailure,
    validate_normalized_output,
    validate_schema_contract,
    validate_stored_normalized_output,
)


RECEIPT_ROW_REGISTRY_ID = registry_id(
    "row_type", "model_gate_receipts", "model_output_receipt"
)
RECEIPT_SOURCE_REGISTRY_ID = registry_id(
    "source_lane", "model_gate_receipts", "model_provider"
)
REVIEW_ROW_REGISTRY_ID = registry_id(
    "row_type", "model_gate_reviews", "model_review_transition"
)
REVIEW_SOURCE_REGISTRY_ID = registry_id(
    "source_lane", "model_gate_reviews", "model_review_api"
)
SOURCE_LANE_ID = "model_provider"
ROW_TYPE = "model_output_receipt"


@dataclass(frozen=True)
class ReceiptResult:
    receipt: Mapping[str, Any]
    created: bool
    provider_called: bool


@dataclass(frozen=True)
class ReviewResult:
    review: Mapping[str, Any]
    created: bool
    projection_status: str = ""


def _db_helpers():
    try:
        from psycopg2.extras import Json, RealDictCursor
    except ImportError as exc:  # pragma: no cover - deployment dependency
        raise ModelGateDatabaseError("psycopg2 is required for the model gate") from exc
    return Json, RealDictCursor


def _money(value: Any) -> Decimal:
    return require_decimal(value, "money")


def _fetch_source_father(cursor: Any, source_id: uuid.UUID, *, for_update: bool) -> dict[str, Any]:
    suffix = " FOR SHARE" if for_update else ""
    cursor.execute(
        f"""
        SELECT palimpsest_id, row_type_registry_id, source_lane_registry_id,
               type_stable_id, kind, title, summary, body_text, state::text AS state,
               source_system, source_record_id, event_at, captured_at,
               privacy_level::text AS privacy_level, content_hash::text AS content_hash,
               tags, links, metadata, annotation
        FROM palimpsest
        WHERE palimpsest_id = %s{suffix}
        """,
        (source_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ModelGateValidationError("source_palimpsest_id does not exist")
    result = dict(row)
    if result["state"] != "active":
        raise ModelGateValidationError("source Father must be active")
    return result


def _validate_source_privacy(request: ModelGateRunRequest, source: Mapping[str, Any]) -> None:
    if PRIVACY_RANK[request.privacy_level] > PRIVACY_RANK[str(source["privacy_level"])]:
        raise ModelGateValidationError(
            f"model output privacy {request.privacy_level} is broader than source Father "
            f"{source['privacy_level']}"
        )


def _guard_provider(
    request: ModelGateRunRequest,
    provider: ModelProvider,
    *,
    authorization: SpendAuthorization,
    wallet: WalletGate,
    allow_network: bool,
) -> tuple[str, str]:
    policy = provider_policy(request.provider)
    policy.validate_provider(request, provider)
    if not policy.network and not policy.paid:
        return "", ""
    if provider.network and not allow_network:
        raise SpendAuthorizationError("network provider calls are disabled by default")
    now = datetime.now(UTC)
    if not authorization.approved:
        raise SpendAuthorizationError("explicit spend authorization is required")
    if authorization.provider != request.provider or authorization.model_id != request.model_id:
        raise SpendAuthorizationError("spend authorization does not match provider/model")
    if authorization.expires_at is None or authorization.expires_at.astimezone(UTC) <= now:
        raise SpendAuthorizationError("spend authorization is expired")
    if not wallet.allowed or wallet.provider != request.provider:
        raise SpendAuthorizationError("wallet/provider gate is not approved")
    if wallet.checked_at is None:
        raise SpendAuthorizationError("wallet check timestamp is missing")
    checked = wallet.checked_at.astimezone(UTC)
    if checked > now + timedelta(seconds=30) or now - checked > timedelta(minutes=5):
        raise SpendAuthorizationError("wallet check is stale or in the future")
    ceiling = request.expected_max_cost_usd
    if ceiling <= 0:
        raise SpendAuthorizationError("paid calls require a positive expected_max_cost_usd")
    if ceiling > _money(authorization.max_cost_usd):
        raise SpendAuthorizationError("expected cost exceeds explicit authorization")
    if ceiling > _money(wallet.per_call_limit_usd) or ceiling > _money(wallet.available_usd):
        raise SpendAuthorizationError("expected cost exceeds wallet balance or per-call limit")
    return authorization.authorization_ref, wallet.wallet_ref


def validate_model_gate_request(
    connection: Any,
    body: Mapping[str, Any],
    *,
    provider: ModelProvider | None = None,
) -> ModelGateRunRequest:
    """Validate exact hashes/schema/source/privacy without a provider call or write."""

    request = ModelGateRunRequest.from_mapping(body)
    validate_schema_contract(request)
    policy = provider_policy(request.provider)
    policy.validate_request(request)
    if provider is not None and (
        provider.name != request.provider or provider.model_id != request.model_id
    ):
        raise ModelGateValidationError("injected provider does not match request")
    ensure_idle(connection, "validation")
    _, RealDictCursor = _db_helpers()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            source = _fetch_source_father(cursor, request.source_palimpsest_id, for_update=False)
            _validate_source_privacy(request, source)
        connection.rollback()
        return request
    except (ModelGateValidationError, ModelGateConflictError, ModelGateDatabaseError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise ModelGateDatabaseError(
            "model-gate validation failed safely and the transaction was rolled back"
        ) from exc


_RECEIPT_HASH_FIELDS = (
    "model_receipt_id",
    "row_type_registry_id",
    "source_lane_registry_id",
    "palimpsest_id",
    "row_type",
    "source_lane_id",
    "type_stable_id",
    "source_system",
    "source_record_id",
    "source_version",
    "privacy_level",
    "event_at",
    "captured_at",
    "lineage",
    "source_palimpsest_id",
    "input_row_type_registry_id",
    "input_source_lane_registry_id",
    "gate_kind",
    "output_slot",
    "source_packet_ref",
    "source_packet",
    "source_packet_bytes",
    "source_packet_hash",
    "provider",
    "provider_request_id",
    "model_id",
    "provider_policy_version",
    "prompt_version",
    "prompt_hash",
    "output_schema_id",
    "output_schema_version",
    "output_schema",
    "output_schema_hash",
    "request_idempotency_key",
    "request_hash",
    "expected_max_cost_usd",
    "request_metadata",
    "raw_output_ref",
    "raw_output",
    "normalized_output_ref",
    "normalized_output",
    "output_id",
    "output_hash",
    "output_version",
    "tokens_input",
    "tokens_output",
    "tokens_total",
    "token_details",
    "cost_usd",
    "latency_ms",
    "started_at",
    "completed_at",
    "initial_state",
    "duplicate_class",
    "duplicate_of_receipt_id",
    "trust_state",
    "failure_class",
    "failure_reason",
    "spend_authorization_ref",
    "wallet_check_ref",
    "supersedes_model_receipt_id",
    "metadata",
)


def _receipt_content_hash(row: Mapping[str, Any]) -> str:
    payload = {"contract_version": 1}
    payload.update({field: row.get(field) for field in _RECEIPT_HASH_FIELDS})
    return sha256_json(payload)


def _request_hash_from_row(row: Mapping[str, Any]) -> str:
    payload = {
        "contract_version": 1,
        "request_idempotency_key": row["request_idempotency_key"],
        "source_palimpsest_id": row["source_palimpsest_id"],
        "gate_kind": row["gate_kind"],
        "output_slot": row["output_slot"],
        "source_packet_ref": row["source_packet_ref"],
        "source_packet_hash": row["source_packet_hash"],
        "provider": row["provider"],
        "model_id": row["model_id"],
        "prompt_version": row["prompt_version"],
        "prompt_hash": row["prompt_hash"],
        "output_schema_id": row["output_schema_id"],
        "output_schema_version": row["output_schema_version"],
        "output_schema_hash": row["output_schema_hash"],
        "privacy_level": row["privacy_level"],
        "provider_policy_version": row["provider_policy_version"],
        "expected_max_cost_usd": _money(row["expected_max_cost_usd"]),
        "metadata": row["request_metadata"],
    }
    return sha256_json(payload)


def _validated_receipt(row: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(row)
    if sha256_json(result["source_packet"]) != str(result["source_packet_hash"]):
        raise ModelGateDatabaseError("stored model receipt source packet hash is invalid")
    if canonical_size(result["source_packet"]) != int(result["source_packet_bytes"]):
        raise ModelGateDatabaseError("stored model receipt packet byte count is invalid")
    if sha256_json(result["output_schema"]) != str(result["output_schema_hash"]):
        raise ModelGateDatabaseError("stored model receipt output schema hash is invalid")
    if result.get("normalized_output") is not None and result.get("output_hash") is not None:
        if sha256_json(result["normalized_output"]) != str(result["output_hash"]):
            raise ModelGateDatabaseError("stored model receipt output hash is invalid")
    if _request_hash_from_row(result) != str(result["request_hash"]):
        raise ModelGateDatabaseError("stored model receipt request hash is invalid")
    if _receipt_content_hash(result) != str(result["content_hash"]):
        raise ModelGateDatabaseError("stored model receipt content hash is invalid")
    return result


def _insert_receipt(cursor: Any, row: dict[str, Any]) -> dict[str, Any]:
    Json, _ = _db_helpers()
    params = dict(row)
    for field in (
        "lineage",
        "source_packet",
        "output_schema",
        "request_metadata",
        "raw_output",
        "token_details",
        "metadata",
    ):
        params[field] = Json(params[field])
    params["normalized_output"] = (
        Json(params["normalized_output"]) if params["normalized_output"] is not None else None
    )
    cursor.execute(
        """
        INSERT INTO model_gate_receipts(
            model_receipt_id, row_type_registry_id, source_lane_registry_id,
            palimpsest_id, row_type, source_lane_id, type_stable_id, source_system,
            source_record_id, source_version, privacy_level, event_at, captured_at,
            content_hash, lineage, source_palimpsest_id, input_row_type_registry_id,
            input_source_lane_registry_id, gate_kind, output_slot, source_packet_ref,
            source_packet, source_packet_bytes, source_packet_hash, provider,
            provider_request_id, model_id, provider_policy_version, prompt_version,
            prompt_hash, output_schema_id, output_schema_version, output_schema,
            output_schema_hash, request_idempotency_key, request_hash,
            expected_max_cost_usd, request_metadata, raw_output_ref, raw_output,
            normalized_output_ref, normalized_output, output_id, output_hash,
            output_version, tokens_input, tokens_output, tokens_total, token_details,
            cost_usd, latency_ms, started_at, completed_at, initial_state,
            duplicate_class, duplicate_of_receipt_id, trust_state, failure_class,
            failure_reason, spend_authorization_ref, wallet_check_ref,
            supersedes_model_receipt_id, metadata
        ) VALUES (
            %(model_receipt_id)s, %(row_type_registry_id)s, %(source_lane_registry_id)s,
            %(palimpsest_id)s, %(row_type)s, %(source_lane_id)s, %(type_stable_id)s,
            %(source_system)s, %(source_record_id)s, %(source_version)s,
            %(privacy_level)s, %(event_at)s, %(captured_at)s, %(content_hash)s,
            %(lineage)s, %(source_palimpsest_id)s, %(input_row_type_registry_id)s,
            %(input_source_lane_registry_id)s, %(gate_kind)s, %(output_slot)s,
            %(source_packet_ref)s, %(source_packet)s, %(source_packet_bytes)s,
            %(source_packet_hash)s, %(provider)s, %(provider_request_id)s,
            %(model_id)s, %(provider_policy_version)s, %(prompt_version)s,
            %(prompt_hash)s, %(output_schema_id)s, %(output_schema_version)s,
            %(output_schema)s, %(output_schema_hash)s, %(request_idempotency_key)s,
            %(request_hash)s, %(expected_max_cost_usd)s, %(request_metadata)s,
            %(raw_output_ref)s, %(raw_output)s, %(normalized_output_ref)s,
            %(normalized_output)s, %(output_id)s, %(output_hash)s, %(output_version)s,
            %(tokens_input)s, %(tokens_output)s, %(tokens_total)s, %(token_details)s,
            %(cost_usd)s, %(latency_ms)s, %(started_at)s, %(completed_at)s,
            %(initial_state)s, %(duplicate_class)s, %(duplicate_of_receipt_id)s,
            %(trust_state)s, %(failure_class)s, %(failure_reason)s,
            %(spend_authorization_ref)s, %(wallet_check_ref)s,
            %(supersedes_model_receipt_id)s, %(metadata)s
        ) RETURNING *
        """,
        params,
    )
    return _validated_receipt(dict(cursor.fetchone()))


def _provider_failure_result(failure: ProviderCallFailure) -> dict[str, Any]:
    return {
        "provider_request_id": failure.provider_request_id,
        "raw_output_ref": failure.raw_output_ref,
        "raw_output": dict(failure.raw_output),
        "normalized_output_ref": None,
        "normalized_output": None,
        "output_hash": None,
        "tokens_input": 0,
        "tokens_output": 0,
        "tokens_total": 0,
        "token_details": {},
        "cost_usd": Decimal("0.00000000"),
        "latency_ms": failure.latency_ms,
        "started_at": failure.started_at,
        "completed_at": failure.completed_at,
        "initial_state": "failed",
        "trust_state": "failed",
        "failure_class": failure.failure_class,
        "failure_reason": str(failure),
    }


def run_model_gate(
    connection: Any,
    body: Mapping[str, Any],
    provider: ModelProvider,
    *,
    authorization: SpendAuthorization = SpendAuthorization(),
    wallet: WalletGate = WalletGate(),
    allow_network: bool = False,
    statement_timeout_ms: int = 30_000,
) -> ReceiptResult:
    """Run one bounded request and durably save candidate/duplicate/failure truth."""

    request = ModelGateRunRequest.from_mapping(body)
    validate_schema_contract(request)
    ensure_idle(connection, "run")
    timeout = max(1_000, min(int(statement_timeout_ms), 300_000))
    _, RealDictCursor = _db_helpers()
    provider_called = False
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SET LOCAL statement_timeout = %s", (timeout,))
            lock_names = sorted(
                (
                    f"model-gate:idempotency:{request.request_idempotency_key}",
                    (
                        f"model-gate:slot:{request.source_palimpsest_id}:"
                        f"{request.gate_kind}:{request.output_slot}"
                    ),
                )
            )
            for name in lock_names:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (name,))

            cursor.execute(
                "SELECT * FROM model_gate_receipts WHERE request_idempotency_key = %s",
                (request.request_idempotency_key,),
            )
            existing = cursor.fetchone()
            if existing is not None:
                receipt = _validated_receipt(dict(existing))
                if str(receipt["request_hash"]) != request.request_hash:
                    raise ModelGateConflictError(
                        "request_idempotency_key was already used for a different request"
                    )
                connection.commit()
                return ReceiptResult(receipt, created=False, provider_called=False)

            source = _fetch_source_father(cursor, request.source_palimpsest_id, for_update=True)
            _validate_source_privacy(request, source)
            authorization_ref, wallet_ref = _guard_provider(
                request,
                provider,
                authorization=authorization,
                wallet=wallet,
                allow_network=allow_network,
            )
            cursor.execute(
                """
                SELECT model_receipt_id, source_version
                FROM model_gate_receipts
                WHERE source_palimpsest_id = %s AND gate_kind = %s AND output_slot = %s
                ORDER BY source_version DESC
                LIMIT 1
                FOR UPDATE
                """,
                (request.source_palimpsest_id, request.gate_kind, request.output_slot),
            )
            prior_attempt = cursor.fetchone()
            attempt_version = 1 if prior_attempt is None else int(prior_attempt["source_version"]) + 1
            supersedes = None if prior_attempt is None else prior_attempt["model_receipt_id"]

            try:
                provider_called = True
                result = provider.run(request)
            except ProviderCallFailure as failure:
                outcome = _provider_failure_result(failure)
                father_output = None
            except Exception as exc:
                failure = ProviderCallFailure(
                    "provider adapter failed without a valid response",
                    failure_class="provider",
                    provider_request_id=f"client:{receipt_id(request.request_idempotency_key)}",
                    raw_output_ref="provider-error:adapter",
                    raw_output={"error_class": type(exc).__name__},
                )
                outcome = _provider_failure_result(failure)
                father_output = None
            else:
                outcome = {
                    "provider_request_id": result.provider_request_id,
                    "raw_output_ref": result.raw_output_ref,
                    "raw_output": dict(result.raw_output),
                    "normalized_output_ref": result.normalized_output_ref,
                    "normalized_output": dict(result.normalized_output),
                    "output_hash": sha256_json(result.normalized_output),
                    "tokens_input": result.tokens_input,
                    "tokens_output": result.tokens_output,
                    "tokens_total": result.tokens_total,
                    "token_details": dict(result.token_details),
                    "cost_usd": _money(result.cost_usd),
                    "latency_ms": result.latency_ms,
                    "started_at": result.started_at,
                    "completed_at": result.completed_at,
                    "initial_state": "candidate",
                    "trust_state": "candidate",
                    "failure_class": "",
                    "failure_reason": "",
                }
                try:
                    father_output = validate_normalized_output(request, result.normalized_output)
                except OutputSchemaFailure as exc:
                    outcome.update(
                        initial_state="failed",
                        trust_state="failed",
                        failure_class="schema",
                        failure_reason=str(exc),
                    )
                    father_output = None
                if provider.paid and _money(result.cost_usd) > request.expected_max_cost_usd:
                    outcome.update(
                        initial_state="failed",
                        trust_state="failed",
                        failure_class="authorization",
                        failure_reason="provider cost exceeded the explicitly approved request ceiling",
                    )
                    father_output = None

            duplicate_class = "none"
            duplicate_of = None
            if outcome["initial_state"] == "candidate":
                cursor.execute(
                    """
                    SELECT model_receipt_id, source_packet_hash::text AS source_packet_hash,
                           prompt_hash::text AS prompt_hash, provider, model_id
                    FROM model_gate_receipts
                    WHERE source_palimpsest_id = %s AND gate_kind = %s AND output_slot = %s
                      AND output_hash = %s
                      AND initial_state IN ('candidate', 'duplicate')
                    ORDER BY (initial_state = 'candidate') DESC, source_version ASC
                    LIMIT 1
                    """,
                    (
                        request.source_palimpsest_id,
                        request.gate_kind,
                        request.output_slot,
                        outcome["output_hash"],
                    ),
                )
                exact = cursor.fetchone()
                if exact is not None:
                    duplicate_of = exact["model_receipt_id"]
                    if (
                        exact["source_packet_hash"] == request.source_packet_hash
                        and exact["prompt_hash"] == request.prompt_hash
                        and exact["provider"] == request.provider
                        and exact["model_id"] == request.model_id
                    ):
                        duplicate_class = "same_source_packet"
                    else:
                        duplicate_class = "same_output_hash"
                    outcome["initial_state"] = "duplicate"
                    outcome["trust_state"] = "duplicate"

            stable_id = output_type_stable_id(
                request.source_palimpsest_id,
                request.gate_kind,
                request.output_slot,
            )
            output_father_id = palimpsest_id(
                RECEIPT_ROW_REGISTRY_ID,
                RECEIPT_SOURCE_REGISTRY_ID,
                stable_id,
            )
            output_uuid = None
            if outcome["initial_state"] in {"candidate", "duplicate"}:
                output_uuid = output_id(
                    request.source_palimpsest_id,
                    request.gate_kind,
                    request.output_slot,
                    request.output_schema_id,
                    request.output_schema_version,
                    str(outcome["output_hash"]),
                )
            completed_at = outcome["completed_at"]
            captured_at = max(completed_at, source["event_at"])
            child_id = receipt_id(request.request_idempotency_key)
            receipt_row: dict[str, Any] = {
                "model_receipt_id": child_id,
                "row_type_registry_id": RECEIPT_ROW_REGISTRY_ID,
                "source_lane_registry_id": RECEIPT_SOURCE_REGISTRY_ID,
                "palimpsest_id": output_father_id,
                "row_type": ROW_TYPE,
                "source_lane_id": SOURCE_LANE_ID,
                "type_stable_id": stable_id,
                "source_system": "model_gate",
                "source_record_id": stable_id,
                "source_version": attempt_version,
                "privacy_level": request.privacy_level,
                "event_at": source["event_at"],
                "captured_at": captured_at,
                "lineage": {
                    "contract_version": 1,
                    "source_palimpsest_id": str(request.source_palimpsest_id),
                    "source_packet_hash": request.source_packet_hash,
                    "request_hash": request.request_hash,
                    "provider_request_id": outcome["provider_request_id"],
                },
                "source_palimpsest_id": request.source_palimpsest_id,
                "input_row_type_registry_id": source["row_type_registry_id"],
                "input_source_lane_registry_id": source["source_lane_registry_id"],
                "gate_kind": request.gate_kind,
                "output_slot": request.output_slot,
                "source_packet_ref": request.source_packet_ref,
                "source_packet": dict(request.source_packet),
                "source_packet_bytes": canonical_size(request.source_packet),
                "source_packet_hash": request.source_packet_hash,
                "provider": request.provider,
                "provider_request_id": outcome["provider_request_id"],
                "model_id": request.model_id,
                "provider_policy_version": request.provider_policy_version,
                "prompt_version": request.prompt_version,
                "prompt_hash": request.prompt_hash,
                "output_schema_id": request.output_schema_id,
                "output_schema_version": request.output_schema_version,
                "output_schema": dict(request.output_schema),
                "output_schema_hash": request.output_schema_hash,
                "request_idempotency_key": request.request_idempotency_key,
                "request_hash": request.request_hash,
                "expected_max_cost_usd": request.expected_max_cost_usd,
                "request_metadata": dict(request.metadata),
                "raw_output_ref": outcome["raw_output_ref"],
                "raw_output": outcome["raw_output"],
                "normalized_output_ref": outcome["normalized_output_ref"],
                "normalized_output": outcome["normalized_output"],
                "output_id": output_uuid,
                "output_hash": outcome["output_hash"],
                "output_version": (
                    attempt_version
                    if outcome["initial_state"] in {"candidate", "duplicate"}
                    else None
                ),
                "tokens_input": outcome["tokens_input"],
                "tokens_output": outcome["tokens_output"],
                "tokens_total": outcome["tokens_total"],
                "token_details": outcome["token_details"],
                "cost_usd": outcome["cost_usd"],
                "latency_ms": outcome["latency_ms"],
                "started_at": outcome["started_at"],
                "completed_at": completed_at,
                "initial_state": outcome["initial_state"],
                "duplicate_class": duplicate_class,
                "duplicate_of_receipt_id": duplicate_of,
                "trust_state": outcome["trust_state"],
                "failure_class": outcome["failure_class"],
                "failure_reason": outcome["failure_reason"],
                "spend_authorization_ref": authorization_ref,
                "wallet_check_ref": wallet_ref,
                "supersedes_model_receipt_id": supersedes,
                "metadata": {
                    "provider_total_tokens_authoritative": True,
                    "network_call": bool(provider.network),
                    "paid_call": bool(provider.paid),
                    "schema_valid": father_output is not None,
                },
            }
            receipt_row["content_hash"] = _receipt_content_hash(receipt_row)
            created = _insert_receipt(cursor, receipt_row)

            cursor.execute(
                """
                SELECT receipt.*
                FROM model_gate_current_state AS state
                JOIN model_gate_receipts AS receipt
                  ON receipt.model_receipt_id = state.model_receipt_id
                WHERE state.source_palimpsest_id = %s
                  AND state.gate_kind = %s AND state.output_slot = %s
                  AND state.current_state = 'accepted'
                  AND state.model_receipt_id <> %s
                ORDER BY state.attempt_version DESC
                LIMIT 1
                """,
                (
                    request.source_palimpsest_id,
                    request.gate_kind,
                    request.output_slot,
                    child_id,
                ),
            )
            accepted_prior = cursor.fetchone()
            if (
                accepted_prior is not None
                and str(accepted_prior["source_packet_hash"]) != request.source_packet_hash
            ):
                _auto_stale_receipt(
                    cursor,
                    _validated_receipt(dict(accepted_prior)),
                    observed_hash=request.source_packet_hash,
                    observed_ref=request.source_packet_ref,
                    trigger_receipt_id=child_id,
                    reviewed_at=captured_at,
                )
        connection.commit()
        return ReceiptResult(created, created=True, provider_called=provider_called)
    except (ModelGateValidationError, ModelGateConflictError, ModelGateDatabaseError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise ModelGateDatabaseError(
            "model-gate run failed safely and the transaction was rolled back"
        ) from exc


def _child_identity(receipt: Mapping[str, Any]) -> ChildIdentity:
    return ChildIdentity(
        child_table="model_gate_receipts",
        child_id=receipt["model_receipt_id"],
        row_type_registry_id=receipt["row_type_registry_id"],
        source_lane_registry_id=receipt["source_lane_registry_id"],
        palimpsest_id=receipt["palimpsest_id"],
        row_type=receipt["row_type"],
        source_lane_id=receipt["source_lane_id"],
        type_stable_id=receipt["type_stable_id"],
        source_system=receipt["source_system"],
        source_record_id=receipt["source_record_id"],
        source_version=int(receipt["source_version"]),
        privacy_level=str(receipt["privacy_level"]),  # type: ignore[arg-type]
        event_at=receipt["event_at"],
        captured_at=receipt["captured_at"],
        content_hash=str(receipt["content_hash"]),
        lineage=dict(receipt["lineage"]),
    )


def _father_projection(receipt: Mapping[str, Any], output: FatherOutput, *, state: str) -> FatherProjection:
    model_summary = {
        "receipt_id": str(receipt["model_receipt_id"]),
        "output_id": str(receipt["output_id"]),
        "source_palimpsest_id": str(receipt["source_palimpsest_id"]),
        "source_packet_hash": str(receipt["source_packet_hash"]),
        "provider": receipt["provider"],
        "provider_request_id": receipt["provider_request_id"],
        "model_id": receipt["model_id"],
        "prompt_version": receipt["prompt_version"],
        "prompt_hash": str(receipt["prompt_hash"]),
        "output_schema_id": receipt["output_schema_id"],
        "output_schema_version": receipt["output_schema_version"],
        "output_hash": str(receipt["output_hash"]),
        "output_version": receipt["output_version"],
        "tokens_total": receipt["tokens_total"],
        "cost_usd": format(_money(receipt["cost_usd"]), "f"),
        "latency_ms": receipt["latency_ms"],
        "trust_state": "accepted" if state == "active" else "stale",
    }
    # Exact packets, raw output, normalized body, model metadata, and model
    # annotations remain in the admin-only Child receipt.  Father receives only
    # the accepted display summary and the receipt/provenance pointer.
    metadata = {"model_gate_summary": model_summary}
    annotation = {
        "model_gate": {
            "current_receipt_id": str(receipt["model_receipt_id"]),
            "accepted_output_id": str(receipt["output_id"]),
            "trust_state": "accepted" if state == "active" else "stale",
        },
    }
    tags = ("model-gate", str(receipt["gate_kind"]))
    links = (
        {
            "kind": "source_father",
            "palimpsest_id": str(receipt["source_palimpsest_id"]),
        },
        {
            "kind": "model_receipt",
            "model_receipt_id": str(receipt["model_receipt_id"]),
        },
    )
    return FatherProjection(
        kind=f"model_output.{receipt['gate_kind']}",
        title=output.title,
        summary=output.summary,
        body_text=output.summary,
        state=state,  # type: ignore[arg-type]
        privacy_level=str(receipt["privacy_level"]),  # type: ignore[arg-type]
        tags=tags,
        links=links,
        metadata=metadata,
        annotation=annotation,
    )


def _retract_receipt_father(cursor: Any, receipt: Mapping[str, Any]) -> None:
    Json, _ = _db_helpers()
    cursor.execute(
        """
        SELECT palimpsest_id, state::text AS state, metadata
        FROM palimpsest
        WHERE palimpsest_id = %s
        FOR UPDATE
        """,
        (receipt["palimpsest_id"],),
    )
    father = cursor.fetchone()
    if father is None or father["state"] != "active":
        return
    if father["metadata"].get("_suite_projection", {}).get("child_id") != str(
        receipt["model_receipt_id"]
    ):
        return
    output = validate_stored_normalized_output(
        str(receipt["output_schema_id"]),
        int(receipt["output_schema_version"]),
        receipt["output_schema"],
        str(receipt["output_schema_hash"]),
        receipt["normalized_output"],
    )
    projection = _father_projection(receipt, output, state="superseded")
    child = _child_identity(receipt)
    new_projection_hash = projection_hash(projection.durable_payload(child))
    existing_metadata = dict(father["metadata"])
    contract = dict(existing_metadata["_suite_projection"])
    contract["projection_hash"] = new_projection_hash
    metadata = {**dict(projection.metadata), "_suite_projection": contract}
    cursor.execute(
        """
        UPDATE palimpsest
        SET state = 'superseded', content_hash = %s, metadata = %s,
            annotation = %s
        WHERE palimpsest_id = %s
        """,
        (
            new_projection_hash,
            Json(metadata),
            Json(dict(projection.annotation)),
            receipt["palimpsest_id"],
        ),
    )


def _insert_review(
    cursor: Any,
    request: ReviewRequest,
    *,
    from_state: str,
    version: int,
    supersedes: uuid.UUID | None,
    reviewed_at: datetime,
    privacy_level: str,
) -> dict[str, Any]:
    Json, _ = _db_helpers()
    model_review_id = review_id(request.receipt_id, version)
    payload = {
        "contract_version": 1,
        "model_review_id": model_review_id,
        "registry_id": REVIEW_ROW_REGISTRY_ID,
        "source_lane_registry_id": REVIEW_SOURCE_REGISTRY_ID,
        "model_receipt_id": request.receipt_id,
        "version": version,
        "request_hash": request.request_hash,
        "from_state": from_state,
        "to_state": request.to_state,
        "reviewer": request.reviewer,
        "reason": request.reason,
        "trust_state": request.trust_state,
        "privacy_level": privacy_level,
        "duplicate_of_receipt_id": request.duplicate_of_receipt_id,
        "observed_source_packet_hash": request.observed_source_packet_hash or None,
        "observed_source_packet_ref": request.observed_source_packet_ref or None,
        "reviewed_at": reviewed_at,
        "supersedes_model_review_id": supersedes,
        "metadata": dict(request.metadata),
    }
    review_hash = sha256_json(payload)
    cursor.execute(
        """
        INSERT INTO model_gate_reviews(
            model_review_id, registry_id, source_lane_registry_id,
            model_receipt_id, version, review_idempotency_key, request_hash,
            from_state, to_state, reviewer, reason, trust_state,
            privacy_level, duplicate_of_receipt_id, observed_source_packet_hash,
            observed_source_packet_ref, reviewed_at, supersedes_model_review_id,
            review_hash, metadata
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        ) RETURNING *
        """,
        (
            model_review_id,
            REVIEW_ROW_REGISTRY_ID,
            REVIEW_SOURCE_REGISTRY_ID,
            request.receipt_id,
            version,
            request.review_idempotency_key,
            request.request_hash,
            from_state,
            request.to_state,
            request.reviewer,
            request.reason,
            request.trust_state,
            privacy_level,
            request.duplicate_of_receipt_id,
            request.observed_source_packet_hash or None,
            request.observed_source_packet_ref or None,
            reviewed_at,
            supersedes,
            review_hash,
            Json(dict(request.metadata)),
        ),
    )
    return dict(cursor.fetchone())


def _auto_stale_receipt(
    cursor: Any,
    receipt: Mapping[str, Any],
    *,
    observed_hash: str,
    observed_ref: str,
    trigger_receipt_id: uuid.UUID,
    reviewed_at: datetime,
) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT model_review_id, version
        FROM model_gate_reviews
        WHERE model_receipt_id = %s
        ORDER BY version DESC
        LIMIT 1
        FOR UPDATE
        """,
        (receipt["model_receipt_id"],),
    )
    prior = cursor.fetchone()
    version = 1 if prior is None else int(prior["version"]) + 1
    _retract_receipt_father(cursor, receipt)
    request = ReviewRequest.from_mapping(
        {
            "receipt_id": str(receipt["model_receipt_id"]),
            "review_idempotency_key": f"auto-stale:{trigger_receipt_id}",
            "to_state": "stale",
            "reviewer": "model-gate-system",
            "reason": "source packet changed; prior accepted output is no longer current truth",
            "trust_state": "stale",
            "observed_source_packet_hash": observed_hash,
            "observed_source_packet_ref": observed_ref,
            "metadata": {"trigger_receipt_id": str(trigger_receipt_id)},
        }
    )
    return _insert_review(
        cursor,
        request,
        from_state="accepted",
        version=version,
        supersedes=None if prior is None else prior["model_review_id"],
        reviewed_at=reviewed_at,
        privacy_level=str(receipt["privacy_level"]),
    )


def review_model_gate(
    connection: Any,
    body: Mapping[str, Any],
    *,
    statement_timeout_ms: int = 30_000,
) -> ReviewResult:
    request = ReviewRequest.from_mapping(body)
    ensure_idle(connection, "review")
    timeout = max(1_000, min(int(statement_timeout_ms), 300_000))
    _, RealDictCursor = _db_helpers()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SET LOCAL statement_timeout = %s", (timeout,))
            for name in sorted(
                (
                    f"model-gate:review-idem:{request.review_idempotency_key}",
                    f"model-gate:receipt:{request.receipt_id}",
                )
            ):
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (name,))
            cursor.execute(
                "SELECT * FROM model_gate_reviews WHERE review_idempotency_key = %s",
                (request.review_idempotency_key,),
            )
            existing = cursor.fetchone()
            if existing is not None:
                if str(existing["request_hash"]) != request.request_hash:
                    raise ModelGateConflictError(
                        "review_idempotency_key was already used for a different review"
                    )
                connection.commit()
                return ReviewResult(dict(existing), created=False)

            cursor.execute(
                """
                SELECT receipt.*, state.current_state::text AS current_state,
                       state.latest_review_id, state.latest_review_version
                FROM model_gate_receipts AS receipt
                JOIN model_gate_current_state AS state USING(model_receipt_id)
                WHERE receipt.model_receipt_id = %s
                FOR UPDATE OF receipt
                """,
                (request.receipt_id,),
            )
            raw_receipt = cursor.fetchone()
            if raw_receipt is None:
                raise ModelGateValidationError("model receipt does not exist")
            receipt = _validated_receipt(dict(raw_receipt))
            current_state = str(raw_receipt["current_state"])
            version = int(raw_receipt["latest_review_version"] or 0) + 1
            supersedes = raw_receipt["latest_review_id"]
            projection_status = ""
            if request.to_state == "accepted":
                if current_state not in {"candidate", "semantic_duplicate"}:
                    raise ModelGateConflictError(
                        f"cannot accept receipt from state {current_state}"
                    )
                output = validate_stored_normalized_output(
                    str(receipt["output_schema_id"]),
                    int(receipt["output_schema_version"]),
                    receipt["output_schema"],
                    str(receipt["output_schema_hash"]),
                    receipt["normalized_output"],
                )
                projected = project_child(
                    connection,
                    _child_identity(receipt),
                    _father_projection(receipt, output, state="active"),
                )
                projection_status = projected.status
            elif request.to_state == "stale":
                if current_state not in {"candidate", "semantic_duplicate", "accepted"}:
                    raise ModelGateConflictError(f"cannot mark {current_state} receipt stale")
                if request.observed_source_packet_hash == str(receipt["source_packet_hash"]):
                    raise ModelGateValidationError("stale review requires a changed source packet hash")
                _retract_receipt_father(cursor, receipt)
            elif request.to_state == "semantic_duplicate":
                if current_state != "candidate":
                    raise ModelGateConflictError(
                        f"cannot mark semantic duplicate from state {current_state}"
                    )
            elif request.to_state == "rejected" and current_state not in {
                "candidate",
                "semantic_duplicate",
            }:
                raise ModelGateConflictError(f"cannot reject receipt from state {current_state}")

            review = _insert_review(
                cursor,
                request,
                from_state=current_state,
                version=version,
                supersedes=supersedes,
                reviewed_at=datetime.now(UTC),
                privacy_level=str(receipt["privacy_level"]),
            )
        connection.commit()
        return ReviewResult(review, created=True, projection_status=projection_status)
    except (ModelGateValidationError, ModelGateConflictError, ModelGateDatabaseError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise ModelGateDatabaseError(
            "model-gate review failed safely and the transaction was rolled back"
        ) from exc


def get_receipt(connection: Any, model_receipt_id: uuid.UUID | str) -> dict[str, Any] | None:
    receipt_uuid = uuid.UUID(str(model_receipt_id))
    ensure_idle(connection, "receipt read")
    _, RealDictCursor = _db_helpers()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute(
                """
                SELECT receipt.*, state.current_state::text AS current_state,
                       state.current_trust_state::text AS current_trust_state,
                       state.latest_review_id, state.latest_review_version,
                       state.latest_reviewer, state.latest_reason
                FROM model_gate_receipts AS receipt
                JOIN model_gate_current_state AS state USING(model_receipt_id)
                WHERE receipt.model_receipt_id = %s
                """,
                (receipt_uuid,),
            )
            row = cursor.fetchone()
            result = None if row is None else _validated_receipt(dict(row))
        connection.rollback()
        return result
    except ModelGateDatabaseError:
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise ModelGateDatabaseError("model-gate receipt read failed safely") from exc


def status_counts(connection: Any) -> tuple[dict[str, Any], ...]:
    ensure_idle(connection, "status read")
    _, RealDictCursor = _db_helpers()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute(
                """
                SELECT state.current_state::text AS state, state.provider, state.model_id,
                       count(*)::bigint AS receipt_count,
                       coalesce(sum(receipt.tokens_total), 0)::bigint
                           AS provider_reported_total_tokens,
                       coalesce(sum(receipt.cost_usd), 0)::numeric(18,8) AS cost_usd
                FROM model_gate_current_state AS state
                JOIN model_gate_receipts AS receipt USING(model_receipt_id)
                GROUP BY state.current_state, state.provider, state.model_id
                ORDER BY state.current_state, state.provider, state.model_id
                """
            )
            rows = tuple(dict(row) for row in cursor.fetchall())
        connection.rollback()
        return rows
    except Exception as exc:
        connection.rollback()
        raise ModelGateDatabaseError("model-gate status read failed safely") from exc
