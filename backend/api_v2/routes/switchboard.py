"""Redis-first Switchboard Father reads."""

from __future__ import annotations

from psycopg2.extras import RealDictCursor

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..read_cache import cache_key, redis_first_read


def rows(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    if set(params) - {"limit"}:
        raise ApiError(400, "invalid_switchboard_read", "Switchboard filters are invalid")
    try:
        limit = max(1, min(int(params.get("limit") or 200), 500))
    except ValueError:
        raise ApiError(400, "invalid_switchboard_read", "Switchboard filters are invalid")

    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM switchboard
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    )
                    SELECT count(*)::int AS total FROM latest WHERE NOT is_tombstone
                """)
                total = int(cursor.fetchone()["total"])
                cursor.execute("""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM switchboard
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    )
                    SELECT s.switchboard_id,s.palimpsest_id,s.source_record_id,s.source_lane_id,
                           s.control_event_type,s.subject_key,s.actor,s.status_from,s.status_to,s.details,
                           p.title,p.summary,p.event_at
                    FROM latest s JOIN palimpsest p USING(palimpsest_id)
                    WHERE NOT s.is_tombstone AND p.state='active'
                    ORDER BY p.event_at DESC,p.palimpsest_id DESC LIMIT %s
                """, (limit,))
                values = [dict(row) for row in cursor.fetchall()]
            connection.rollback()
        finally:
            connection.close()
        return {"schema_version":"suite-switchboard-rows-v1", "source_label":"source: palimpsest father; detail: child table/internal", "total":total, "rows":values}

    return redis_first_read(context.config.extensions.get("redis_client"), key=cache_key("switchboard.rows", {"limit":limit}), loader=load)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec("switchboard.rows", "GET", "/v2/switchboard/rows", "switchboard", rows, False, (),
        auth_required=False, response_schema="suite-switchboard-rows-v1",
        description="Redis-first Switchboard Father rows with PostgreSQL fallback."))
