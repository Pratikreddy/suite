"""Redis-first Website Events reads and Kafka-queued pulls."""

from __future__ import annotations

from psycopg2.extras import RealDictCursor

from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import PratikrEventPullRequest
from ..read_cache import cache_key, redis_first_read


_HIDDEN_EVENT_PROPERTIES = {
    "anonymous_visitor_id",
    "analytics_session_id",
    "user_agent",
}


def _public_properties(value: object) -> dict[str, object]:
    """Keep browser/session identifiers out of the normal product response."""
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if key not in _HIDDEN_EVENT_PROPERTIES}


def overview(context: RequestContext) -> dict[str, object]:
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM website_events
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    )
                    SELECT w.website_event_id,w.palimpsest_id,w.source_record_id,w.event_name,
                           w.page_path,w.page_host,w.referrer_host,w.visitor_hash,w.properties,
                           p.event_at,p.captured_at
                    FROM latest w JOIN palimpsest p USING(palimpsest_id)
                    WHERE NOT w.is_tombstone AND p.state='active'
                    ORDER BY p.event_at DESC,p.palimpsest_id DESC
                """)
                rows = [dict(row) for row in cursor.fetchall()]
                cursor.execute("""SELECT completed_at,result FROM suite_jobs
                    WHERE job_type='website_events.pull' AND status='succeeded'
                    ORDER BY completed_at DESC,job_id DESC LIMIT 1""")
                last_job = cursor.fetchone()
            connection.rollback()
        finally:
            connection.close()
        visitors = {str(row.get("visitor_hash") or "") for row in rows if row.get("visitor_hash")}
        sessions = set()
        paths: dict[str, int] = {}
        devices: dict[str, int] = {}
        locations: dict[str, int] = {}
        referrers: dict[str, int] = {}
        event_types: dict[str, int] = {}
        campaigns: dict[str, int] = {}
        visitor_profiles: dict[str, dict[str, object]] = {}
        events: list[dict[str, object]] = []
        whis_opens = 0
        for row in rows:
            internal_props = row.get("properties") if isinstance(row.get("properties"), dict) else {}
            session = str(internal_props.get("analytics_session_id") or "")
            if session:
                sessions.add(session)
            path = str(row.get("page_path") or "/")
            paths[path] = paths.get(path, 0) + 1
            event_name = str(row.get("event_name") or "unknown")
            event_types[event_name] = event_types.get(event_name, 0) + 1
            if event_name == "pratikr.whis_opened":
                whis_opens += 1
            props = _public_properties(internal_props)
            geo = props.get("geo") if isinstance(props.get("geo"), dict) else {}
            device = str(props.get("device_kind") or "unknown")
            devices[device] = devices.get(device, 0) + 1
            city = str(props.get("geo_city") or props.get("city") or geo.get("city") or "")
            region = str(props.get("geo_region") or props.get("region") or geo.get("region") or "")
            country = str(props.get("geo_country") or props.get("country") or geo.get("country") or "")
            location = ", ".join(item for item in (city, region, country) if item) or "Unknown"
            locations[location] = locations.get(location, 0) + 1
            referrer_name = str(row.get("referrer_host") or "Direct")
            referrers[referrer_name] = referrers.get(referrer_name, 0) + 1
            campaign = str(props.get("utm_campaign") or "")
            if campaign:
                campaigns[campaign] = campaigns.get(campaign, 0) + 1
            visitor_key = str(row.get("visitor_hash") or "anonymous")
            profile = visitor_profiles.setdefault(visitor_key, {
                "visitor_id": visitor_key[:14], "ip_address": str(props.get("ip_address") or "Not collected"),
                "location": location, "device_kind": device,
                "browser": str(props.get("browser") or "Unknown"), "operating_system": str(props.get("operating_system") or "Unknown"),
                "owner_or_test": bool(props.get("owner_or_test")), "events": 0, "sessions": set(),
                "first_seen": row["event_at"], "last_seen": row["event_at"],
            })
            profile["events"] = int(profile["events"]) + 1
            if session:
                profile["sessions"].add(session)
            if row["event_at"] < profile["first_seen"]:
                profile["first_seen"] = row["event_at"]
            if row["event_at"] > profile["last_seen"]:
                profile["last_seen"] = row["event_at"]
            events.append({
                "palimpsest_id": str(row["palimpsest_id"]), "source_record_id": row["source_record_id"],
                "event_name": row["event_name"], "path": path, "event_at": row["event_at"],
                "device_kind": props.get("device_kind") or "", "visitor_id": str(row.get("visitor_hash") or "")[:14],
                "geo_city": props.get("geo_city") or geo.get("city") or "",
                "geo_country": props.get("geo_country") or geo.get("country") or "",
                "referrer": row.get("referrer_host") or "", "properties": props,
                "ip_address": str(props.get("ip_address") or "Not collected"),
            })
        def ranked(values: dict[str, int], limit: int = 12) -> list[dict[str, object]]:
            return [{"label": key, "count": count} for key, count in sorted(values.items(), key=lambda item: (-item[1], item[0]))[:limit]]
        visitor_rows = []
        for profile in sorted(visitor_profiles.values(), key=lambda item: item["last_seen"], reverse=True):
            current = dict(profile)
            current["sessions"] = len(profile["sessions"])
            visitor_rows.append(current)
        top_paths = [{"path": path, "count": count} for path, count in sorted(paths.items(), key=lambda item: (-item[1], item[0]))[:20]]
        last_result = dict(last_job.get("result") or {}) if last_job else {}
        return {"schema_version":"suite-website-events-overview-v1","source_label":"source: palimpsest father; detail: child table/internal",
                "breakdown":{"total":len(rows),"visitors":len(visitors),"sessions":len(sessions),
                "whis_opens":whis_opens,"top_paths":top_paths,"latest_events":events[:200],
                "devices":ranked(devices),"locations":ranked(locations),"referrers":ranked(referrers),
                "event_types":ranked(event_types),"campaigns":ranked(campaigns),"visitor_profiles":visitor_rows[:100],
                "owner_visitors":sum(1 for item in visitor_rows if item["owner_or_test"]),
                "outside_visitors":sum(1 for item in visitor_rows if not item["owner_or_test"]),
                "last_pull_new":int(last_result.get("records_inserted") or 0),
                "last_pull_date":last_job.get("completed_at") if last_job else None}}
    return redis_first_read(context.config.extensions.get("redis_client"), key=cache_key("website_events.overview", {}), loader=load)


def pull(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, PratikrEventPullRequest)
    connection = context.connection()
    try:
        job, created = submit_job(connection, {"idempotency_key":context.request.headers.get("idempotency-key", ""),
            "job_type":"website_events.pull","lane":"pratikr_web","lock_scope":"lane:pratikr_web:pull",
            "payload":body.model_dump(),"priority":100,"timeout_seconds":300})
    finally:
        connection.close()
    return HandlerResult({"created":created,"job":job},201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec("website_events.overview","GET","/v2/website-events/overview","website_events",overview,False,("read",),response_schema="suite-website-events-overview-v1"))
    registry.register(RouteSpec("website_events.pull","POST","/v2/website-events/pulls","website_events",pull,True,("admin","jobs.write"),request_model=PratikrEventPullRequest,response_schema="job",idempotency_required=True,confirmation_required=True))
