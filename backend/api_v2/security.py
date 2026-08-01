"""Hashed credentials, sessions, idempotency, and append-only security audit."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping, Sequence

from backend.db.ids import stable_uuid

from .errors import ApiError
from .redaction import redact


ALLOWED_SCOPES = frozenset(
    {
        "read",
        "admin",
        "spend",
        "destructive",
        "review",
        "export",
        "agentops.write",
        "collectors.write",
        "repos.write",
        "model_gate.run",
        "jobs.write",
    }
)
ROLE_SCOPE_CEILINGS = {
    "reader": frozenset({"read"}),
    "operator": frozenset(
        {"read", "review", "agentops.write", "collectors.write", "repos.write", "jobs.write"}
    ),
    "administrator": frozenset(ALLOWED_SCOPES - {"spend", "destructive"}),
    "owner": ALLOWED_SCOPES,
}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{1,159}$")
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$")


@dataclass(frozen=True)
class PrincipalContext:
    principal_id: uuid.UUID
    principal_name: str
    role: str
    scopes: frozenset[str]
    auth_kind: str
    credential_id: uuid.UUID
    session_id: uuid.UUID | None = None
    csrf_token_hash: str = ""

    def require(self, scopes: Sequence[str]) -> None:
        missing = sorted(set(scopes) - self.scopes)
        if missing:
            raise ApiError(
                403,
                "insufficient_scope",
                f"missing required scope(s): {', '.join(missing)}",
                audit=True,
            )


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _validate_scopes(role: str, scopes: Sequence[str]) -> tuple[str, ...]:
    normalized = tuple(sorted({str(scope).strip() for scope in scopes if str(scope).strip()}))
    if role not in ROLE_SCOPE_CEILINGS:
        raise ValueError(f"unsupported role: {role}")
    if not normalized or set(normalized) - ALLOWED_SCOPES:
        raise ValueError("scopes contain unknown or empty values")
    if set(normalized) - ROLE_SCOPE_CEILINGS[role]:
        raise ValueError(f"scopes exceed the {role} role ceiling")
    return normalized


def create_api_token(
    connection: Any,
    *,
    principal_name: str,
    role: str,
    scopes: Sequence[str],
    label: str,
    expires_at: datetime,
    description: str = "",
) -> dict[str, Any]:
    if not _NAME.fullmatch(principal_name):
        raise ValueError("principal_name is invalid")
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise ValueError("expires_at must include a timezone")
    if expires_at.astimezone(UTC) <= datetime.now(UTC):
        raise ValueError("expires_at must be in the future")
    safe_scopes = _validate_scopes(role, scopes)
    secret = f"sat_{secrets.token_urlsafe(32)}"
    if len(secret) < 45:
        raise RuntimeError("token entropy generation failed")
    token_hash = sha256_text(secret)
    principal_id = stable_uuid("api.principal", principal_name)
    credential_id = stable_uuid("api.credential", token_hash)
    token_prefix = secret[:16]
    try:
        from psycopg2.extras import Json

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT principal_id, role::text FROM api_principals WHERE principal_name = %s",
                (principal_name,),
            )
            prior = cursor.fetchone()
            if prior is None:
                cursor.execute(
                    """
                    INSERT INTO api_principals(
                        principal_id, principal_name, role, description, metadata
                    ) VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        principal_id,
                        principal_name,
                        role,
                        description,
                        Json({"created_by": "api_v2.bootstrap", "secrets_stored": False}),
                    ),
                )
            elif prior[1] != role:
                raise ValueError("existing principal has a different immutable role")
            cursor.execute(
                """
                INSERT INTO api_credentials(
                    credential_id, principal_id, token_prefix, token_hash,
                    role, scopes, label, expires_at, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    credential_id,
                    principal_id,
                    token_prefix,
                    token_hash,
                    role,
                    list(safe_scopes),
                    label,
                    expires_at.astimezone(UTC),
                    Json({"secret_returned_once": True, "secret_stored": False}),
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {
        "credential_id": str(credential_id),
        "principal_id": str(principal_id),
        "principal_name": principal_name,
        "role": role,
        "scopes": list(safe_scopes),
        "expires_at": expires_at.astimezone(UTC).isoformat(),
        "token": secret,
        "warning": "This high-entropy token is shown once and is not stored by Suite.",
    }


def revoke_api_token(
    connection: Any,
    *,
    credential_id: uuid.UUID | str,
    reason: str,
    revoked_by: uuid.UUID | str | None = None,
) -> str:
    credential = uuid.UUID(str(credential_id))
    if not reason.strip():
        raise ValueError("revocation reason is required")
    revocation_id = stable_uuid("api.credential.revocation", credential)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM api_credentials WHERE credential_id = %s", (credential,))
            if cursor.fetchone() is None:
                raise ValueError("credential does not exist")
            cursor.execute(
                """
                INSERT INTO api_credential_revocations(
                    revocation_id, credential_id, reason, revoked_by_principal_id
                ) VALUES (%s, %s, %s, %s)
                ON CONFLICT (credential_id) DO NOTHING
                """,
                (
                    revocation_id,
                    credential,
                    reason.strip(),
                    uuid.UUID(str(revoked_by)) if revoked_by else None,
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return str(revocation_id)


def _principal_from_row(row: Mapping[str, Any], *, auth_kind: str) -> PrincipalContext:
    return PrincipalContext(
        principal_id=row["principal_id"],
        principal_name=str(row["principal_name"]),
        role=str(row["role"]),
        scopes=frozenset(row["scopes"]),
        auth_kind=auth_kind,
        credential_id=row["credential_id"],
        session_id=row.get("session_id"),
        csrf_token_hash=str(row.get("csrf_token_hash") or ""),
    )


def authenticate_bearer(connection: Any, token: str) -> PrincipalContext:
    if not token.startswith("sat_") or len(token) < 45:
        raise ApiError(401, "invalid_credentials", "authentication required", audit=True)
    digest = sha256_text(token)
    from psycopg2.extras import RealDictCursor

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT credential.credential_id, credential.principal_id,
                   principal.principal_name, credential.role::text AS role,
                   credential.scopes
            FROM api_credentials AS credential
            JOIN api_principals AS principal USING(principal_id)
            LEFT JOIN api_credential_revocations AS revoked USING(credential_id)
            LEFT JOIN api_principal_revocations AS principal_revoked USING(principal_id)
            WHERE credential.token_hash = %s
              AND credential.expires_at > clock_timestamp()
              AND revoked.credential_id IS NULL
              AND principal_revoked.principal_id IS NULL
            """,
            (digest,),
        )
        row = cursor.fetchone()
    connection.rollback()
    if row is None:
        raise ApiError(401, "invalid_credentials", "authentication required", audit=True)
    return _principal_from_row(dict(row), auth_kind="bearer")


def authenticate_session(connection: Any, secret: str) -> PrincipalContext:
    if not secret.startswith("sas_") or len(secret) < 45:
        raise ApiError(401, "invalid_session", "authentication required", audit=True)
    digest = sha256_text(secret)
    from psycopg2.extras import RealDictCursor

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT session.session_id, session.credential_id, session.principal_id,
                   principal.principal_name, session.role::text AS role,
                   session.scopes, session.csrf_token_hash::text AS csrf_token_hash
            FROM api_sessions AS session
            JOIN api_principals AS principal USING(principal_id)
            LEFT JOIN api_session_revocations AS revoked USING(session_id)
            LEFT JOIN api_credential_revocations AS credential_revoked
              ON credential_revoked.credential_id = session.credential_id
            LEFT JOIN api_principal_revocations AS principal_revoked
              ON principal_revoked.principal_id = session.principal_id
            WHERE session.session_hash = %s
              AND session.expires_at > clock_timestamp()
              AND revoked.session_id IS NULL
              AND credential_revoked.credential_id IS NULL
              AND principal_revoked.principal_id IS NULL
            """,
            (digest,),
        )
        row = cursor.fetchone()
    connection.rollback()
    if row is None:
        raise ApiError(401, "invalid_session", "authentication required", audit=True)
    return _principal_from_row(dict(row), auth_kind="session")


def create_session(
    connection: Any,
    principal: PrincipalContext,
    *,
    user_agent: str,
    client_ip: str,
    ttl_seconds: int,
) -> dict[str, Any]:
    session_secret = f"sas_{secrets.token_urlsafe(32)}"
    csrf_secret = f"csrf_{secrets.token_urlsafe(32)}"
    session_hash = sha256_text(session_secret)
    session_id = stable_uuid("api.session", session_hash)
    expires_at = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
    try:
        from psycopg2.extras import Json

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO api_sessions(
                    session_id, session_hash, csrf_token_hash, principal_id,
                    credential_id, role, scopes, user_agent_hash, client_ip_hash,
                    expires_at, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    session_id,
                    session_hash,
                    sha256_text(csrf_secret),
                    principal.principal_id,
                    principal.credential_id,
                    principal.role,
                    list(principal.scopes),
                    sha256_text(user_agent or ""),
                    sha256_text(client_ip or ""),
                    expires_at,
                    Json({"secret_stored": False, "last_seen_writes": False}),
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {
        "session_id": str(session_id),
        "session_secret": session_secret,
        "csrf_token": csrf_secret,
        "expires_at": expires_at.isoformat(),
    }


def ensure_local_ui_principal(connection: Any) -> PrincipalContext:
    """Create the non-bearer operator identity used only to issue UI sessions.

    The credential has no retrievable token and therefore cannot authenticate
    as a bearer. It only anchors short-lived, audited browser sessions created
    while serving the private Suite UI.
    """

    # New immutable identity version: the earlier administrator anchor remains
    # untouched as append-only security history.
    principal_id = stable_uuid("api.principal", "suite-local-ui-owner-v5")
    credential_id = stable_uuid("api.credential", "suite-local-ui-session-anchor-v5")
    token_hash = sha256_text("suite-local-ui-session-anchor-no-bearer-secret-v5")
    # This is the private, same-origin Suite owner session. Paid actions still
    # require their route-specific confirmation header and idempotency key; the
    # session merely needs the narrow scopes that make those approved controls
    # usable. Destructive access is deliberately not granted.
    scopes = ("read", "admin", "agentops.write", "collectors.write", "jobs.write", "review", "spend")
    from psycopg2.extras import Json

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO api_principals(principal_id,principal_name,role,description,metadata)
                VALUES(%s,'suite-local-ui-owner-v5','owner','Private Suite browser session',%s)
                ON CONFLICT(principal_id) DO NOTHING
                """,
                (principal_id, Json({"browser_session_only": True})),
            )
            cursor.execute(
                """
                INSERT INTO api_credentials(
                    credential_id,principal_id,token_prefix,token_hash,role,scopes,
                    label,expires_at,metadata
                ) VALUES(%s,%s,'sat_local_ui_v5',%s,'owner',%s,
                         'Suite local UI session anchor','2100-01-01T00:00:00Z',%s)
                ON CONFLICT(credential_id) DO NOTHING
                """,
                (
                    credential_id,
                    principal_id,
                    token_hash,
                    list(scopes),
                    Json({"bearer_secret_exists": False, "browser_session_only": True}),
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return PrincipalContext(
        principal_id=principal_id,
        principal_name="suite-local-ui-owner-v5",
        role="owner",
        scopes=frozenset(scopes),
        auth_kind="local_ui_anchor",
        credential_id=credential_id,
    )


def verify_csrf(principal: PrincipalContext, supplied: str) -> None:
    if principal.auth_kind != "session":
        return
    if not supplied or not hmac.compare_digest(sha256_text(supplied), principal.csrf_token_hash):
        raise ApiError(403, "csrf_failed", "valid CSRF token required", audit=True)


def revoke_session(
    connection: Any,
    principal: PrincipalContext,
    *,
    reason: str,
) -> str:
    if principal.session_id is None:
        raise ApiError(400, "session_required", "logout requires session authentication", audit=True)
    revocation_id = stable_uuid("api.session.revocation", principal.session_id)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO api_session_revocations(
                revocation_id, session_id, reason, revoked_by_principal_id
            ) VALUES (%s, %s, %s, %s)
            ON CONFLICT (session_id) DO NOTHING
            """,
            (revocation_id, principal.session_id, reason, principal.principal_id),
        )
    connection.commit()
    return str(revocation_id)


def audit_event(
    connection: Any,
    *,
    request_id: uuid.UUID,
    event_sequence: int,
    event_type: str,
    outcome: str,
    method: str,
    route_id: str,
    path_template: str,
    response_status: int,
    client_ip: str,
    user_agent: str,
    origin: str,
    principal: PrincipalContext | None,
    request_body_hash: str | None = None,
    idempotency_key: str | None = None,
    severity: str = "info",
    detail: Mapping[str, Any] | None = None,
) -> str:
    event_id = stable_uuid("api.audit", request_id, event_sequence, event_type)
    from psycopg2.extras import Json

    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO api_security_audit(
                audit_event_id, request_id, event_sequence, event_type, outcome,
                principal_id, credential_id, session_id, method, route_id,
                path_template, response_status, client_ip_hash, user_agent_hash,
                origin_hash, request_body_hash, idempotency_key_hash, severity, detail
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                event_id,
                request_id,
                event_sequence,
                event_type,
                outcome,
                principal.principal_id if principal else None,
                principal.credential_id if principal else None,
                principal.session_id if principal else None,
                method,
                route_id,
                path_template,
                response_status,
                sha256_text(client_ip or ""),
                sha256_text(user_agent or ""),
                sha256_text(origin or ""),
                request_body_hash,
                sha256_text(idempotency_key) if idempotency_key else None,
                severity,
                Json(redact(dict(detail or {}))),
            ),
        )
    connection.commit()
    return str(event_id)


def get_idempotent_response(
    connection: Any,
    *,
    principal_id: uuid.UUID,
    route_id: str,
    idempotency_key: str,
    request_hash: str,
) -> tuple[int, dict[str, Any]] | None:
    if not _KEY.fullmatch(idempotency_key):
        raise ApiError(400, "invalid_idempotency_key", "invalid Idempotency-Key", audit=True)
    from psycopg2.extras import RealDictCursor

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT request_hash::text, response_status, response_body
            FROM api_idempotency_records
            WHERE principal_id = %s AND route_id = %s AND idempotency_key = %s
              AND expires_at > clock_timestamp()
            """,
            (principal_id, route_id, idempotency_key),
        )
        row = cursor.fetchone()
    connection.rollback()
    if row is None:
        return None
    if row["request_hash"] != request_hash:
        raise ApiError(
            409,
            "idempotency_conflict",
            "Idempotency-Key was used for a different request",
            audit=True,
        )
    return int(row["response_status"]), dict(row["response_body"])


def store_idempotent_response(
    connection: Any,
    *,
    principal_id: uuid.UUID,
    route_id: str,
    idempotency_key: str,
    request_hash: str,
    response_status: int,
    response_body: Mapping[str, Any],
    ttl_seconds: int,
) -> None:
    record_id = stable_uuid("api.idempotency", principal_id, route_id, idempotency_key)
    from psycopg2.extras import Json

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO api_idempotency_records(
                    idempotency_record_id, principal_id, route_id,
                    idempotency_key, request_hash, response_status,
                    response_body, expires_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (principal_id, route_id, idempotency_key) DO NOTHING
                """,
                (
                    record_id,
                    principal_id,
                    route_id,
                    idempotency_key,
                    request_hash,
                    response_status,
                    Json(redact(dict(response_body))),
                    datetime.now(UTC) + timedelta(seconds=ttl_seconds),
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
