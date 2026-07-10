-- Servant tables and corrected source contracts.
-- Models, calls, UI contracts, and import evidence deliberately have no
-- Mother/Father/Child identity. They support the pipeline; they are not content.

CREATE TYPE suite_model_availability AS ENUM (
    'available', 'unavailable', 'delisted', 'disabled'
);

CREATE TYPE suite_model_assignment_role AS ENUM (
    'allowed', 'primary', 'backup'
);

CREATE TYPE suite_model_call_status AS ENUM (
    'succeeded', 'failed', 'cancelled'
);

CREATE TABLE suite_models (
    suite_model_id UUID PRIMARY KEY,
    api_provider TEXT NOT NULL CHECK (
        api_provider ~ '^[a-z][a-z0-9_.-]{1,79}$'
    ),
    provider_model_id TEXT NOT NULL CHECK (btrim(provider_model_id) <> ''),
    model_maker TEXT NOT NULL CHECK (
        model_maker ~ '^~?[a-z0-9][a-z0-9_.-]{0,79}$'
    ),
    display_name TEXT NOT NULL CHECK (btrim(display_name) <> ''),
    model_type TEXT NOT NULL DEFAULT '',
    input_modalities TEXT[] NOT NULL DEFAULT '{}'::text[],
    output_modalities TEXT[] NOT NULL DEFAULT '{}'::text[],
    capabilities suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    context_size BIGINT NOT NULL DEFAULT 0 CHECK (context_size >= 0),
    input_price_per_million NUMERIC(20, 8) NOT NULL DEFAULT 0
        CHECK (input_price_per_million >= 0),
    output_price_per_million NUMERIC(20, 8) NOT NULL DEFAULT 0
        CHECK (output_price_per_million >= 0),
    currency TEXT NOT NULL DEFAULT 'USD' CHECK (currency ~ '^[A-Z]{3}$'),
    availability suite_model_availability NOT NULL,
    catalogue_checked_at TIMESTAMPTZ NOT NULL,
    catalogue_source TEXT NOT NULL CHECK (btrim(catalogue_source) <> ''),
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_models_provider_identity
        UNIQUE (api_provider, provider_model_id),
    CONSTRAINT suite_models_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
    )
);

CREATE TRIGGER trg_suite_models_updated_at
BEFORE UPDATE ON suite_models
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE INDEX ix_suite_models_provider_availability
    ON suite_models(api_provider, availability, provider_model_id);
CREATE INDEX ix_suite_models_input_modalities
    ON suite_models USING GIN(input_modalities);
CREATE INDEX ix_suite_models_output_modalities
    ON suite_models USING GIN(output_modalities);
CREATE INDEX ix_suite_models_capabilities
    ON suite_models USING GIN(capabilities);

CREATE TABLE suite_model_assignments (
    assignment_id UUID PRIMARY KEY,
    suite_model_id UUID NOT NULL
        REFERENCES suite_models(suite_model_id) ON DELETE RESTRICT,
    gate_key TEXT NOT NULL CHECK (gate_key ~ '^[a-z][a-z0-9_.-]{1,79}$'),
    assignment_role suite_model_assignment_role NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0 CHECK (priority >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    approval_agentops_id UUID NOT NULL
        REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_model_assignment
        UNIQUE (suite_model_id, gate_key, assignment_role),
    CONSTRAINT suite_model_assignments_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
    )
);

CREATE UNIQUE INDEX ux_suite_model_gate_primary
    ON suite_model_assignments(gate_key)
    WHERE assignment_role = 'primary' AND is_active;
CREATE UNIQUE INDEX ux_suite_model_gate_backup_priority
    ON suite_model_assignments(gate_key, priority)
    WHERE assignment_role = 'backup' AND is_active;

CREATE TRIGGER trg_suite_model_assignments_updated_at
BEFORE UPDATE ON suite_model_assignments
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE TABLE model_call_receipts (
    model_call_receipt_id UUID PRIMARY KEY,
    suite_model_id UUID NOT NULL
        REFERENCES suite_models(suite_model_id) ON DELETE RESTRICT,
    api_provider TEXT NOT NULL CHECK (
        api_provider ~ '^[a-z][a-z0-9_.-]{1,79}$'
    ),
    provider_model_id TEXT NOT NULL CHECK (btrim(provider_model_id) <> ''),
    provider_request_id TEXT NOT NULL DEFAULT '',
    gate_key TEXT NOT NULL CHECK (gate_key ~ '^[a-z][a-z0-9_.-]{1,79}$'),
    request_hash suite_sha256 NOT NULL,
    input_tokens BIGINT NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens BIGINT NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    total_tokens BIGINT NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    cost_amount NUMERIC(20, 8) NOT NULL DEFAULT 0 CHECK (cost_amount >= 0),
    currency TEXT NOT NULL DEFAULT 'USD' CHECK (currency ~ '^[A-Z]{3}$'),
    latency_ms INTEGER NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    status suite_model_call_status NOT NULL,
    failure_code TEXT NOT NULL DEFAULT '',
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT model_call_receipt_identity_matches_catalogue
        FOREIGN KEY (api_provider, provider_model_id)
        REFERENCES suite_models(api_provider, provider_model_id)
        ON DELETE RESTRICT,
    CONSTRAINT model_call_receipt_time CHECK (completed_at >= started_at),
    CONSTRAINT model_call_receipt_token_total CHECK (
        total_tokens >= input_tokens + output_tokens
    ),
    CONSTRAINT model_call_receipt_result CHECK (
        (status = 'failed' AND btrim(failure_code) <> '')
        OR (status <> 'failed' AND failure_code = '')
    ),
    CONSTRAINT model_call_receipts_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
    )
);

CREATE INDEX ix_model_call_receipts_model_time
    ON model_call_receipts(suite_model_id, completed_at DESC);
CREATE INDEX ix_model_call_receipts_gate_time
    ON model_call_receipts(gate_key, completed_at DESC);

CREATE TYPE suite_ui_item_kind AS ENUM (
    'navigation', 'page', 'panel', 'card', 'control', 'external_link'
);

CREATE TABLE suite_ui_registry_versions (
    ui_registry_version_id UUID PRIMARY KEY,
    logical_key TEXT NOT NULL CHECK (
        logical_key ~ '^[a-z][a-z0-9._-]{2,159}$'
    ),
    version INTEGER NOT NULL CHECK (version > 0),
    item_kind suite_ui_item_kind NOT NULL,
    surface_key TEXT NOT NULL CHECK (
        surface_key ~ '^[a-z][a-z0-9._-]{1,119}$'
    ),
    parent_logical_key TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL CHECK (btrim(label) <> ''),
    route_id TEXT NOT NULL DEFAULT '',
    route_method TEXT NOT NULL DEFAULT '' CHECK (
        route_method IN ('', 'GET', 'POST', 'DELETE')
    ),
    ui_path TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL,
    approval_agentops_id UUID NOT NULL
        REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    supersedes_ui_registry_version_id UUID
        REFERENCES suite_ui_registry_versions(ui_registry_version_id)
        ON DELETE RESTRICT,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_ui_registry_logical_version UNIQUE (logical_key, version),
    CONSTRAINT suite_ui_registry_version_shape CHECK (
        (version = 1 AND supersedes_ui_registry_version_id IS NULL)
        OR (version > 1 AND supersedes_ui_registry_version_id IS NOT NULL)
    ),
    CONSTRAINT suite_ui_registry_route_shape CHECK (
        (route_id = '' AND route_method = '')
        OR (route_id ~ '^[a-z][a-z0-9_.-]{2,159}$' AND route_method <> '')
    ),
    CONSTRAINT suite_ui_registry_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
    )
);

CREATE UNIQUE INDEX ux_suite_ui_registry_current_version
    ON suite_ui_registry_versions(logical_key, version DESC);
CREATE INDEX ix_suite_ui_registry_surface
    ON suite_ui_registry_versions(surface_key, sort_order, logical_key);

CREATE VIEW suite_ui_registry_current AS
SELECT DISTINCT ON (logical_key)
    ui_registry_version_id,
    logical_key,
    version,
    item_kind,
    surface_key,
    parent_logical_key,
    label,
    route_id,
    route_method,
    ui_path,
    sort_order,
    is_active,
    approval_agentops_id,
    supersedes_ui_registry_version_id,
    metadata,
    created_at
FROM suite_ui_registry_versions
ORDER BY logical_key, version DESC, created_at DESC;

CREATE FUNCTION suite_servant_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is append-only; % is forbidden', TG_TABLE_NAME, TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_model_call_receipts_append_only
BEFORE UPDATE OR DELETE ON model_call_receipts
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

CREATE TRIGGER trg_suite_ui_registry_versions_append_only
BEFORE UPDATE OR DELETE ON suite_ui_registry_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

-- The four chat lanes are source provenance, not model-catalogue providers.
UPDATE suite_data_registry
SET is_active = FALSE,
    rules = rules || '{"replaced_by_explicit_source_lanes":true}'::jsonb
WHERE registry_level = 'source_lane'
  AND child_table = 'aichats'
  AND source_lane_id = 'new_sessions';

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, source_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES
(
    '47a3e278-0224-5381-87db-8bdfc3378f22', 'source_lane', 'aichats',
    'chatgpt_web', 'aichat_id', '06419abb-12d1-5d30-aaa3-b7e4d83a502e',
    'many', 'private', 'ChatGPT web export messages.',
    '{"append_upsert_only":true,"implicit_deletion_forbidden":true,"raw_export_fallback_forbidden":true}'::jsonb
),
(
    '88af28e0-40fb-5d81-b6de-d0b0c0b2aa4a', 'source_lane', 'aichats',
    'claude_web', 'aichat_id', 'bf3e9045-c9e3-5332-914a-cade56dabcea',
    'many', 'private', 'Claude web export messages.',
    '{"append_upsert_only":true,"implicit_deletion_forbidden":true,"raw_export_fallback_forbidden":true}'::jsonb
),
(
    '8305cda5-8bc4-5dcf-bdd8-1ed85fb65463', 'source_lane', 'aichats',
    'claude_local', 'aichat_id', '86d50731-e501-5b15-bbe5-de6c2415c56c',
    'many', 'private', 'Claude local session messages.',
    '{"append_upsert_only":true,"implicit_deletion_forbidden":true,"raw_export_fallback_forbidden":true}'::jsonb
),
(
    '59395a36-447c-5258-bf4f-46d9ec92f55c', 'source_lane', 'aichats',
    'codex_local', 'aichat_id', 'f1a891ca-2783-5458-a076-5f5818a0e6cb',
    'many', 'private', 'Codex local session messages.',
    '{"append_upsert_only":true,"implicit_deletion_forbidden":true,"raw_export_fallback_forbidden":true}'::jsonb
);

ALTER TABLE aichats
    ADD COLUMN parent_message_id TEXT NOT NULL DEFAULT '',
    ADD COLUMN input_tokens BIGINT NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    ADD COLUMN output_tokens BIGINT NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    ADD COLUMN total_tokens BIGINT NOT NULL DEFAULT 0 CHECK (total_tokens >= 0);

ALTER TABLE aichats DROP COLUMN is_new_session;

ALTER TABLE aichats ADD CONSTRAINT aichats_token_total CHECK (
    total_tokens >= input_tokens + output_tokens
);

CREATE INDEX ix_aichats_session_event
    ON aichats(source_lane_id, session_id, event_at, message_id);
CREATE INDEX ix_aichats_model_event
    ON aichats(model, event_at DESC) WHERE model <> '';

CREATE TYPE suite_aichat_evidence_kind AS ENUM (
    'tool_call', 'token_receipt', 'summary', 'import_warning'
);

CREATE TABLE aichat_import_evidence (
    evidence_id UUID PRIMARY KEY,
    source_lane_id TEXT NOT NULL CHECK (
        source_lane_id IN ('chatgpt_web', 'claude_web', 'claude_local', 'codex_local')
    ),
    session_id TEXT NOT NULL CHECK (btrim(session_id) <> ''),
    source_record_id TEXT NOT NULL CHECK (btrim(source_record_id) <> ''),
    evidence_kind suite_aichat_evidence_kind NOT NULL,
    model_label TEXT NOT NULL DEFAULT '',
    input_tokens BIGINT NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens BIGINT NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    total_tokens BIGINT NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    event_at TIMESTAMPTZ NOT NULL,
    content_hash suite_sha256 NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_aichat_import_evidence
        UNIQUE (source_lane_id, source_record_id, evidence_kind),
    CONSTRAINT aichat_evidence_token_total CHECK (
        total_tokens >= input_tokens + output_tokens
    ),
    CONSTRAINT aichat_evidence_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
    )
);

CREATE TRIGGER trg_aichat_import_evidence_append_only
BEFORE UPDATE OR DELETE ON aichat_import_evidence
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

-- Replace the vague internal and visible Site/Webs identity.
ALTER TABLE collector_sources DROP CONSTRAINT collector_sources_lane_check;
UPDATE collector_sources SET lane = 'website_events' WHERE lane = 'webs';
ALTER TABLE collector_sources ADD CONSTRAINT collector_sources_lane_check CHECK (
    lane IN (
        'x', 'meetings', 'media', 'finances', 'gmail', 'communications',
        'switchboard', 'notes', 'articles', 'maps', 'charts', 'youtube',
        'website_events', 'aichats'
    )
);

UPDATE suite_data_registry
SET child_table = 'website_events',
    data_id_column = 'website_event_id',
    description = replace(description, 'webs', 'website_events'),
    rules = replace(rules::text, 'postgresql.webs', 'postgresql.website_events')::jsonb
WHERE child_table = 'webs';

ALTER TABLE webs RENAME TO website_events;
ALTER TABLE website_events RENAME COLUMN web_id TO website_event_id;

-- Every Mother row carries an explicit enhancement decision. Missing means no.
UPDATE suite_data_registry
SET rules = rules ||
    '{"enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb;

CREATE FUNCTION suite_enforce_enhancement_policy()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    is_excluded BOOLEAN := NEW.child_table IN (
        'agentops', 'switchboard', 'finances', 'website_events'
    );
BEGIN
    NEW.rules :=
        '{"enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb
        || NEW.rules;

    IF NEW.registry_level <> 'row_type' OR is_excluded THEN
        NEW.rules := NEW.rules ||
            '{"enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb;
    END IF;

    IF jsonb_typeof(NEW.rules -> 'enhancement_allowed') <> 'boolean'
       OR jsonb_typeof(NEW.rules -> 'allowed_consumption_lanes') <> 'array' THEN
        RAISE EXCEPTION 'Mother enhancement policy must be explicit and typed'
            USING ERRCODE = '23514';
    END IF;

    IF (NEW.rules ->> 'enhancement_allowed')::boolean
       <> (jsonb_array_length(NEW.rules -> 'allowed_consumption_lanes') > 0) THEN
        RAISE EXCEPTION 'enhancement requires a non-empty explicit consumption-lane allowlist'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_suite_registry_enhancement_policy
BEFORE INSERT OR UPDATE OF registry_level, child_table, rules
ON suite_data_registry
FOR EACH ROW EXECUTE FUNCTION suite_enforce_enhancement_policy();
