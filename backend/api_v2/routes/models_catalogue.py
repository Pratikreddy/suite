"""Provider-neutral servant catalogue reads."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from psycopg2.extras import RealDictCursor

from backend.agentops.repository import write_agentops_entry
from backend.model_catalogue.service import (
    canonical_model_maker,
    ModelCatalogueError,
    list_assignments,
    list_call_receipts,
    list_models,
    sync_openrouter_live_vlms,
)
from backend.db.ids import stable_uuid

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import (
    ModelAssignmentUpdateRequest,
    ModelMakerApprovalUpdateRequest,
    OpenRouterCatalogueRefreshRequest,
)


def refresh_openrouter_vlms(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, OpenRouterCatalogueRefreshRequest)
    from openrouter import OpenRouter, __version__ as openrouter_sdk_version
    from .wallet import _key, _sdk_payload, _secret_path

    key = _key(_secret_path(context))
    if not key:
        raise ApiError(409, "openrouter_not_configured", "Configure OpenRouter in Wallet first", audit=True)
    try:
        with OpenRouter(api_key=key, timeout_ms=30_000) as client:
            response = client.models.list(
                input_modalities="image",
                output_modalities="text",
                sort="pricing-low-to-high",
            )
        payload = _sdk_payload(response)
        if not isinstance(payload, dict):
            raise ModelCatalogueError("OpenRouter SDK returned an invalid model response")
        connection = context.connection()
        try:
            result = sync_openrouter_live_vlms(
                connection,
                payload,
                checked_at=datetime.now(UTC),
                sdk_version=openrouter_sdk_version,
            )
        finally:
            connection.close()
    except ModelCatalogueError as exc:
        raise ApiError(502, "openrouter_catalogue_invalid", str(exc), audit=True) from exc
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(502, "openrouter_catalogue_unavailable", "OpenRouter catalogue refresh failed", audit=True) from exc
    from ..read_cache import invalidate_read_namespace
    invalidate_read_namespace(context.config.extensions.get("redis_client"), "annotations.static")
    return HandlerResult(result)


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


def maker_approvals(context: RequestContext) -> dict[str, object]:
    if context.request.query_params:
        raise ApiError(400, "invalid_model_maker_gate_request", "maker gate takes no filters", audit=True)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                WITH makers AS (
                    SELECT ltrim(lower(model_maker),'~') AS model_maker,
                           count(*) AS model_count
                    FROM suite_models
                    WHERE btrim(model_maker)<>''
                    GROUP BY ltrim(lower(model_maker),'~')
                ), latest_gate AS (
                    SELECT DISTINCT ON (ltrim(lower(model_maker),'~'))
                           ltrim(lower(model_maker),'~') AS model_maker,
                           is_approved,revision,approval_agentops_id,created_at
                    FROM suite_model_maker_approval_versions
                    ORDER BY ltrim(lower(model_maker),'~'),created_at DESC,revision DESC
                )
                SELECT makers.model_maker,
                       COALESCE(gate.is_approved,FALSE) AS is_approved,
                       COALESCE(gate.revision,0) AS revision,
                       gate.approval_agentops_id,
                       makers.model_count
                FROM makers
                LEFT JOIN latest_gate gate USING(model_maker)
                ORDER BY makers.model_maker
            """)
            rows = [dict(row) for row in cursor.fetchall()]
        connection.rollback()
        return {"rows": rows, "approved": [row["model_maker"] for row in rows if row["is_approved"]]}
    finally:
        connection.close()


def update_maker_approval(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, ModelMakerApprovalUpdateRequest)
    maker = canonical_model_maker(body.model_maker)
    approved = body.action == "approve"
    request_key = str(context.request.headers.get("idempotency-key") or "")
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT count(*) AS total FROM suite_models WHERE ltrim(lower(model_maker),'~')=%s", (maker,))
            if int(cursor.fetchone()["total"]) == 0:
                raise ApiError(404, "model_maker_unknown", "Model company is not in the catalogue", audit=True)
            cursor.execute("""
                SELECT model_maker_approval_version_id,revision,is_approved
                FROM suite_model_maker_approval_versions
                WHERE ltrim(lower(model_maker),'~')=%s
                ORDER BY created_at DESC,revision DESC LIMIT 1 FOR UPDATE
            """, (maker,))
            previous = cursor.fetchone()
            if previous and bool(previous["is_approved"]) == approved:
                connection.rollback()
                return HandlerResult({"saved": True, "model_maker": maker, "is_approved": approved, "unchanged": True})
            logical_key = "suite.approval.annotation-model-company." + hashlib.sha256(maker.encode()).hexdigest()[:16]
            cursor.execute("SELECT agentops_id FROM agentops WHERE logical_key=%s ORDER BY version DESC LIMIT 1", (logical_key,))
            latest = cursor.fetchone()
        connection.rollback()
        approval, _ = write_agentops_entry(connection, {
            "logical_key": logical_key,
            "idempotency_key": "model-company-" + hashlib.sha256(request_key.encode()).hexdigest()[:32],
            "entry_type": "approval",
            "title": f"Annotation model company {'approved' if approved else 'revoked'}: {maker}",
            "content_markdown": f"The user {'approved' if approved else 'revoked'} {maker} models for visibility in Annotation card selectors. This does not select a model or run a paid call.",
            "instructions_markdown": "Do not treat catalogue presence as approval. Only companies active in the maker gate may appear in Annotation model choices.",
            "status": "active", "owner_id": "suite-user", "privacy_level": "internal",
            "effective_at": datetime.now(UTC).isoformat(), "proofs": [], "relationships": [],
            "tags": ["annotation", "model-company", "approval"],
            "metadata": {"model_maker": maker, "is_approved": approved, "paid_call": False},
            "expected_previous_agentops_id": str(latest["agentops_id"]) if latest else "",
        })
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT model_maker_approval_version_id,revision
                FROM suite_model_maker_approval_versions
                WHERE ltrim(lower(model_maker),'~')=%s
                ORDER BY created_at DESC,revision DESC LIMIT 1 FOR UPDATE
            """, (maker,))
            previous = cursor.fetchone()
            revision = int(previous["revision"]) + 1 if previous else 1
            row_id = stable_uuid("servant.model-maker-approval", maker, revision)
            servant_key = "maker-gate-" + hashlib.sha256(request_key.encode()).hexdigest()
            cursor.execute("""
                INSERT INTO suite_model_maker_approval_versions(
                  model_maker_approval_version_id,model_maker,revision,is_approved,
                  approval_agentops_id,idempotency_key,supersedes_model_maker_approval_version_id
                ) VALUES(%s,%s,%s,%s,%s,%s,%s)
            """, (row_id,maker,revision,approved,approval.agentops_id,servant_key,
                  previous["model_maker_approval_version_id"] if previous else None))
        connection.commit()
    except ApiError:
        connection.rollback(); raise
    except Exception:
        connection.rollback(); raise
    finally:
        connection.close()
    from ..read_cache import invalidate_read_namespace
    invalidate_read_namespace(context.config.extensions.get("redis_client"), "annotations.static")
    return HandlerResult({"saved": True, "model_maker": maker, "is_approved": approved, "revision": revision})


def update_assignment(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, ModelAssignmentUpdateRequest)
    connection = context.connection()
    try:
        with connection.cursor() as cursor:
            if body.action == "clear":
                cursor.execute("""UPDATE suite_model_assignments SET is_active=FALSE
                    WHERE gate_key=%s AND assignment_role=%s AND is_active""",
                    (body.gate_key,body.assignment_role))
                connection.commit()
                return HandlerResult({"saved":True,"cleared":True,"gate_key":body.gate_key,
                    "assignment_role":body.assignment_role})
            if not body.provider_model_id:
                raise ApiError(400,"wallet_model_missing","Select a model",audit=True)
            cursor.execute("""
                SELECT model.suite_model_id
                FROM suite_models model
                JOIN suite_model_assignments allowed
                  ON allowed.suite_model_id=model.suite_model_id
                 AND allowed.gate_key=%s
                 AND allowed.assignment_role='allowed'
                 AND allowed.is_active
                WHERE model.api_provider='openrouter'
                  AND model.provider_model_id=%s
                  AND model.availability='available'
                  AND 'text'=ANY(model.output_modalities)
                  AND (
                    (%s='annotation_text' AND 'text'=ANY(model.input_modalities)
                      AND NOT (model.input_modalities && ARRAY['image','images','vision']::text[]))
                    OR
                    (%s='annotation_visual' AND model.input_modalities && ARRAY['image','images','vision']::text[])
                  )
            """, (body.gate_key, body.provider_model_id, body.gate_key, body.gate_key))
            model = cursor.fetchone()
            if model is None:
                raise ApiError(
                    400,
                    "wallet_model_not_allowed_for_gate",
                    "Selected model is not approved or cannot do this model category",
                    audit=True,
                )
            cursor.execute("""
                SELECT agentops_id FROM agentops
                WHERE logical_key='suite.approval.annotation-minimal-prompts'
                ORDER BY version DESC LIMIT 1
            """)
            approval = cursor.fetchone()
            if approval is None:
                raise ApiError(409, "wallet_approval_missing", "Wallet assignment approval is missing", audit=True)
            if body.assignment_role == "primary":
                cursor.execute("""
                    UPDATE suite_model_assignments SET is_active=FALSE
                    WHERE gate_key=%s AND assignment_role='primary' AND is_active
                """, (body.gate_key,))
            assignment_id = stable_uuid(
                "servant.model.assignment", body.gate_key, body.assignment_role,
                "openrouter", body.provider_model_id,
            )
            cursor.execute("""
                INSERT INTO suite_model_assignments(
                  assignment_id,suite_model_id,gate_key,assignment_role,priority,
                  is_active,approval_agentops_id,metadata
                ) VALUES(%s,%s,%s,%s,%s,TRUE,%s,%s)
                ON CONFLICT(suite_model_id,gate_key,assignment_role) DO UPDATE SET
                  priority=EXCLUDED.priority,is_active=TRUE,
                  approval_agentops_id=EXCLUDED.approval_agentops_id,
                  metadata=EXCLUDED.metadata
            """, (assignment_id, model[0], body.gate_key, body.assignment_role,
                  body.priority, approval[0], '{"surface":"annotation_wallet"}'))
        connection.commit()
    except ApiError:
        connection.rollback(); raise
    except Exception:
        connection.rollback(); raise
    finally:
        connection.close()
    return HandlerResult({"saved": True, "gate_key": body.gate_key,
        "assignment_role": body.assignment_role, "provider_model_id": body.provider_model_id})


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="models.catalogue.refresh-openrouter", method="POST",
        path="/v2/models/refresh/openrouter", module="models_catalogue",
        handler=refresh_openrouter_vlms, mutation=True, scopes=("admin",),
        request_model=OpenRouterCatalogueRefreshRequest,
        response_schema="suite-model-catalogue-refresh-v1",
        idempotency_required=True, confirmation_required=True,
        description="Refresh image-input/text-output OpenRouter models through the official SDK.",
    ))
    registry.register(RouteSpec(
        route_id="models.catalogue", method="GET", path="/v2/models",
        module="models_catalogue", handler=catalogue, mutation=False, scopes=(),
        auth_required=False,
        response_schema="suite-model-catalogue-v1",
        description="Provider-neutral callable-model catalogue from servant storage.",
    ))
    registry.register(RouteSpec(
        route_id="models.assignments.update", method="POST", path="/v2/models/assignments",
        module="models_catalogue", handler=update_assignment, mutation=True,
        scopes=("admin",), request_model=ModelAssignmentUpdateRequest,
        response_schema="suite-model-assignment-update-v1", idempotency_required=True,
        confirmation_required=True, description="Set an approved Annotation primary or backup servant assignment.",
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
    registry.register(RouteSpec(
        route_id="models.maker-approvals", method="GET", path="/v2/models/maker-approvals",
        module="models_catalogue", handler=maker_approvals, mutation=False, scopes=(),
        auth_required=False, response_schema="suite-model-maker-approvals-v1",
        description="User-controlled model-company gate for Annotation selectors.",
    ))
    registry.register(RouteSpec(
        route_id="models.maker-approvals.update", method="POST", path="/v2/models/maker-approvals",
        module="models_catalogue", handler=update_maker_approval, mutation=True,
        scopes=("admin",), request_model=ModelMakerApprovalUpdateRequest,
        response_schema="suite-model-maker-approval-update-v1", idempotency_required=True,
        confirmation_required=True, description="Approve or revoke one model company for Annotation selectors.",
    ))
