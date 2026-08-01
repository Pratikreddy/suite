"""Father-backed repository reads and source-evidence mention writes."""

from __future__ import annotations

from psycopg2.extras import RealDictCursor

from backend.children.repos.repository import record_mention

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import RepositoryMentionRequest
from ..pagination import decode_cursor, encode_cursor


_REPOSITORY_QUERY = frozenset({"limit", "cursor"})


def list_repositories(context: RequestContext) -> dict[str, object]:
    query = context.request.query_params
    if set(query.keys()) - _REPOSITORY_QUERY:
        raise ApiError(
            400,
            "invalid_repository_list",
            "repository list filters are invalid",
            audit=True,
        )
    try:
        limit = int(query.get("limit", "50"))
    except ValueError:
        raise ApiError(400, "invalid_limit", "limit must be an integer", audit=True)
    if not 1 <= limit <= 100:
        raise ApiError(400, "invalid_limit", "limit must be between 1 and 100", audit=True)
    clauses = [
        "source_system = 'repos'",
        "kind = 'repos.repo'",
        "state = 'active'",
    ]
    parameters: list[object] = []
    cursor_value = str(query.get("cursor") or "").strip()
    if cursor_value:
        try:
            cursor_time, cursor_id = decode_cursor(cursor_value, namespace="repositories-list")
        except ValueError:
            raise ApiError(
                400,
                "invalid_repository_cursor",
                "repository cursor is invalid",
                audit=True,
            )
        clauses.append("(event_at, palimpsest_id) < (%s, %s)")
        parameters.extend((cursor_time, cursor_id))
    where_sql = " AND ".join(f"({clause})" for clause in clauses)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT
                    (SELECT count(*) FROM repos) AS repositories,
                    (SELECT count(*) FROM repo_mentions) AS mentions,
                    (SELECT count(*) FROM repo_checkouts
                     WHERE status::text = 'verified') AS verified_checkouts,
                    (SELECT count(*) FROM repo_mentions
                     WHERE resolution::text <> 'linked') AS review_unresolved,
                    (SELECT count(*) FROM palimpsest
                     WHERE source_system = 'repos' AND kind = 'repos.repo'
                       AND state = 'active') AS father_total
                """
            )
            summary = dict(cursor.fetchone())
            cursor.execute(
                f"""
                SELECT palimpsest_id, kind, title, summary, source_system,
                       source_record_id, event_at, privacy_level::text,
                       tags, links, metadata
                FROM palimpsest
                WHERE {where_sql}
                ORDER BY event_at DESC, palimpsest_id DESC
                LIMIT %s
                """,
                [*parameters, limit + 1],
            )
            raw_rows = [dict(row) for row in cursor.fetchall()]
        connection.rollback()
    finally:
        connection.close()
    has_more = len(raw_rows) > limit
    rows = raw_rows[:limit]
    next_cursor = ""
    if has_more and rows:
        next_cursor = encode_cursor(
            "repositories-list",
            rows[-1]["event_at"],
            rows[-1]["palimpsest_id"],
        )
    counts = {
        "repositories": int(summary["repositories"]),
        "mentions": int(summary["mentions"]),
        "verified_checkouts": int(summary["verified_checkouts"]),
        "review_unresolved": int(summary["review_unresolved"]),
    }
    page = {
        "limit": limit,
        "returned": len(rows),
        "has_more": has_more,
        "next_cursor": next_cursor,
    }
    return {
        "schema_version": "suite-repositories-list-v1",
        "source_label": "source: palimpsest father",
        "summary_source_label": "source: child table/internal evidence counts",
        "total": int(summary["father_total"]),
        "summary": counts,
        "limit": limit,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "page": page,
        "rows": rows,
    }


def create_mention(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, RepositoryMentionRequest)
    connection = context.connection()
    try:
        row, created = record_mention(connection, **body.model_dump(exclude_none=True))
    except ValueError:
        raise ApiError(400, "invalid_repository_mention", "repository mention is invalid", audit=True)
    finally:
        connection.close()
    return HandlerResult(
        data={"created": created, "mention": row, "source_label": "source: child table/internal"},
        status_code=201 if created else 200,
    )


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="repos.list", method="GET", path="/v2/repos",
        module="repos", handler=list_repositories, mutation=False, scopes=("read",),
        response_schema="suite-repositories-list-v1",
        description="Cursor-paged repository product list with exact evidence totals.",
    ))
    registry.register(RouteSpec(
        route_id="repos.mentions.create", method="POST", path="/v2/repos/mentions",
        module="repos", handler=create_mention, mutation=True,
        scopes=("admin", "repos.write"), request_model=RepositoryMentionRequest,
        response_schema="repository-mention", idempotency_required=True,
        confirmation_required=True, description="Record repository source evidence and Father linkage.",
    ))
