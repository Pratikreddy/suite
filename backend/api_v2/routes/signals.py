"""Signals are explicit evidence-bearing Father rows, never raw guessed activity."""

from __future__ import annotations

from ..browse import FatherBrowseError, browse_father
from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec


def list_signals(context: RequestContext) -> dict[str, object]:
    connection = context.connection()
    try:
        return browse_father(connection, context.request.query_params, signal_only=True)
    except FatherBrowseError:
        raise ApiError(400, "invalid_signals_request", "Signals filters are invalid", audit=True)
    finally:
        connection.close()


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="signals.list", method="GET", path="/v2/signals",
        module="signals", handler=list_signals, mutation=False, scopes=("read",),
        response_schema="suite-father-browse-v1",
        description="Father browse restricted to rows with explicit signal evidence.",
    ))
