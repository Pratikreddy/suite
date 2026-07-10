-- A provider may reuse a session identifier used by another provider. Father
-- type identity is therefore lane-scoped while the typed Child keeps the
-- original session_id verbatim.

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
    conversation_stable_id TEXT;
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
        conversation_stable_id := (payload ->> 'source_lane_id') || ':' || (payload ->> 'session_id');
        IF father.palimpsest_id IS NOT NULL AND (
            father.row_type_registry_id <> conversation_registry.registry_id
            OR father.source_lane_registry_id <> source_registry.registry_id
            OR father.type_stable_id <> conversation_stable_id
            OR father.source_system <> 'aichats'
            OR father.source_record_id <> payload ->> 'session_id'
            OR father.privacy_level > child_privacy
        ) THEN
            RAISE EXCEPTION 'AI Chat message does not match its lane-scoped conversation Father'
                USING ERRCODE = '23514';
        END IF;
    ELSIF father.palimpsest_id IS NOT NULL AND (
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
