"""Bounded Redis-first reads for the remaining typed Tool pages."""

from __future__ import annotations

from psycopg2.extras import RealDictCursor

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..read_cache import cache_key, redis_first_read


_TABLES = {
    "media": ("media", "media_id,media_kind,mime_type,size_bytes,dimensions"),
    "maps": ("maps", "map_id,map_key,subject,geo_scope,annotations"),
    "charts": ("charts", "chart_id,chart_key,subject,chart_type,series"),
    "youtube": ("youtube", "youtube_id,video_id,channel_id,title,watch_action"),
    "notes": ("notes", "note_id,apple_note_id,folder_name,title,body_text,attachment_count"),
    "gmail": ("gmail", "gmail_id,message_id,thread_id,subject,from_address,snippet,labels"),
    "articles": ("articles", "article_id,canonical_url,author,article_text,published_at"),
}


def page(context: RequestContext) -> dict[str, object]:
    tool = str(context.request.path_params.get("tool") or "")
    if tool not in _TABLES:
        raise ApiError(404, "tool_page_not_found", "Tool page is unavailable")
    raw_limit = str(context.request.query_params.get("limit") or "200")
    if set(context.request.query_params) - {"limit"}:
        raise ApiError(400, "invalid_tool_page_filter", "Only a row limit is accepted", audit=True)
    try:
        limit = max(1, min(500, int(raw_limit)))
    except ValueError:
        raise ApiError(400, "invalid_tool_page_limit", "Tool page limit is invalid", audit=True)
    table, detail = _TABLES[tool]
    detail_select = ",".join(f"child.{name.strip()}" for name in detail.split(","))
    canonical_cte = ", canonical AS (SELECT *, row_number() OVER (PARTITION BY original_sha256 ORDER BY event_at DESC,palimpsest_id DESC) AS asset_rank FROM latest)" if tool == "media" else ""
    source_table = "canonical" if tool == "media" else "latest"
    latest_lane_filter = (
        "WHERE source_lane_id='local_media'" if tool == "media"
        else "WHERE source_lane_id='youtube_created'" if tool == "youtube"
        else ""
    )
    lane_filter = " AND child.asset_rank=1" if tool == "media" else ""
    count_lane_filter = " AND asset_rank=1" if tool == "media" else ""

    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    f"""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM {table}
                      {latest_lane_filter}
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    ){canonical_cte}
                    SELECT child.palimpsest_id,child.source_record_id,child.source_lane_id,
                           child.source_system,child.row_type,child.event_at,child.captured_at,
                           child.original_payload AS metadata_json,{detail_select},
                           father.title,father.summary,father.body_text AS father_text
                    FROM {source_table} child JOIN palimpsest father USING(palimpsest_id)
                    WHERE NOT child.is_tombstone AND child.state='active' AND father.state='active'
                          {lane_filter}
                    ORDER BY child.event_at DESC,child.palimpsest_id DESC LIMIT %s
                    """,
                    (limit,),
                )
                rows = [dict(row) for row in cursor.fetchall()]
                cursor.execute(
                    f"""WITH latest AS (
                        SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                        FROM {table}
                        {latest_lane_filter}
                        ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC)
                        {canonical_cte}
                        SELECT count(*) FROM {source_table} WHERE NOT is_tombstone AND state='active'
                              {count_lane_filter}"""
                )
                total = int(cursor.fetchone()["count"])
            connection.rollback()
        finally:
            connection.close()
        for row in rows:
            row["palimpsest_id"] = str(row["palimpsest_id"])
            for key in ("media_id", "map_id", "chart_id", "youtube_id", "note_id", "gmail_id", "article_id"):
                if row.get(key) is not None:
                    row[key] = str(row[key])
            if tool == "media":
                row["content_url"] = f"/v2/media-content/{row['palimpsest_id']}"
        return {
            "schema_version": "suite-tool-page-v1",
            "tool": tool,
            "source_label": "source: palimpsest father; detail: child table/internal",
            "row_count": total,
            "rows": rows,
        }

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("tool_page", {"tool": tool, "limit": limit}),
        loader=load,
    )


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="tool_pages.read", method="GET", path="/v2/tool-pages/{tool}",
        module="tool_pages", handler=page, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-tool-page-v1",
        description="Bounded Redis-first Father read with explicitly labelled Child detail.",
    ))
