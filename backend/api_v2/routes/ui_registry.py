"""Public local read of the active fail-closed UI servant contract."""

from __future__ import annotations

from backend.ui_registry.service import active_ui_registry

from ..context import RequestContext
from ..manifest import RouteRegistry, RouteSpec


def active(context: RequestContext):
    connection = context.connection()
    try:
        return active_ui_registry(connection)
    finally:
        connection.close()


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="ui.registry.active", method="GET", path="/v2/ui/registry",
        module="ui_registry", handler=active, mutation=False, scopes=(),
        response_schema="suite-ui-registry-v1", auth_required=False,
        description="Active append-only UI contract used to build visible navigation and controls.",
    ))
