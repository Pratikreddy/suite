"""Redis-first Finance Father reads with typed Child detail."""

from __future__ import annotations

from psycopg2.extras import RealDictCursor
from uuid import UUID

from backend.db.ids import stable_uuid
from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import FinanceDocumentRequest, FinanceTagRequest
from ..read_cache import cache_key, redis_first_read


def overview(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    if set(params) - {"preview_limit"}:
        raise ApiError(400, "invalid_finance_read", "Finance filters are invalid")
    try:
        limit = max(1, min(int(params.get("preview_limit") or 160), 500))
    except ValueError:
        raise ApiError(400, "invalid_finance_read", "Finance filters are invalid")

    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM finances
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    )
                    SELECT count(*)::int AS total FROM latest WHERE NOT is_tombstone
                """)
                total = int(cursor.fetchone()["total"])
                cursor.execute("""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM finances
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    )
                    SELECT f.finance_id, f.palimpsest_id, f.source_record_id, f.source_lane_id,
                           f.transaction_date, f.description_text, f.amount_minor, f.currency,
                           f.account_ref, f.original_payload, p.event_at,
                           COALESCE(ft.tags, '{}'::text[]) AS tags
                    FROM latest f JOIN palimpsest p USING(palimpsest_id)
                    LEFT JOIN finance_tags_current ft USING(palimpsest_id)
                    WHERE NOT f.is_tombstone AND p.state='active'
                    ORDER BY f.transaction_date DESC, f.finance_id DESC LIMIT %s
                """, (limit,))
                rows = [dict(row) for row in cursor.fetchall()]
            connection.rollback()
        finally:
            connection.close()
        preview = []
        sources: dict[str, int] = {}
        months: dict[str, int] = {}
        statements: dict[str, dict[str, object]] = {}
        for row in rows:
            raw = row.pop("original_payload", {}) or {}
            lane = str(row.get("source_lane_id") or "finance")
            month = str(row["transaction_date"])[:7]
            sources[lane] = sources.get(lane, 0) + 1
            months[month] = months.get(month, 0) + 1
            statement_id = str(raw.get("statement_id") or raw.get("source_file_id") or "")
            if statement_id:
                statements.setdefault(statement_id, {"statement_id": statement_id, "provider": raw.get("provider") or lane})
            preview.append({
                "finance_id": str(row["finance_id"]), "palimpsest_id": str(row["palimpsest_id"]),
                "source_record_id": row["source_record_id"], "date": str(row["transaction_date"]),
                "amount": float(row["amount_minor"]) / 100.0, "currency": row["currency"],
                "description_preview": row["description_text"], "ref": row["account_ref"],
                "source_kind": lane, "statement_id": statement_id,
                "tags": list(row.get("tags") or []),
            })
        return {"schema_version":"suite-finances-overview-v1", "source_label":"source: palimpsest father; detail: child table/internal",
                "breakdown":{"counts":{"transactions":total,"statements":len(statements),"pages":0,"alerts":0},
                "preview_transactions":preview,
                "by_source_kind":[{"source_kind":k,"count":v} for k,v in sorted(sources.items())],
                "months":[{"month":k,"count":v} for k,v in sorted(months.items(), reverse=True)],
                "statements_preview":list(statements.values()),
                "readiness":{"active_extractor":"PostgreSQL Child → Father","password_storage":"disabled"}}}

    return redis_first_read(context.config.extensions.get("redis_client"), key=cache_key("finances.overview", {"limit":limit}), loader=load)


def update_tags(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, FinanceTagRequest)
    assert context.principal is not None
    try:
        father_id = UUID(body.palimpsest_id)
    except ValueError:
        raise ApiError(400, "invalid_finance_tag", "Finance identity is invalid", audit=True)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """SELECT f.source_record_id FROM finances f JOIN palimpsest p USING(palimpsest_id)
                   WHERE f.palimpsest_id=%s AND f.source_record_id=%s AND p.state='active'
                   ORDER BY f.source_version DESC LIMIT 1 FOR SHARE""",
                (father_id, body.source_record_id),
            )
            if cursor.fetchone() is None:
                raise ApiError(404, "finance_not_found", "Finance transaction was not found")
            cursor.execute(
                "SELECT version,tags FROM finance_tags_current WHERE palimpsest_id=%s",
                (father_id,),
            )
            current = cursor.fetchone()
            version = int(current["version"] if current else 0) + 1
            tags = {str(item).strip() for item in (current["tags"] if current else []) if str(item).strip()}
            tag = body.tag.strip()
            if body.action == "clear":
                tags.clear()
            elif not tag:
                raise ApiError(400, "invalid_finance_tag", "A tag is required", audit=True)
            else:
                tags.add(tag)
            idempotency_key = context.request.headers.get("idempotency-key", "")
            cursor.execute(
                """INSERT INTO finance_tag_versions(
                       finance_tag_version_id,palimpsest_id,source_record_id,version,tags,actor,idempotency_key
                   ) VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(idempotency_key) DO NOTHING""",
                (stable_uuid("finance.tag.version", idempotency_key), father_id, body.source_record_id,
                 version, sorted(tags), context.principal.principal_name, idempotency_key),
            )
        connection.commit()
    except ApiError:
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise ApiError(409, "finance_tag_conflict", "Finance tag could not be saved", audit=True) from exc
    finally:
        connection.close()
    redis = context.config.extensions.get("redis_client")
    if redis is not None:
        try:
            redis.delete(cache_key("finances.overview", {"limit":160}))
        except Exception:
            pass
    return HandlerResult({"palimpsest_id":str(father_id),"source_record_id":body.source_record_id,"tags":sorted(tags)}, 201)


def extract_document(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, FinanceDocumentRequest)
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "finance.extract_document", "lane": "union_bank",
            "lock_scope": "lane:union_bank:extract", "payload": body.model_dump(),
            "priority": 100, "timeout_seconds": 1200,
        })
    finally:
        connection.close()
    return HandlerResult({"created": created, "job": job}, 201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec("finances.overview", "GET", "/v2/finances/overview", "finances", overview, False, (),
        auth_required=False, response_schema="suite-finances-overview-v1",
        description="Redis-first Finance Father overview with PostgreSQL fallback."))
    registry.register(RouteSpec("finances.tags.update", "POST", "/v2/finances/tags", "finances", update_tags, True,
        ("admin",), request_model=FinanceTagRequest, response_schema="suite-finance-tags-v1",
        idempotency_required=True, confirmation_required=True,
        description="Append one approved human Finance tag version in PostgreSQL."))
    registry.register(RouteSpec("finances.document.extract", "POST", "/v2/finances/document-jobs", "finances", extract_document, True,
        ("admin", "jobs.write"), request_model=FinanceDocumentRequest, response_schema="job",
        idempotency_required=True, confirmation_required=True,
        description="Queue one approved Finance PDF extraction without placing a password in Kafka."))
