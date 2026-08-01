-- Isolated API v2 security control plane.
-- Secrets are never stored; only SHA-256 hashes of high-entropy credentials.

CREATE TYPE suite_api_role AS ENUM ('reader', 'operator', 'administrator', 'owner');
CREATE TYPE suite_api_audit_outcome AS ENUM ('attempt', 'success', 'denied', 'failed');

CREATE TABLE api_principals (
    principal_id UUID PRIMARY KEY CHECK (
        principal_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(principal_id::text FROM 15 FOR 1) = '5'
    ),
    principal_name TEXT NOT NULL UNIQUE CHECK (
        principal_name ~ '^[A-Za-z0-9][A-Za-z0-9._:@/-]{1,159}$'
    ),
    role suite_api_role NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE api_principal_revocations (
    revocation_id UUID PRIMARY KEY CHECK (
        revocation_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(revocation_id::text FROM 15 FOR 1) = '5'
    ),
    principal_id UUID NOT NULL UNIQUE
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    revoked_by_principal_id UUID
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE api_credentials (
    credential_id UUID PRIMARY KEY CHECK (
        credential_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(credential_id::text FROM 15 FOR 1) = '5'
    ),
    principal_id UUID NOT NULL
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    token_prefix TEXT NOT NULL CHECK (
        token_prefix ~ '^sat_[A-Za-z0-9_-]{8,24}$'
    ),
    token_hash suite_sha256 NOT NULL UNIQUE,
    hash_algorithm TEXT NOT NULL DEFAULT 'sha256-v1'
        CHECK (hash_algorithm = 'sha256-v1'),
    role suite_api_role NOT NULL,
    scopes TEXT[] NOT NULL CHECK (
        cardinality(scopes) BETWEEN 1 AND 64
        AND array_position(scopes, NULL) IS NULL
    ),
    label TEXT NOT NULL CHECK (btrim(label) <> '' AND length(label) <= 200),
    created_by_principal_id UUID
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT api_credential_expiry CHECK (expires_at > created_at)
);
CREATE INDEX ix_api_credentials_principal ON api_credentials(principal_id, expires_at);
CREATE INDEX ix_api_credentials_prefix ON api_credentials(token_prefix);

CREATE TABLE api_credential_revocations (
    revocation_id UUID PRIMARY KEY CHECK (
        revocation_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(revocation_id::text FROM 15 FOR 1) = '5'
    ),
    credential_id UUID NOT NULL UNIQUE
        REFERENCES api_credentials(credential_id) ON DELETE RESTRICT,
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    revoked_by_principal_id UUID
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE api_sessions (
    session_id UUID PRIMARY KEY CHECK (
        session_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(session_id::text FROM 15 FOR 1) = '5'
    ),
    session_hash suite_sha256 NOT NULL UNIQUE,
    csrf_token_hash suite_sha256 NOT NULL,
    principal_id UUID NOT NULL
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    credential_id UUID NOT NULL
        REFERENCES api_credentials(credential_id) ON DELETE RESTRICT,
    role suite_api_role NOT NULL,
    scopes TEXT[] NOT NULL CHECK (
        cardinality(scopes) BETWEEN 1 AND 64
        AND array_position(scopes, NULL) IS NULL
    ),
    user_agent_hash suite_sha256 NOT NULL,
    client_ip_hash suite_sha256 NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT api_session_expiry CHECK (expires_at > created_at)
);
CREATE INDEX ix_api_sessions_principal ON api_sessions(principal_id, expires_at);

CREATE TABLE api_session_revocations (
    revocation_id UUID PRIMARY KEY CHECK (
        revocation_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(revocation_id::text FROM 15 FOR 1) = '5'
    ),
    session_id UUID NOT NULL UNIQUE
        REFERENCES api_sessions(session_id) ON DELETE RESTRICT,
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    revoked_by_principal_id UUID
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE api_idempotency_records (
    idempotency_record_id UUID PRIMARY KEY CHECK (
        idempotency_record_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(idempotency_record_id::text FROM 15 FOR 1) = '5'
    ),
    principal_id UUID NOT NULL
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    route_id TEXT NOT NULL CHECK (route_id ~ '^[a-z][a-z0-9_.-]{2,159}$'),
    idempotency_key TEXT NOT NULL CHECK (
        idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    request_hash suite_sha256 NOT NULL,
    response_status INTEGER NOT NULL CHECK (response_status BETWEEN 100 AND 599),
    response_body suite_json_object NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT ux_api_idempotency UNIQUE(principal_id, route_id, idempotency_key),
    CONSTRAINT api_idempotency_expiry CHECK (expires_at > created_at)
);
CREATE INDEX ix_api_idempotency_expiry ON api_idempotency_records(expires_at);

CREATE TABLE api_security_audit (
    audit_event_id UUID PRIMARY KEY CHECK (
        audit_event_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(audit_event_id::text FROM 15 FOR 1) = '5'
    ),
    request_id UUID NOT NULL,
    event_sequence INTEGER NOT NULL CHECK (event_sequence > 0),
    event_type TEXT NOT NULL CHECK (event_type ~ '^[a-z][a-z0-9_.-]{2,119}$'),
    outcome suite_api_audit_outcome NOT NULL,
    principal_id UUID REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    credential_id UUID REFERENCES api_credentials(credential_id) ON DELETE RESTRICT,
    session_id UUID REFERENCES api_sessions(session_id) ON DELETE RESTRICT,
    method TEXT NOT NULL CHECK (method ~ '^[A-Z]{3,12}$'),
    route_id TEXT NOT NULL CHECK (route_id ~ '^[a-z][a-z0-9_.-]{2,159}$'),
    path_template TEXT NOT NULL CHECK (
        path_template ~ '^/v2/[A-Za-z0-9_{}./-]*$'
        AND path_template !~ '/\.\.?(/|$)'
    ),
    response_status INTEGER NOT NULL CHECK (response_status BETWEEN 100 AND 599),
    client_ip_hash suite_sha256 NOT NULL,
    user_agent_hash suite_sha256 NOT NULL,
    origin_hash suite_sha256 NOT NULL,
    request_body_hash suite_sha256,
    idempotency_key_hash suite_sha256,
    severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    detail suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_api_audit_request_sequence UNIQUE(request_id, event_sequence)
);
CREATE INDEX ix_api_audit_time ON api_security_audit(occurred_at DESC);
CREATE INDEX ix_api_audit_principal ON api_security_audit(principal_id, occurred_at DESC);
CREATE INDEX ix_api_audit_route ON api_security_audit(route_id, outcome, occurred_at DESC);
CREATE INDEX ix_api_audit_detail_gin ON api_security_audit USING GIN(detail);

CREATE TABLE api_public_media_allowlist (
    media_public_id TEXT PRIMARY KEY CHECK (
        media_public_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{1,127}$'
    ),
    palimpsest_id UUID NOT NULL
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    media_kind TEXT NOT NULL CHECK (media_kind IN ('image', 'video', 'audio')),
    content_type TEXT NOT NULL CHECK (content_type IN (
        'image/jpeg', 'image/png', 'image/webp', 'image/gif',
        'video/mp4', 'video/webm', 'audio/mpeg', 'audio/wav'
    )),
    byte_size BIGINT NOT NULL CHECK (byte_size BETWEEN 1 AND 1073741824),
    content_hash suite_sha256 NOT NULL,
    storage_ref TEXT NOT NULL CHECK (
        storage_ref ~ '^[A-Za-z][A-Za-z0-9+.-]*:[^[:space:]]+$'
        AND storage_ref !~ '^file:'
        AND storage_ref !~ '(^|/|\\)\.\.(/|\\|$)'
    ),
    privacy_level suite_privacy_level NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT api_media_expiry CHECK (expires_at IS NULL OR expires_at > created_at)
);

CREATE TABLE api_public_media_revocations (
    revocation_id UUID PRIMARY KEY CHECK (
        revocation_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(revocation_id::text FROM 15 FOR 1) = '5'
    ),
    media_public_id TEXT NOT NULL UNIQUE
        REFERENCES api_public_media_allowlist(media_public_id) ON DELETE RESTRICT,
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    revoked_by_principal_id UUID
        REFERENCES api_principals(principal_id) ON DELETE RESTRICT,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE FUNCTION suite_api_security_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'API security truth is append-only; insert revocation/history instead of %',
        TG_OP USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_api_principals_append_only
BEFORE UPDATE OR DELETE ON api_principals
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_principal_revocations_append_only
BEFORE UPDATE OR DELETE ON api_principal_revocations
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_credentials_append_only
BEFORE UPDATE OR DELETE ON api_credentials
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_credential_revocations_append_only
BEFORE UPDATE OR DELETE ON api_credential_revocations
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_sessions_append_only
BEFORE UPDATE OR DELETE ON api_sessions
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_session_revocations_append_only
BEFORE UPDATE OR DELETE ON api_session_revocations
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_idempotency_append_only
BEFORE UPDATE OR DELETE ON api_idempotency_records
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_security_audit_append_only
BEFORE UPDATE OR DELETE ON api_security_audit
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_media_allowlist_append_only
BEFORE UPDATE OR DELETE ON api_public_media_allowlist
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
CREATE TRIGGER trg_api_media_revocations_append_only
BEFORE UPDATE OR DELETE ON api_public_media_revocations
FOR EACH ROW EXECUTE FUNCTION suite_api_security_append_only();
