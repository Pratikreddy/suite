"""Machine-readable route registry; unregistered routes do not exist."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping

from pydantic import BaseModel

from .redaction import redact


Handler = Callable[..., Awaitable[Any] | Any]
_ROUTE_ID = re.compile(r"^[a-z][a-z0-9_.-]{2,159}$")


@dataclass(frozen=True)
class RouteSpec:
    route_id: str
    method: str
    path: str
    module: str
    handler: Handler
    mutation: bool
    scopes: tuple[str, ...]
    request_model: type[BaseModel] | None = None
    response_schema: str = "object"
    auth_required: bool = True
    csrf_for_session: bool = True
    idempotency_required: bool = False
    confirmation_required: bool = False
    rate_cost: int = 1
    description: str = ""
    allow_absolute_paths: bool = False

    def __post_init__(self) -> None:
        method = self.method.upper()
        if not _ROUTE_ID.fullmatch(self.route_id):
            raise ValueError(f"invalid route_id: {self.route_id}")
        if method not in {"GET", "POST", "DELETE", "OPTIONS"}:
            raise ValueError(f"unsupported method: {method}")
        if not self.path.startswith("/v2/") or ".." in self.path or "*" in self.path:
            raise ValueError(f"unsafe route path: {self.path}")
        if self.mutation and method == "GET":
            raise ValueError("GET routes cannot be mutations")
        if not self.auth_required and self.scopes:
            raise ValueError("public routes cannot require scopes")
        if self.idempotency_required and not self.mutation:
            raise ValueError("only mutations may require idempotency")
        if self.confirmation_required and not self.mutation:
            raise ValueError("only mutations may require confirmation")
        object.__setattr__(self, "method", method)

    def manifest_row(self) -> dict[str, Any]:
        return {
            "route_id": self.route_id,
            "method": self.method,
            "path": self.path,
            "module": self.module,
            "mutation": self.mutation,
            "auth_required": self.auth_required,
            "scopes": list(self.scopes),
            "csrf_for_session": self.csrf_for_session if self.mutation else False,
            "idempotency_required": self.idempotency_required,
            "confirmation_required": self.confirmation_required,
            "request_schema": (
                redact(self.request_model.model_json_schema())
                if self.request_model
                else None
            ),
            "response_schema": self.response_schema,
            "rate_cost": self.rate_cost,
            "description": self.description,
            "allow_absolute_paths": self.allow_absolute_paths,
        }


class RouteRegistry:
    def __init__(self) -> None:
        self._routes: dict[tuple[str, str], RouteSpec] = {}
        self._ids: set[str] = set()

    def register(self, spec: RouteSpec) -> None:
        key = (spec.method, spec.path)
        if key in self._routes or spec.route_id in self._ids:
            raise ValueError(f"duplicate API route: {spec.route_id}")
        self._routes[key] = spec
        self._ids.add(spec.route_id)

    @property
    def routes(self) -> tuple[RouteSpec, ...]:
        return tuple(sorted(self._routes.values(), key=lambda item: (item.path, item.method)))

    def document(self, server_version: str) -> Mapping[str, Any]:
        return {
            "schema_version": "suite-api-route-manifest-v1",
            "server_version": server_version,
            "default_auth": "deny",
            "cors": "exact-origin-allowlist",
            "success_envelope": {"ok": True, "data": "<route response>", "request_id": "uuid"},
            "error_envelope": {
                "ok": False,
                "error": {"code": "string", "message": "safe string", "request_id": "uuid"},
            },
            "routes": [route.manifest_row() for route in self.routes],
        }
