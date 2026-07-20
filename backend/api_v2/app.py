"""Production ASGI boundary for the isolated, default-deny Suite API v2."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import uuid
from urllib.parse import urlsplit
from collections.abc import Mapping
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHttpException
from starlette.concurrency import run_in_threadpool

from .config import ApiConfig
from .context import HandlerResult, RequestContext
from .errors import ApiError, error_envelope, success_envelope
from .manifest import RouteRegistry, RouteSpec
from .rate_limit import InMemoryRateLimiter
from .redaction import redact, reject_absolute_paths
from .security import (
    PrincipalContext,
    audit_event,
    authenticate_bearer,
    authenticate_session,
    get_idempotent_response,
    store_idempotent_response,
    verify_csrf,
)


class BodyLimitExceeded(Exception):
    pass


class BodyLimitMiddleware:
    """Enforce the limit on declared and streamed bodies before JSON parsing."""

    def __init__(self, app: Any, *, limit: int) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: dict[str, Any], receive: Callable[..., Any], send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        total = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal total
            message = await receive()
            if message.get("type") == "http.request":
                total += len(message.get("body", b""))
                if total > self.limit:
                    raise BodyLimitExceeded
            return message

        await self.app(scope, limited_receive, send)


def _origin_allowed(config: ApiConfig, origin: str, request_host: str) -> bool:
    """Allow configured origins plus the exact host serving this private UI.

    This keeps CORS default-deny while allowing the same Suite page to work
    through localhost, a phone-visible tailnet hostname, or another explicit
    private bind address. It never accepts a wildcard or a different host.
    """

    if not origin:
        return False
    if origin in config.allowed_origins:
        return True
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and not parsed.username
        and not parsed.password
        and not parsed.path.rstrip("/")
        and not parsed.query
        and not parsed.fragment
        and parsed.netloc.lower() == str(request_host or "").strip().lower()
    )


class ExactCorsMiddleware:
    """Exact-origin CORS, including safe JSON denials for browser preflights."""

    _METHODS = ("GET", "POST", "DELETE", "OPTIONS")
    _HEADERS = frozenset(
        {
            "accept",
            "authorization",
            "content-type",
            "idempotency-key",
            "x-csrf-token",
            "x-suite-confirm",
        }
    )

    def __init__(self, app: Any, *, config: ApiConfig) -> None:
        self.app = app
        self.config = config

    async def __call__(self, scope: dict[str, Any], receive: Callable[..., Any], send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", ())
        }
        origin = headers.get("origin", "")
        allowed = _origin_allowed(self.config, origin, headers.get("host", ""))
        if scope.get("method") == "OPTIONS" and "access-control-request-method" in headers:
            requested_method = headers.get("access-control-request-method", "").upper()
            requested_headers = {
                item.strip().lower()
                for item in headers.get("access-control-request-headers", "").split(",")
                if item.strip()
            }
            valid = (
                allowed
                and requested_method in self._METHODS
                and not (requested_headers - self._HEADERS)
            )
            request_id = uuid.uuid4()
            if not valid:
                client = scope.get("client") or ("", 0)
                _boundary_audit(
                    self.config,
                    request_id=request_id,
                    method="OPTIONS",
                    route_id="security.preflight",
                    path_template="/v2/preflight",
                    status=403,
                    client_ip=str(client[0]),
                    user_agent=headers.get("user-agent", ""),
                    origin=origin,
                    code="cors_preflight_denied",
                )
                body = json.dumps(
                    error_envelope(
                        "cors_preflight_denied",
                        "browser preflight is not allowed",
                        str(request_id),
                    ),
                    separators=(",", ":"),
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store"),
                            (b"x-request-id", str(request_id).encode()),
                            (b"vary", b"Origin"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
            response_headers = [
                (b"access-control-allow-origin", origin.encode("latin-1")),
                (b"access-control-allow-credentials", b"true"),
                (b"access-control-allow-methods", b", ".join(x.encode() for x in self._METHODS)),
                (
                    b"access-control-allow-headers",
                    b", ".join(item.encode() for item in sorted(self._HEADERS)),
                ),
                (b"access-control-max-age", b"600"),
                (b"vary", b"Origin"),
                (b"content-length", b"0"),
            ]
            await send({"type": "http.response.start", "status": 204, "headers": response_headers})
            await send({"type": "http.response.body", "body": b""})
            return

        async def cors_send(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start" and allowed:
                response_headers = list(message.get("headers", []))
                response_headers.extend(
                    [
                        (b"access-control-allow-origin", origin.encode("latin-1")),
                        (b"access-control-allow-credentials", b"true"),
                        (b"access-control-expose-headers", b"X-Request-ID"),
                        (b"vary", b"Origin"),
                    ]
                )
                message["headers"] = response_headers
            await send(message)

        await self.app(scope, receive, cors_send)


def _json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _client_ip(request: Request) -> str:
    # Forwarded headers are intentionally ignored until a trusted-proxy list is configured.
    return request.client.host if request.client else ""


def _request_meta(request: Request) -> tuple[str, str, str]:
    return (
        _client_ip(request),
        request.headers.get("user-agent", ""),
        request.headers.get("origin", ""),
    )


def _boundary_audit(
    config: ApiConfig,
    *,
    request_id: uuid.UUID,
    method: str,
    route_id: str,
    path_template: str,
    status: int,
    client_ip: str,
    user_agent: str,
    origin: str,
    code: str,
) -> None:
    connection = None
    try:
        connection = config.connection_factory()
        audit_event(
            connection,
            request_id=request_id,
            event_sequence=1,
            event_type="security.denied",
            outcome="denied",
            method=method,
            route_id=route_id,
            path_template=path_template,
            response_status=status,
            client_ip=client_ip,
            user_agent=user_agent,
            origin=origin,
            principal=None,
            severity="warning",
            detail={"error_code": code},
        )
    except Exception:
        try:
            connection.rollback()
        except Exception:
            pass
    finally:
        if connection is not None:
            connection.close()


def _auth(
    config: ApiConfig,
    request: Request,
    *,
    prefer_bearer: bool = False,
) -> PrincipalContext:
    authorization = request.headers.get("authorization", "")
    session_secret = request.cookies.get(config.cookie_name, "")
    if authorization and session_secret and not prefer_bearer:
        raise ApiError(400, "ambiguous_auth", "use one authentication method", audit=True)
    connection = config.connection_factory()
    try:
        if authorization:
            if not authorization.startswith("Bearer ") or authorization.count(" ") != 1:
                raise ApiError(401, "invalid_credentials", "authentication required", audit=True)
            bearer = authenticate_bearer(connection, authorization[7:])
            if session_secret and prefer_bearer:
                try:
                    authenticate_session(connection, session_secret)
                except ApiError as error:
                    if error.code != "invalid_session":
                        raise
                else:
                    raise ApiError(
                        400,
                        "ambiguous_auth",
                        "use one authentication method",
                        audit=True,
                    )
            return bearer
        if session_secret:
            return authenticate_session(connection, session_secret)
        raise ApiError(401, "authentication_required", "authentication required", audit=True)
    finally:
        connection.close()


def _write_audit(
    config: ApiConfig,
    request: Request,
    request_id: uuid.UUID,
    sequence: int,
    *,
    route: RouteSpec,
    event_type: str,
    outcome: str,
    status: int,
    principal: PrincipalContext | None,
    body_hash: str | None,
    idempotency_key: str | None,
    severity: str = "info",
    detail: Mapping[str, Any] | None = None,
    fail_closed: bool = False,
) -> None:
    connection = None
    try:
        connection = config.connection_factory()
        client_ip, user_agent, origin = _request_meta(request)
        audit_event(
            connection,
            request_id=request_id,
            event_sequence=sequence,
            event_type=event_type,
            outcome=outcome,
            method=request.method,
            route_id=route.route_id,
            path_template=route.path,
            response_status=max(100, min(int(status), 599)),
            client_ip=client_ip,
            user_agent=user_agent,
            origin=origin,
            principal=principal,
            request_body_hash=body_hash,
            idempotency_key=idempotency_key,
            severity=severity,
            detail=detail,
        )
    except Exception:
        try:
            connection.rollback()
        except Exception:
            pass
        if fail_closed:
            raise ApiError(503, "security_audit_unavailable", "security audit unavailable")
    finally:
        if connection is not None:
            connection.close()


async def _body(request: Request, route: RouteSpec) -> tuple[bytes, Mapping[str, Any], Any]:
    raw = await request.body()
    if not raw:
        mapping: Mapping[str, Any] = {}
    else:
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ApiError(415, "json_required", "Content-Type must be application/json", audit=True)
        try:
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_pairs)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise ApiError(400, "invalid_json", "request body must be valid JSON", audit=True)
        if not isinstance(value, dict):
            raise ApiError(400, "object_required", "request body must be a JSON object", audit=True)
        mapping = value
    if not route.allow_absolute_paths:
        try:
            reject_absolute_paths(mapping)
        except ValueError:
            raise ApiError(400, "unsafe_path", "absolute filesystem paths are not accepted", audit=True)
    model = None
    if route.request_model is not None:
        try:
            model = route.request_model.model_validate(mapping, strict=True)
        except ValidationError:
            raise ApiError(422, "invalid_request", "request did not match the route schema", audit=True)
    elif mapping:
        raise ApiError(400, "body_not_allowed", "this route does not accept a request body", audit=True)
    return raw, mapping, model


def _response(payload: Any, request_id: uuid.UUID, status: int, headers: tuple[tuple[str, str], ...] = ()) -> JSONResponse:
    response = JSONResponse(
        status_code=status,
        content=redact(success_envelope(payload, str(request_id))),
    )
    for key, value in headers:
        response.headers.append(key, value)
    response.headers["X-Request-ID"] = str(request_id)
    response.headers["Cache-Control"] = response.headers.get("Cache-Control", "no-store")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _error_response(error: ApiError, request_id: uuid.UUID) -> JSONResponse:
    response = JSONResponse(
        status_code=error.status_code,
        content=error_envelope(error.code, error.message, str(request_id)),
    )
    response.headers["X-Request-ID"] = str(request_id)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def build_canonical_route_registry() -> RouteRegistry:
    """Build the one production route registry used by runtime and contract tests."""

    from .routes import (
        aichats,
        agentops,
        annotations,
        auth,
        collectors,
        father,
        health,
        integrations,
        jobs,
        meetings,
        media,
        model_gate,
        models_catalogue,
        repos,
        rag,
        signals,
        finances,
        gmail,
        switchboard,
        system,
        suite,
        tools,
        tool_pages,
        ui_registry,
        x,
        website_events,
        communications,
        wallet,
    )

    routes = RouteRegistry()
    health.register(routes)
    aichats.register(routes)
    meetings.register(routes)
    media.register(routes)
    x.register(routes)
    website_events.register(routes)
    communications.register(routes)
    wallet.register(routes)
    finances.register(routes)
    gmail.register(routes)
    switchboard.register(routes)
    auth.register(routes)
    system.register(routes)
    suite.register(routes)
    father.register(routes)
    integrations.register(routes)
    agentops.register(routes)
    annotations.register(routes)
    collectors.register(routes)
    repos.register(routes)
    rag.register(routes)
    model_gate.register_status(routes)
    models_catalogue.register(routes)
    jobs.register(routes)
    signals.register(routes)
    tools.register(routes)
    tool_pages.register(routes)
    ui_registry.register(routes)
    return routes


def create_app(
    config: ApiConfig,
    *,
    registry: RouteRegistry | None = None,
    extra_routes: tuple[RouteSpec, ...] = (),
) -> FastAPI:
    """Build a closed route set. Unregistered endpoints return a safe 404."""

    routes = registry or build_canonical_route_registry()
    if extra_routes:
        for extra_spec in extra_routes:
            routes.register(extra_spec)

    extensions = dict(config.extensions)
    extensions["route_manifest"] = lambda: routes.document(config.server_version)
    effective_config = ApiConfig(
        connection_factory=config.connection_factory,
        allowed_origins=config.allowed_origins,
        request_body_limit=config.request_body_limit,
        request_timeout_seconds=config.request_timeout_seconds,
        read_rate_limit=config.read_rate_limit,
        write_rate_limit=config.write_rate_limit,
        rate_window_seconds=config.rate_window_seconds,
        session_ttl_seconds=config.session_ttl_seconds,
        idempotency_ttl_seconds=config.idempotency_ttl_seconds,
        cookie_name=config.cookie_name,
        server_version=config.server_version,
        extensions=extensions,
    )
    limiter = InMemoryRateLimiter()
    app = FastAPI(
        title="Suite API v2",
        version=effective_config.server_version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(BodyLimitMiddleware, limit=effective_config.request_body_limit)
    app.add_middleware(ExactCorsMiddleware, config=effective_config)

    def endpoint(spec: RouteSpec) -> Callable[[Request], Any]:
        async def dispatch(request: Request, request_id: uuid.UUID) -> JSONResponse:
            principal: PrincipalContext | None = None
            body_hash: str | None = None
            idem_key: str | None = None
            audit_sequence = 0
            try:
                origin = request.headers.get("origin", "")
                if origin and not _origin_allowed(effective_config, origin, request.headers.get("host", "")):
                    raise ApiError(403, "origin_denied", "request origin is not allowed", audit=True)
                if spec.auth_required:
                    principal = _auth(
                        effective_config,
                        request,
                        prefer_bearer=spec.route_id == "auth.session.create",
                    )
                    principal.require(spec.scopes)
                identity = str(principal.principal_id) if principal else _client_ip(request)
                rate_limit = (
                    effective_config.write_rate_limit if spec.mutation else effective_config.read_rate_limit
                )
                rate_key = f"{'write' if spec.mutation else 'read'}:{identity}"
                if not limiter.consume(
                    rate_key,
                    limit=rate_limit,
                    window_seconds=effective_config.rate_window_seconds,
                    cost=spec.rate_cost,
                ):
                    raise ApiError(429, "rate_limited", "request rate limit exceeded", audit=True)
                if principal and principal.auth_kind == "session" and spec.mutation:
                    if not origin:
                        raise ApiError(403, "origin_required", "browser writes require Origin", audit=True)
                    if spec.csrf_for_session:
                        verify_csrf(principal, request.headers.get("x-csrf-token", ""))
                raw, body_mapping, model = await _body(request, spec)
                body_hash = hashlib.sha256(raw).hexdigest() if raw else None
                if spec.confirmation_required:
                    if request.headers.get("x-suite-confirm", "") != spec.route_id:
                        raise ApiError(
                            409,
                            "confirmation_required",
                            f"set X-Suite-Confirm to {spec.route_id}",
                            audit=True,
                        )
                if spec.idempotency_required:
                    idem_key = request.headers.get("idempotency-key", "")
                    if not idem_key:
                        raise ApiError(
                            400,
                            "idempotency_required",
                            "Idempotency-Key is required",
                            audit=True,
                        )
                if spec.mutation:
                    audit_sequence += 1
                    _write_audit(
                        effective_config,
                        request,
                        request_id,
                        audit_sequence,
                        route=spec,
                        event_type="mutation.attempt",
                        outcome="attempt",
                        status=100,
                        principal=principal,
                        body_hash=body_hash,
                        idempotency_key=idem_key,
                        fail_closed=True,
                    )
                request_hash = body_hash or hashlib.sha256(b"").hexdigest()
                if idem_key and principal:
                    connection = effective_config.connection_factory()
                    try:
                        prior = get_idempotent_response(
                            connection,
                            principal_id=principal.principal_id,
                            route_id=spec.route_id,
                            idempotency_key=idem_key,
                            request_hash=request_hash,
                        )
                    finally:
                        connection.close()
                    if prior is not None:
                        status, prior_body = prior
                        audit_sequence += 1
                        _write_audit(
                            effective_config,
                            request,
                            request_id,
                            audit_sequence,
                            route=spec,
                            event_type="mutation.replay",
                            outcome="success",
                            status=status,
                            principal=principal,
                            body_hash=body_hash,
                            idempotency_key=idem_key,
                        )
                        return _response(prior_body, request_id, status)
                context = RequestContext(
                    request=request,
                    request_id=str(request_id),
                    route=spec,
                    config=effective_config,
                    principal=principal,
                    body=model,
                    body_mapping=body_mapping,
                )
                if inspect.iscoroutinefunction(spec.handler):
                    result = await spec.handler(context)
                else:
                    result = await run_in_threadpool(spec.handler, context)
                    if inspect.isawaitable(result):
                        result = await result
                if isinstance(result, Response):
                    result.headers["X-Request-ID"] = str(request_id)
                    result.headers["X-Content-Type-Options"] = "nosniff"
                    result.headers["Cache-Control"] = result.headers.get("Cache-Control", "private, max-age=300")
                    return result
                if isinstance(result, HandlerResult):
                    data, status, headers = result.data, result.status_code, result.headers
                else:
                    data, status, headers = result, 200, ()
                safe_data = redact(data)
                if idem_key and principal:
                    connection = effective_config.connection_factory()
                    try:
                        store_idempotent_response(
                            connection,
                            principal_id=principal.principal_id,
                            route_id=spec.route_id,
                            idempotency_key=idem_key,
                            request_hash=request_hash,
                            response_status=status,
                            response_body=safe_data if isinstance(safe_data, Mapping) else {"value": safe_data},
                            ttl_seconds=effective_config.idempotency_ttl_seconds,
                        )
                    finally:
                        connection.close()
                if spec.mutation:
                    audit_sequence += 1
                    _write_audit(
                        effective_config,
                        request,
                        request_id,
                        audit_sequence,
                        route=spec,
                        event_type="mutation.success",
                        outcome="success",
                        status=status,
                        principal=principal,
                        body_hash=body_hash,
                        idempotency_key=idem_key,
                    )
                return _response(safe_data, request_id, status, headers)
            except BodyLimitExceeded:
                error = ApiError(413, "body_too_large", "request body exceeds the configured limit", audit=True)
            except asyncio.TimeoutError:
                error = ApiError(504, "request_timeout", "request exceeded the time limit", audit=True)
            except ApiError as caught:
                error = caught
            except Exception:
                error = ApiError(500, "internal_error", "request could not be completed", audit=True)
            if error.audit:
                audit_sequence += 1
                _write_audit(
                    effective_config,
                    request,
                    request_id,
                    audit_sequence,
                    route=spec,
                    event_type="security.denied" if error.status_code < 500 else "request.failed",
                    outcome="denied" if error.status_code < 500 else "failed",
                    status=error.status_code,
                    principal=principal,
                    body_hash=body_hash,
                    idempotency_key=idem_key,
                    severity=error.severity,
                    detail={"error_code": error.code},
                )
            return _error_response(error, request_id)

        dispatch.__name__ = f"route_{spec.route_id.replace('.', '_').replace('-', '_')}"

        async def timed(request: Request) -> JSONResponse:
            request_id = uuid.uuid4()
            try:
                return await asyncio.wait_for(
                    dispatch(request, request_id), timeout=effective_config.request_timeout_seconds
                )
            except asyncio.TimeoutError:
                _write_audit(
                    effective_config,
                    request,
                    request_id,
                    2 if spec.mutation else 1,
                    route=spec,
                    event_type="request.timeout",
                    outcome="failed",
                    status=504,
                    principal=None,
                    body_hash=None,
                    idempotency_key=request.headers.get("idempotency-key") or None,
                    severity="warning",
                    detail={"error_code": "request_timeout"},
                )
                return _error_response(
                    ApiError(504, "request_timeout", "request exceeded the time limit", audit=True),
                    request_id,
                )

        timed.__name__ = dispatch.__name__
        return timed

    for spec in routes.routes:
        app.add_api_route(
            spec.path,
            endpoint(spec),
            methods=[spec.method],
            include_in_schema=False,
        )

    @app.exception_handler(BodyLimitExceeded)
    async def body_limit_handler(_request: Request, _exc: BodyLimitExceeded) -> JSONResponse:
        request_id = uuid.uuid4()
        return _error_response(
            ApiError(413, "body_too_large", "request body exceeds the configured limit", audit=True),
            request_id,
        )

    @app.exception_handler(StarletteHttpException)
    async def http_exception_handler(request: Request, exc: StarletteHttpException) -> JSONResponse:
        request_id = uuid.uuid4()
        if exc.status_code == 404:
            error = ApiError(404, "route_not_found", "route was not found")
        elif exc.status_code == 405:
            error = ApiError(405, "method_not_allowed", "method is not allowed")
        else:
            error = ApiError(exc.status_code, "http_error", "request could not be completed")
        client_ip, user_agent, origin = _request_meta(request)
        _boundary_audit(
            effective_config,
            request_id=request_id,
            method=request.method,
            route_id="security.unregistered",
            path_template="/v2/unregistered",
            status=error.status_code,
            client_ip=client_ip,
            user_agent=user_agent,
            origin=origin,
            code=error.code,
        )
        return _error_response(error, request_id)

    @app.exception_handler(Exception)
    async def safe_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        return _error_response(
            ApiError(500, "internal_error", "request could not be completed"), uuid.uuid4()
        )

    return app
