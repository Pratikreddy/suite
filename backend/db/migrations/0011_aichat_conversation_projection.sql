-- AI Chat detail is message Child data; product search is one Father per conversation.

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, row_type, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    'cbfc2d00-b3d0-5aca-9e2a-a2a26d56c95c',
    'row_type', 'aichats', 'conversation', 'aichat_id',
    '40a9ecf0-223b-576b-97f2-fdceafdddc03', 'many', 'private',
    'One current searchable Father projection per AI Chat conversation.',
    '{"father_projection":true,"child_detail_row_type":"message","raw_export_fallback_forbidden":true,"enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb
);

-- Historic exports occasionally contain a source role that cannot be inferred
-- safely. Preserve that truth instead of silently relabelling it as system,
-- assistant, or user.
ALTER TABLE aichats
    DROP CONSTRAINT aichats_role_check,
    ADD CONSTRAINT aichats_role_check
        CHECK (role IN ('user', 'assistant', 'system', 'tool', 'unknown'));

-- AI Chat messages are distinct immutable details that deliberately share one
-- conversation Father. Other Child tables retain the strict one-identity rule.
CREATE OR REPLACE FUNCTION suite_validate_typed_child_identity()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    payload JSONB := to_jsonb(NEW);
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
    conversation_registry suite_data_registry%ROWTYPE;
    father palimpsest%ROWTYPE;
    child_id UUID;
    father_id UUID;
    child_privacy suite_privacy_level;
    child_event_at TIMESTAMPTZ;
    child_captured_at TIMESTAMPTZ;
    required_field TEXT;
BEGIN
    IF TG_TABLE_SCHEMA <> 'public' THEN
        RAISE EXCEPTION 'typed Child contract only supports the public schema'
            USING ERRCODE = '23514';
    END IF;

    FOREACH required_field IN ARRAY ARRAY[
        'row_type_registry_id', 'source_lane_registry_id', 'palimpsest_id',
        'row_type', 'source_lane_id', 'type_stable_id', 'source_system',
        'source_record_id', 'source_version', 'privacy_level', 'event_at',
        'captured_at', 'content_hash', 'lineage'
    ]
    LOOP
        IF NOT payload ? required_field OR payload -> required_field = 'null'::jsonb THEN
            RAISE EXCEPTION 'typed Child %.% is missing required field %',
                TG_TABLE_SCHEMA, TG_TABLE_NAME, required_field
                USING ERRCODE = '23514';
        END IF;
    END LOOP;

    SELECT * INTO row_registry
    FROM suite_data_registry
    WHERE registry_id = (payload ->> 'row_type_registry_id')::uuid;
    IF NOT FOUND
       OR row_registry.registry_level <> 'row_type'
       OR NOT row_registry.is_active
       OR row_registry.child_table <> TG_TABLE_NAME
       OR row_registry.row_type <> payload ->> 'row_type' THEN
        RAISE EXCEPTION 'typed Child row type is not registered to %', TG_TABLE_NAME
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO source_registry
    FROM suite_data_registry
    WHERE registry_id = (payload ->> 'source_lane_registry_id')::uuid;
    IF NOT FOUND
       OR source_registry.registry_level <> 'source_lane'
       OR NOT source_registry.is_active
       OR source_registry.child_table <> TG_TABLE_NAME
       OR source_registry.source_lane_id <> payload ->> 'source_lane_id' THEN
        RAISE EXCEPTION 'typed Child source lane is not registered to %', TG_TABLE_NAME
            USING ERRCODE = '23514';
    END IF;

    IF row_registry.data_id_column <> source_registry.data_id_column
       OR NOT payload ? row_registry.data_id_column THEN
        RAISE EXCEPTION 'typed Child Mother registries disagree on a present data ID column'
            USING ERRCODE = '23514';
    END IF;

    child_id := (payload ->> row_registry.data_id_column)::uuid;
    father_id := (payload ->> 'palimpsest_id')::uuid;
    IF child_id = '00000000-0000-0000-0000-000000000000'::uuid
       OR substring(child_id::text FROM 15 FOR 1) <> '5'
       OR father_id = '00000000-0000-0000-0000-000000000000'::uuid
       OR substring(father_id::text FROM 15 FOR 1) <> '5' THEN
        RAISE EXCEPTION 'typed Child and Father IDs must be non-zero deterministic UUIDv5 values'
            USING ERRCODE = '23514';
    END IF;

    IF btrim(payload ->> 'type_stable_id') = ''
       OR payload ->> 'source_system' !~ '^[a-z][a-z0-9_.-]*$'
       OR btrim(payload ->> 'source_record_id') = ''
       OR (payload ->> 'source_version')::integer < 1 THEN
        RAISE EXCEPTION 'typed Child source/type stable identity is invalid'
            USING ERRCODE = '23514';
    END IF;

    child_privacy := (payload ->> 'privacy_level')::suite_privacy_level;
    IF child_privacy > row_registry.privacy_default
       OR child_privacy > source_registry.privacy_default THEN
        RAISE EXCEPTION 'typed Child privacy is broader than its Mother registries'
            USING ERRCODE = '23514';
    END IF;

    child_event_at := (payload ->> 'event_at')::timestamptz;
    child_captured_at := (payload ->> 'captured_at')::timestamptz;
    IF child_captured_at < child_event_at THEN
        RAISE EXCEPTION 'typed Child captured_at cannot be earlier than event_at'
            USING ERRCODE = '23514';
    END IF;
    IF payload ->> 'content_hash' !~ '^[0-9a-f]{64}$'
       OR jsonb_typeof(payload -> 'lineage') <> 'object'
       OR payload -> 'lineage' = '{}'::jsonb THEN
        RAISE EXCEPTION 'typed Child needs a SHA-256 content hash and non-empty lineage object'
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO father
    FROM palimpsest
    WHERE palimpsest_id = father_id;

    IF TG_TABLE_NAME = 'aichats' THEN
        IF payload ->> 'row_type' <> 'message'
           OR btrim(payload ->> 'session_id') = '' THEN
            RAISE EXCEPTION 'AI Chat Child rows must be normalized messages with a session_id'
                USING ERRCODE = '23514';
        END IF;
        SELECT * INTO conversation_registry
        FROM suite_data_registry
        WHERE child_table = 'aichats'
          AND registry_level = 'row_type'
          AND row_type = 'conversation'
          AND is_active;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'AI Chat conversation Father row type is not registered'
                USING ERRCODE = '23514';
        END IF;
        IF FOUND AND father.palimpsest_id IS NOT NULL AND (
            father.row_type_registry_id <> conversation_registry.registry_id
            OR father.source_lane_registry_id <> source_registry.registry_id
            OR father.type_stable_id <> payload ->> 'session_id'
            OR father.source_system <> 'aichats'
            OR father.source_record_id <> payload ->> 'session_id'
            OR father.privacy_level > child_privacy
        ) THEN
            RAISE EXCEPTION 'AI Chat message does not match its conversation Father'
                USING ERRCODE = '23514';
        END IF;
    ELSIF FOUND AND (
        father.row_type_registry_id <> row_registry.registry_id
        OR father.source_lane_registry_id <> source_registry.registry_id
        OR father.type_stable_id <> payload ->> 'type_stable_id'
        OR father.source_system <> payload ->> 'source_system'
        OR father.source_record_id <> payload ->> 'source_record_id'
        OR father.privacy_level > child_privacy
    ) THEN
        RAISE EXCEPTION 'typed Child identity does not match its existing Father projection'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION suite_validate_collector_child()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    payload JSONB := to_jsonb(NEW);
    path_checked_payload JSONB := payload;
BEGIN
    IF NOT payload ? 'observed_at'
       OR NOT payload ? 'original_payload'
       OR NOT payload ? 'source_cursor' THEN
        RAISE EXCEPTION 'collector Child needs observed_at, source_cursor, and original_payload'
            USING ERRCODE = '23514';
    END IF;
    IF (payload ->> 'captured_at')::timestamptz < (payload ->> 'observed_at')::timestamptz THEN
        RAISE EXCEPTION 'collector Child captured_at cannot precede observed_at'
            USING ERRCODE = '23514';
    END IF;
    -- Private AI Chat message text may truthfully mention local paths. Path-like
    -- storage and lineage fields remain forbidden, and HTTP redaction remains mandatory.
    IF TG_TABLE_NAME = 'aichats' THEN
        path_checked_payload := payload - 'content_text';
    END IF;
    IF path_checked_payload::text ~ '"(?:/Users/|/home/|/private/|/tmp/|file:|[A-Za-z]:\\\\)' THEN
        RAISE EXCEPTION 'absolute local source paths are forbidden in collector durable metadata'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

ALTER TABLE aichat_import_evidence
    DROP CONSTRAINT ux_aichat_import_evidence,
    ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    ADD COLUMN supersedes_evidence_id UUID
        REFERENCES aichat_import_evidence(evidence_id) ON DELETE RESTRICT,
    ADD CONSTRAINT ux_aichat_import_evidence_version
        UNIQUE (source_lane_id, source_record_id, evidence_kind, version),
    ADD CONSTRAINT aichat_import_evidence_version_shape CHECK (
        (version = 1 AND supersedes_evidence_id IS NULL)
        OR (version > 1 AND supersedes_evidence_id IS NOT NULL)
    );

CREATE TYPE suite_aichat_import_status AS ENUM ('succeeded', 'failed');

CREATE TABLE aichat_import_receipts (
    import_receipt_id UUID PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE CHECK (
        idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    input_fingerprint suite_sha256 NOT NULL,
    source_label TEXT NOT NULL CHECK (btrim(source_label) <> ''),
    import_mode TEXT NOT NULL DEFAULT 'append_upsert' CHECK (import_mode = 'append_upsert'),
    status suite_aichat_import_status NOT NULL,
    counts suite_json_object NOT NULL,
    baseline_comparison suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    failure_code TEXT NOT NULL DEFAULT '',
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT aichat_import_receipt_time CHECK (completed_at >= started_at),
    CONSTRAINT aichat_import_receipt_result CHECK (
        (status = 'failed' AND btrim(failure_code) <> '')
        OR (status = 'succeeded' AND failure_code = '')
    ),
    CONSTRAINT aichat_import_receipts_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
    )
);

CREATE TRIGGER trg_aichat_import_receipts_append_only
BEFORE UPDATE OR DELETE ON aichat_import_receipts
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();
