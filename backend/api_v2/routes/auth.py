"""Bearer-to-browser session exchange and explicit session revocation."""

from __future__ import annotations

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import LogoutRequest
from ..security import create_session, revoke_session


def session_create(context: RequestContext) -> HandlerResult:
    principal = context.principal
    if principal is None or principal.auth_kind != "bearer":
        raise ApiError(
            400,
            "bearer_required",
            "browser sessions must be created with bearer authentication",
            audit=True,
        )
    connection = context.connection()
    try:
        session = create_session(
            connection,
            principal,
            user_agent=context.request.headers.get("user-agent", ""),
            client_ip=context.request.client.host if context.request.client else "",
            ttl_seconds=context.config.session_ttl_seconds,
        )
    finally:
        connection.close()
    cookie = (
        f"{context.config.cookie_name}={session['session_secret']}; Path=/v2; "
        f"Max-Age={context.config.session_ttl_seconds}; Secure; HttpOnly; SameSite=Strict"
    )
    csrf_cookie = (
        f"suite_csrf={session['csrf_token']}; Path=/; "
        f"Max-Age={context.config.session_ttl_seconds}; Secure; SameSite=Strict"
    )
    return HandlerResult(
        data={
            "session_id": session["session_id"],
            "csrf_token": session["csrf_token"],
            "expires_at": session["expires_at"],
            "note": "The CSRF token is returned once and is not stored in plaintext.",
        },
        status_code=201,
        headers=(
            ("set-cookie", cookie),
            ("set-cookie", csrf_cookie),
            ("cache-control", "no-store"),
        ),
    )


def session_current(context: RequestContext) -> dict[str, object]:
    principal = context.principal
    if principal is None:
        raise ApiError(401, "authentication_required", "authentication required", audit=True)
    return {
        "principal_id": str(principal.principal_id),
        "principal_name": principal.principal_name,
        "role": principal.role,
        "scopes": sorted(principal.scopes),
        "auth_kind": principal.auth_kind,
        "session_id": str(principal.session_id) if principal.session_id else None,
    }


def logout(context: RequestContext) -> HandlerResult:
    principal = context.principal
    if principal is None or principal.auth_kind != "session":
        raise ApiError(400, "session_required", "logout requires a browser session", audit=True)
    body = context.body
    assert isinstance(body, LogoutRequest)
    connection = context.connection()
    try:
        revocation_id = revoke_session(connection, principal, reason=body.reason)
    finally:
        connection.close()
    expired = (
        f"{context.config.cookie_name}=; Path=/v2; Max-Age=0; "
        "Secure; HttpOnly; SameSite=Strict"
    )
    expired_csrf = "suite_csrf=; Path=/; Max-Age=0; Secure; SameSite=Strict"
    return HandlerResult(
        data={"revocation_id": revocation_id, "status": "revoked"},
        headers=(
            ("set-cookie", expired),
            ("set-cookie", expired_csrf),
            ("cache-control", "no-store"),
        ),
    )


def register(registry: RouteRegistry) -> None:
    registry.register(
        RouteSpec(
            route_id="auth.session.current",
            method="GET",
            path="/v2/auth/session",
            module="auth",
            handler=session_current,
            mutation=False,
            scopes=("read",),
            response_schema="authenticated-principal",
            description="Validate current bearer/session authentication without writing last-seen state.",
        )
    )
    registry.register(
        RouteSpec(
            route_id="auth.session.create",
            method="POST",
            path="/v2/auth/session",
            module="auth",
            handler=session_create,
            mutation=True,
            scopes=("read",),
            csrf_for_session=False,
            response_schema="session-created",
            description="Exchange a bearer token for a short-lived secure browser session.",
        )
    )
    registry.register(
        RouteSpec(
            route_id="auth.session.logout",
            method="POST",
            path="/v2/auth/logout",
            module="auth",
            handler=logout,
            mutation=True,
            scopes=("read",),
            request_model=LogoutRequest,
            response_schema="session-revoked",
            description="Append a session revocation and expire the browser cookie.",
        )
    )
