"""Redis-first AI Chat reads and queue-only historical import requests."""

from __future__ import annotations

from uuid import UUID

from backend.aichats.service import AIChatQueryError, conversation_detail, conversation_summary, list_conversations
from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import AIChatHistoricalImportRequest
from ..read_cache import cache_key, redis_first_read


def _redis(context: RequestContext):
    return context.config.extensions.get("redis_client")


def conversations(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    if set(params.keys()) - {"limit", "lane", "q"}:
        raise ApiError(400, "invalid_aichat_list", "AI Chat list filters are invalid", audit=True)
    try:
        limit = int(params.get("limit") or 50)
    except ValueError:
        raise ApiError(400, "invalid_aichat_list", "AI Chat list filters are invalid", audit=True)
    lane = str(params.get("lane") or "")
    query = str(params.get("q") or "")
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return list_conversations(connection, limit=limit, lane=lane, query=query)
        except AIChatQueryError:
            raise ApiError(400, "invalid_aichat_list", "AI Chat list filters are invalid", audit=True)
        finally:
            connection.close()
    return redis_first_read(
        _redis(context),
        key=cache_key("aichats.conversations", {"limit": limit, "lane": lane, "q": query}),
        loader=load,
    )


def detail(context: RequestContext) -> dict[str, object]:
    raw = str(context.request.path_params.get("conversation_id") or "")
    try:
        conversation_id = str(UUID(raw))
    except ValueError:
        raise ApiError(400, "invalid_aichat_conversation", "conversation ID is invalid", audit=True)
    params = context.request.query_params
    if set(params.keys()) - {"limit", "offset", "view"}:
        raise ApiError(400, "invalid_aichat_conversation", "AI Chat detail filters are invalid", audit=True)
    try:
        limit = int(params.get("limit") or 100)
        offset = int(params.get("offset") or 0)
    except ValueError:
        raise ApiError(400, "invalid_aichat_conversation", "AI Chat detail filters are invalid", audit=True)
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            payload = conversation_detail(connection, conversation_id, limit=limit, offset=offset, view=str(params.get("view") or "chat"))
        except AIChatQueryError:
            raise ApiError(400, "invalid_aichat_conversation", "AI Chat detail filters are invalid", audit=True)
        finally:
            connection.close()
        if payload is None:
            raise ApiError(404, "aichat_conversation_not_found", "conversation was not found")
        return payload
    return redis_first_read(
        _redis(context),
        key=cache_key("aichats.detail", {"id": conversation_id, "limit": limit, "offset": offset, "view": str(params.get("view") or "chat")}),
        loader=load,
    )


def import_status(context: RequestContext) -> dict[str, object]:
    """Return only the tiny latest AI Chat job summaries needed by the UI."""

    params = context.request.query_params
    if set(params.keys()) - {"limit"}:
        raise ApiError(400, "invalid_aichat_import_status", "AI Chat status filters are invalid", audit=True)
    try:
        limit = max(1, min(int(params.get("limit") or 8), 20))
    except ValueError:
        raise ApiError(400, "invalid_aichat_import_status", "AI Chat status filters are invalid", audit=True)
    connection = context.connection()
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT job_id, status::text AS status, attempt_count, max_attempts,
                       created_at, updated_at, completed_at, heartbeat_at,
                       CASE
                           WHEN status = 'dead_letter' THEN left(COALESCE(NULLIF(dead_letter_reason, ''), last_error), 240)
                           WHEN status = 'retry_wait' THEN left(last_error, 240)
                           ELSE ''
                       END AS error,
                       CASE WHEN status = 'succeeded' THEN result ELSE '{}'::jsonb END AS result
                FROM suite_jobs
                WHERE lane = 'aichats' AND job_type = 'aichat.historical_import'
                ORDER BY created_at DESC, job_id DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = []
            for raw in cursor.fetchall():
                row = dict(raw)
                result = row.pop("result", {}) if isinstance(row.get("result"), dict) else {}
                row["counts"] = result.get("counts", {}) if row["status"] == "succeeded" else {}
                rows.append(row)
        connection.rollback()
    finally:
        connection.close()
    return {
        "schema_version": "suite-aichat-import-status-v1",
        "count": len(rows),
        "running": any(row["status"] in {"queued", "running", "retry_wait"} for row in rows),
        "rows": rows,
    }


def summary(context: RequestContext) -> dict[str, object]:
    if context.request.query_params:
        raise ApiError(400, "invalid_aichat_summary", "AI Chat summary has no filters", audit=True)
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return conversation_summary(connection)
        finally:
            connection.close()
    return redis_first_read(_redis(context), key=cache_key("aichats.summary", {}), loader=load)


def request_import(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, AIChatHistoricalImportRequest)
    configured = context.config.extensions.get("aichat_import_sources", {})
    if body.source_label not in configured:
        raise ApiError(
            409, "aichat_import_source_unconfigured",
            "the named historical source is not deliberately configured", audit=True,
        )
    idempotency = context.request.headers.get("idempotency-key", "")
    request = {
        "idempotency_key": idempotency,
        "job_type": "aichat.historical_import",
        "lane": "aichats",
        "lock_scope": f"lane:aichats:source:{body.source_label}",
        "payload": {"source_label": body.source_label, "mode": "append_upsert"},
        "priority": 100,
        "timeout_seconds": 3600,
    }
    connection = context.connection()
    try:
        job, created = submit_job(connection, request)
    except (ValueError, RuntimeError):
        raise ApiError(409, "aichat_import_job_conflict", "import job conflicts with current state", audit=True)
    finally:
        connection.close()
    return HandlerResult({"created": created, "job": job}, 201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        "aichats.conversations.list", "GET", "/v2/aichats/conversations", "aichats",
        conversations, False, (), response_schema="suite-aichat-conversations-v1",
        auth_required=False,
        description="Redis-first conversation list backed by exact Father projections.",
    ))
    registry.register(RouteSpec(
        "aichats.imports.status", "GET", "/v2/aichats/import-status", "aichats",
        import_status, False, (), response_schema="suite-aichat-import-status-v1",
        auth_required=False,
        description="Small sanitized AI Chat import status; never returns job payloads or paths.",
    ))
    registry.register(RouteSpec(
        "aichats.summary", "GET", "/v2/aichats/summary", "aichats",
        summary, False, (), response_schema="suite-aichat-summary-v1",
        auth_required=False,
        description="Small exact AI Chat totals from conversation Fathers.",
    ))
    registry.register(RouteSpec(
        "aichats.conversations.get", "GET", "/v2/aichats/conversations/{conversation_id}",
        "aichats", detail, False, (),
        response_schema="suite-aichat-conversation-detail-v1",
        auth_required=False,
        description="Redis-first selected conversation with normalized Child messages.",
    ))
    registry.register(RouteSpec(
        "aichats.historical_import.request", "POST", "/v2/aichats/historical-imports",
        "aichats", request_import, True, ("admin", "jobs.write"),
        request_model=AIChatHistoricalImportRequest, response_schema="job",
        idempotency_required=True, confirmation_required=True,
        description="Queue append/upsert import for a deliberately configured source label; paths are forbidden.",
    ))
