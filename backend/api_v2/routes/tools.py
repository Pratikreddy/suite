"""Runtime allowlisted catalogue of real API actions and their safety contracts."""

from __future__ import annotations

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec


_TOOL_ALLOWLIST = {
    "agentops.entries.create": "Add Agent Ops entry",
    "collectors.execute": "Run source collector",
    "repos.mentions.create": "Record repository mention",
    "model_gate.validate": "Validate model request",
    "model_gate.run": "Run approved model request",
    "model_gate.review": "Review model output",
    "jobs.submit": "Submit background job",
    "jobs.cancel": "Cancel background job",
    "jobs.dead_letter.replay": "Replay dead-letter job",
    "obsidian.export.create": "Generate Obsidian vault",
    "pratikr.bundle.create": "Generate Pratikr public bundle",
    "pratikr.events.pull": "Pull Pratikr website events",
}


def catalogue(context: RequestContext) -> dict[str, object]:
    if context.request.query_params:
        raise ApiError(400, "invalid_tools_request", "Tools catalogue takes no filters", audit=True)
    document = context.config.extensions.get("route_manifest")
    if not callable(document):
        raise ApiError(503, "manifest_unavailable", "route manifest unavailable")
    manifest = document()
    routes = {
        str(row.get("route_id")): row
        for row in manifest.get("routes", [])
        if isinstance(row, dict)
    }
    tools = []
    for route_id, label in _TOOL_ALLOWLIST.items():
        route = routes.get(route_id)
        if route is None:
            continue
        tools.append(
            {
                "tool_id": route_id,
                "label": label,
                "description": route.get("description", ""),
                "status": "ready",
                "method": route.get("method"),
                "path": route.get("path"),
                "scopes": list(route.get("scopes") or []),
                "mutation": bool(route.get("mutation")),
                "csrf_for_session": bool(route.get("csrf_for_session")),
                "idempotency_required": bool(route.get("idempotency_required")),
                "confirmation_required": bool(route.get("confirmation_required")),
                "request_schema": route.get("request_schema"),
                "invocation": "form_required" if route.get("request_schema") else "direct",
            }
        )
    return {
        "schema_version": "suite-tools-catalogue-v1",
        "generated_from": "suite-api-route-manifest-v1",
        "total": len(tools),
        "tools": tools,
    }


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="tools.catalogue", method="GET", path="/v2/tools",
        module="tools", handler=catalogue, mutation=False, scopes=("read",),
        response_schema="suite-tools-catalogue-v1",
        description="Real callable actions intersected with Suite's explicit tool allowlist.",
    ))
