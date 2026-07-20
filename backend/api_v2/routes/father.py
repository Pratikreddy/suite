"""Father-only product reads, search, and offline RAG."""

from __future__ import annotations

from uuid import UUID

from backend.projection.service import read_father
from backend.projection.timeline import TimelineSummaryError, calendar_day, timeline_items, timeline_summary
from backend.search.father import search_father
from backend.search.rag import retrieve_offline

from ..browse import FatherBrowseError, browse_father
from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import RagRequest
from ..read_cache import cache_key, calendar_day_cache_key, redis_first_read


def _redis(context: RequestContext):
    return context.config.extensions.get("redis_client")


def _limit(value: str | None, *, default: int, maximum: int) -> int:
    try:
        parsed = default if value in (None, "") else int(value)
    except ValueError:
        raise ApiError(400, "invalid_limit", "limit must be an integer", audit=True)
    if not 1 <= parsed <= maximum:
        raise ApiError(400, "invalid_limit", f"limit must be between 1 and {maximum}", audit=True)
    return parsed


def get_father(context: RequestContext) -> dict[str, object]:
    try:
        father_id = UUID(str(context.request.path_params.get("palimpsest_id") or ""))
    except ValueError:
        raise ApiError(400, "invalid_palimpsest_id", "palimpsest_id must be a UUID", audit=True)
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            row = read_father(connection, father_id)
            connection.rollback()
        finally:
            connection.close()
        if row is None:
            raise ApiError(404, "father_not_found", "Father row was not found")
        return dict(row)
    return redis_first_read(
        _redis(context), key=cache_key("father.get", {"id": str(father_id)}), loader=load,
    )


def search(context: RequestContext) -> dict[str, object]:
    query = str(context.request.query_params.get("q") or "").strip()
    params = context.request.query_params
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return search_father(
                connection, query,
                limit=_limit(params.get("limit"), default=25, maximum=100),
                privacy_levels=params.getlist("privacy") or None,
                source_systems=params.getlist("source") or None,
                kinds=params.getlist("kind") or None,
                event_from=params.get("event_from"), event_to=params.get("event_to"),
            )
        except ValueError:
            raise ApiError(400, "invalid_search", "search query or filters are invalid", audit=True)
        finally:
            connection.close()
    identity = {"q": query, "query": sorted(params.multi_items())}
    return redis_first_read(_redis(context), key=cache_key("father.search", identity), loader=load)


def rag(context: RequestContext) -> dict[str, object]:
    body = context.body
    assert isinstance(body, RagRequest)
    connection = context.connection()
    try:
        return retrieve_offline(
            connection,
            body.query,
            limit=body.limit,
            privacy_levels=body.privacy_levels,
            source_systems=body.source_systems,
            kinds=body.kinds,
            event_from=body.event_from,
            event_to=body.event_to,
            embedding_adapter=None,
        )
    except ValueError:
        raise ApiError(400, "invalid_rag_request", "RAG request is invalid", audit=True)
    finally:
        connection.close()


def browse(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return browse_father(connection, params)
        except FatherBrowseError:
            raise ApiError(400, "invalid_browse_request", "Father browse filters are invalid", audit=True)
        finally:
            connection.close()
    return redis_first_read(
        _redis(context),
        key=cache_key("father.browse", {"query": sorted(params.multi_items())}),
        loader=load,
    )


def timeline(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    allowed = {"grain", "date_from", "date_to", "timezone", "kind"}
    if set(params.keys()) - allowed:
        raise ApiError(400, "invalid_timeline_request", "timeline filters are invalid", audit=True)
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return timeline_summary(
                connection, grain=str(params.get("grain") or "day"),
                date_from=str(params.get("date_from") or ""),
                date_to=str(params.get("date_to") or ""),
                timezone_name=str(params.get("timezone") or "Asia/Kolkata"),
                kinds=params.getlist("kind"),
            )
        except TimelineSummaryError:
            raise ApiError(400, "invalid_timeline_request", "timeline filters are invalid", audit=True)
        finally:
            connection.close()
    return redis_first_read(
        _redis(context),
        key=cache_key("father.timeline", {"query": sorted(params.multi_items()), "contract": "on-this-day-v2"}),
        loader=load,
    )


def day(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    allowed = {"date", "timezone", "stream"}
    if set(params.keys()) - allowed:
        raise ApiError(400, "invalid_calendar_day_request", "calendar day filters are invalid", audit=True)
    selected = str(params.get("date") or "")
    timezone_name = str(params.get("timezone") or "Asia/Kolkata")
    stream = str(params.get("stream") or "").strip()
    if stream and (len(stream) > 80 or not stream.replace("_", "").isalnum()):
        raise ApiError(400, "invalid_calendar_day_request", "calendar day filters are invalid", audit=True)

    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return calendar_day(
                connection,
                day=selected,
                timezone_name=timezone_name,
                stream=stream,
            )
        except TimelineSummaryError:
            raise ApiError(
                400, "invalid_calendar_day_request", "calendar day filters are invalid", audit=True
            )
        finally:
            connection.close()

    return redis_first_read(
        _redis(context),
        key=calendar_day_cache_key(selected, timezone_name, stream),
        loader=load,
        ttl_seconds=30,
    )


def items(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    allowed = {"timezone", "stream", "date_from", "date_to", "month_day", "month", "limit"}
    if set(params.keys()) - allowed:
        raise ApiError(400, "invalid_timeline_items_request", "timeline item filters are invalid", audit=True)
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            return timeline_items(
                connection,
                timezone_name=str(params.get("timezone") or "Asia/Kolkata"),
                stream=str(params.get("stream") or ""),
                date_from=str(params.get("date_from") or ""),
                date_to=str(params.get("date_to") or ""),
                month_day=str(params.get("month_day") or ""),
                month=str(params.get("month") or ""),
                limit=_limit(params.get("limit"), default=1200, maximum=5000),
            )
        except TimelineSummaryError:
            raise ApiError(400, "invalid_timeline_items_request", "timeline item filters are invalid", audit=True)
        finally:
            connection.close()
    return redis_first_read(
        _redis(context),
        key=cache_key("father.timeline_items", {"query": sorted(params.multi_items()), "contract": "on-this-day-v1"}),
        loader=load,
        ttl_seconds=30,
    )


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="father.timeline.items", method="GET", path="/v2/father/timeline-items",
        module="father", handler=items, mutation=False, scopes=(),
        auth_required=False,
        response_schema="father-timeline-items-v1",
        description="Exact approved Father identities for one Calendar or Wiki drill scope.",
    ))
    registry.register(RouteSpec(
        route_id="father.calendar.day", method="GET", path="/v2/father/calendar-day",
        module="father", handler=day, mutation=False, scopes=(),
        auth_required=False,
        response_schema="father-calendar-day-v1",
        description="One exact Calendar Day read from active PostgreSQL Father rows only.",
    ))
    registry.register(RouteSpec(
        route_id="father.timeline.summary", method="GET", path="/v2/father/timeline-summary",
        module="father", handler=timeline, mutation=False, scopes=(),
        auth_required=False,
        response_schema="father-timeline-summary-v1",
        description="Exact PostgreSQL Father counts grouped by day, month, or year and kind.",
    ))
    registry.register(RouteSpec(
        route_id="father.browse", method="GET", path="/v2/father/browse",
        module="father", handler=browse, mutation=False, scopes=("read",),
        response_schema="suite-father-browse-v1",
        description="Cursor-paged active Father feed with real source, kind, privacy, and tag facets.",
    ))
    registry.register(RouteSpec(
        route_id="father.get", method="GET", path="/v2/father/{palimpsest_id}",
        module="father", handler=get_father, mutation=False, scopes=("read",),
        response_schema="palimpsest-father", description="Normal product read from Father only.",
    ))
    registry.register(RouteSpec(
        route_id="father.search", method="GET", path="/v2/search",
        module="father", handler=search, mutation=False, scopes=("read",),
        response_schema="father-search-v1", description="Search accepted active Father projections.",
    ))
    registry.register(RouteSpec(
        route_id="father.rag.retrieve", method="POST", path="/v2/rag/retrieve",
        module="father", handler=rag, mutation=False, scopes=("read",),
        request_model=RagRequest, response_schema="offline-father-rag-v1",
        csrf_for_session=False, description="Read-only offline lexical RAG over accepted Father rows.",
    ))
