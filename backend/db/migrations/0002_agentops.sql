-- Agent Ops durable truth: one singular PostgreSQL table.
-- Generated Markdown/JSON/context files are consumption artifacts only.

INSERT INTO suite_data_registry(
    registry_id,
    registry_level,
    child_table,
    row_type,
    data_id_column,
    identity_namespace,
    cardinality,
    privacy_default,
    description,
    rules
) VALUES
    ('16ace6d9-f70a-5c8f-9e9b-7bd969737c3a', 'row_type', 'agentops', 'instruction', 'agentops_id', '9104052e-1304-50f0-86a7-ad7bf76984d1', 'many', 'internal', 'Exact operator or system instruction.', '{"requires":"instructions_markdown","durable_source":"postgresql.agentops"}'),
    ('d6d4d4b9-6691-5ce8-b6b8-ebbe6077978a', 'row_type', 'agentops', 'decision', 'agentops_id', 'ec763e5c-4757-5aa0-9861-579b8774b224', 'many', 'internal', 'Decision and its rationale.', '{"requires":["decision_markdown","decision_rationale_markdown"],"durable_source":"postgresql.agentops"}'),
    ('353dd2de-7d69-533b-a5c9-cff467ac3103', 'row_type', 'agentops', 'task', 'agentops_id', 'dac2d604-1dd0-5edb-807f-f77e93d6e3c6', 'many', 'internal', 'Owned Agent Ops task state.', '{"requires":["status","owner_id"],"durable_source":"postgresql.agentops"}'),
    ('cdfcceff-4173-53d2-9a7e-ba05b284fd96', 'row_type', 'agentops', 'proof', 'agentops_id', 'd3ad86e1-aeae-52f7-9347-990a16c188f2', 'many', 'internal', 'Structured proof or evidence record.', '{"requires":"proofs_json","durable_source":"postgresql.agentops"}'),
    ('b2d42b67-5bdd-5e1e-95a3-4365e0ab53ef', 'row_type', 'agentops', 'note', 'agentops_id', '1db18e6e-6624-5af9-b921-78cdacd14137', 'many', 'internal', 'Canonical Agent Ops note.', '{"durable_source":"postgresql.agentops"}'),
    ('88adf0bd-470b-562b-8641-c0d1b9d165af', 'row_type', 'agentops', 'incident', 'agentops_id', 'b16d8096-eb2a-59da-aa3e-5a03b0ad81e9', 'many', 'internal', 'Incident and recovery record.', '{"durable_source":"postgresql.agentops"}'),
    ('47c9873d-6e4e-56ce-8def-4154157d6442', 'row_type', 'agentops', 'policy', 'agentops_id', '44e6addf-ad09-5243-b1f6-3be84bc81e74', 'many', 'internal', 'Current operating policy.', '{"durable_source":"postgresql.agentops"}'),
    ('5ae4a7e1-4d0c-5ac6-b71f-23585d3019b8', 'row_type', 'agentops', 'question', 'agentops_id', '9e76ab7d-6748-5ddc-a158-9dd31d32ef1e', 'many', 'internal', 'Unresolved or answered operator question.', '{"durable_source":"postgresql.agentops"}'),
    ('4338898b-ecdc-5abd-af10-ea839d02de7a', 'row_type', 'agentops', 'answer', 'agentops_id', '9c455184-79b2-5f51-b175-660f6e25a897', 'many', 'internal', 'Canonical answer or clarification.', '{"durable_source":"postgresql.agentops"}'),
    ('0b7ee389-8fe7-545a-af65-87851f8f0aa7', 'row_type', 'agentops', 'research', 'agentops_id', '12c2e101-27a2-5653-9311-442e045bc9fe', 'many', 'internal', 'Research finding with exact evidence.', '{"durable_source":"postgresql.agentops"}'),
    ('56b02419-595f-5c81-a783-5bcc5dc79387', 'row_type', 'agentops', 'mistake', 'agentops_id', '7d1f44bf-fe5e-5da4-b464-9c2b93a37389', 'many', 'internal', 'Mistake and corrective rule.', '{"durable_source":"postgresql.agentops"}'),
    ('9096e0e2-0f22-57a8-8544-7c01ffa5864a', 'row_type', 'agentops', 'approval', 'agentops_id', '560d3ba2-b62d-50cc-8fb3-93b08d29fe3d', 'many', 'internal', 'Explicit operator approval.', '{"durable_source":"postgresql.agentops"}');

INSERT INTO suite_data_registry(
    registry_id,
    registry_level,
    child_table,
    source_lane_id,
    data_id_column,
    identity_namespace,
    cardinality,
    privacy_default,
    description,
    rules
) VALUES (
    '8b285b97-cbba-5ddf-a58c-d84308c71142',
    'source_lane',
    'agentops',
    'agentops_direct',
    'agentops_id',
    '32ea1db9-2aa1-5ec3-a05b-383f52bde667',
    'many',
    'internal',
    'Direct validated writes to the PostgreSQL Agent Ops table.',
    '{"accepts_files":false,"durable_source":"postgresql.agentops","file_ingest_forbidden":true}'
);

INSERT INTO suite_data_registry(
    registry_id,
    registry_level,
    child_table,
    consumption_lane_id,
    data_id_column,
    identity_namespace,
    cardinality,
    privacy_default,
    description,
    rules
) VALUES (
    '2e04d433-2987-56f4-b3df-83046acc84e9',
    'consumption_lane',
    'agentops',
    'agentops_artifact_build',
    'agentops_id',
    '43d36539-4b85-540b-8d16-ff46d6090ad2',
    'many',
    'internal',
    'Generate disposable Markdown, JSON, and agent context from exact Agent Ops rows.',
    '{"child_detail_exception":true,"exception_reason":"exact instructions and decisions are required","generated_files_are_durable":false,"generated_files_may_be_deleted":true,"reads":"postgresql.agentops"}'
);

CREATE TABLE agentops (
    agentops_id UUID PRIMARY KEY CHECK (
        agentops_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(agentops_id::text FROM 15 FOR 1) = '5'
    ),
    registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    palimpsest_id UUID NOT NULL UNIQUE
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    logical_key TEXT NOT NULL CHECK (
        logical_key ~ '^[a-z0-9][a-z0-9._:/-]{1,239}$'
    ),
    idempotency_key TEXT NOT NULL UNIQUE CHECK (
        idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    request_hash suite_sha256 NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    entry_type TEXT NOT NULL CHECK (
        entry_type IN (
            'instruction', 'decision', 'task', 'proof', 'note', 'incident',
            'policy', 'question', 'answer', 'research', 'mistake', 'approval'
        )
    ),
    title TEXT NOT NULL CHECK (btrim(title) <> '' AND length(title) <= 300),
    content_markdown TEXT NOT NULL CHECK (btrim(content_markdown) <> ''),
    instructions_markdown TEXT NOT NULL DEFAULT '',
    decision_markdown TEXT NOT NULL DEFAULT '',
    decision_rationale_markdown TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (
        status IN ('draft', 'active', 'completed', 'superseded', 'cancelled', 'blocked')
    ),
    owner_id TEXT NOT NULL CHECK (
        owner_id ~ '^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,159}$'
    ),
    privacy_level suite_privacy_level NOT NULL,
    source_lane_id TEXT NOT NULL DEFAULT 'agentops_direct'
        CHECK (source_lane_id = 'agentops_direct'),
    effective_at TIMESTAMPTZ NOT NULL,
    proofs_json suite_json_array NOT NULL DEFAULT '[]'::jsonb,
    relationships_json suite_json_array NOT NULL DEFAULT '[]'::jsonb,
    tags TEXT[] NOT NULL DEFAULT '{}'::text[] CHECK (
        array_position(tags, NULL) IS NULL AND cardinality(tags) <= 100
    ),
    metadata_json suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    content_hash suite_sha256 NOT NULL,
    supersedes_agentops_id UUID
        REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_agentops_logical_version UNIQUE (logical_key, version),
    CONSTRAINT agentops_not_self_superseding CHECK (
        supersedes_agentops_id IS NULL OR supersedes_agentops_id <> agentops_id
    ),
    CONSTRAINT agentops_version_shape CHECK (
        (version = 1 AND supersedes_agentops_id IS NULL)
        OR (version > 1 AND supersedes_agentops_id IS NOT NULL)
    ),
    CONSTRAINT agentops_instruction_shape CHECK (
        entry_type <> 'instruction' OR btrim(instructions_markdown) <> ''
    ),
    CONSTRAINT agentops_decision_shape CHECK (
        entry_type <> 'decision'
        OR (
            btrim(decision_markdown) <> ''
            AND btrim(decision_rationale_markdown) <> ''
        )
    ),
    CONSTRAINT agentops_proof_shape CHECK (
        entry_type <> 'proof' OR jsonb_array_length(proofs_json) > 0
    )
);

CREATE INDEX ix_agentops_current
    ON agentops (logical_key, version DESC, agentops_id DESC);
CREATE INDEX ix_agentops_request_hash ON agentops (request_hash);
CREATE INDEX ix_agentops_status_privacy
    ON agentops (status, privacy_level, effective_at DESC);
CREATE INDEX ix_agentops_registry ON agentops (registry_id, source_lane_registry_id);
CREATE INDEX ix_agentops_proofs_gin ON agentops USING GIN (proofs_json);
CREATE INDEX ix_agentops_relationships_gin ON agentops USING GIN (relationships_json);
CREATE INDEX ix_agentops_tags_gin ON agentops USING GIN (tags);
CREATE INDEX ix_agentops_metadata_gin ON agentops USING GIN (metadata_json);

CREATE FUNCTION suite_validate_agentops_row()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
    father palimpsest%ROWTYPE;
    previous agentops%ROWTYPE;
    proof JSONB;
    relationship JSONB;
    proof_count INTEGER;
    unique_proof_count INTEGER;
    relationship_count INTEGER;
    unique_relationship_count INTEGER;
BEGIN
    SELECT * INTO row_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.registry_id;

    IF NOT FOUND
       OR row_registry.registry_level <> 'row_type'
       OR row_registry.child_table <> 'agentops'
       OR row_registry.row_type <> NEW.entry_type
       OR NOT row_registry.is_active THEN
        RAISE EXCEPTION 'registry_id % is not the active Agent Ops row type %',
            NEW.registry_id, NEW.entry_type
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO source_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.source_lane_registry_id;

    IF NOT FOUND
       OR source_registry.registry_level <> 'source_lane'
       OR source_registry.child_table <> 'agentops'
       OR source_registry.source_lane_id <> NEW.source_lane_id
       OR NOT source_registry.is_active THEN
        RAISE EXCEPTION 'source_lane_registry_id % is not active Agent Ops lane %',
            NEW.source_lane_registry_id, NEW.source_lane_id
            USING ERRCODE = '23514';
    END IF;

    IF NEW.privacy_level > row_registry.privacy_default
       OR NEW.privacy_level > source_registry.privacy_default THEN
        RAISE EXCEPTION 'Agent Ops privacy % is broader than Mother defaults',
            NEW.privacy_level
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO father
    FROM palimpsest
    WHERE palimpsest_id = NEW.palimpsest_id;

    IF NOT FOUND
       OR father.row_type_registry_id <> NEW.registry_id
       OR father.source_lane_registry_id <> NEW.source_lane_registry_id
       OR father.type_stable_id <> NEW.logical_key || ':v' || NEW.version::text
       OR father.kind <> 'agentops.' || NEW.entry_type
       OR father.source_system <> 'agentops'
       OR father.source_record_id <> NEW.logical_key || ':v' || NEW.version::text
       OR father.title <> NEW.title
       OR father.event_at <> NEW.effective_at
       OR father.captured_at < father.event_at
       OR father.privacy_level <> NEW.privacy_level
       OR father.content_hash <> NEW.content_hash THEN
        RAISE EXCEPTION 'palimpsest_id % does not match Agent Ops identity/content',
            NEW.palimpsest_id
            USING ERRCODE = '23514';
    END IF;

    IF NEW.version > 1 THEN
        SELECT * INTO previous
        FROM agentops
        WHERE agentops_id = NEW.supersedes_agentops_id;
        IF NOT FOUND
           OR previous.logical_key <> NEW.logical_key
           OR previous.version <> NEW.version - 1
           OR father.supersedes_palimpsest_id IS DISTINCT FROM previous.palimpsest_id THEN
            RAISE EXCEPTION 'Agent Ops version % must supersede version % of %',
                NEW.version, NEW.version - 1, NEW.logical_key
                USING ERRCODE = '23514';
        END IF;
    ELSIF father.supersedes_palimpsest_id IS NOT NULL THEN
        RAISE EXCEPTION 'Agent Ops version 1 father cannot supersede another father row'
            USING ERRCODE = '23514';
    END IF;

    SELECT count(*), count(DISTINCT item ->> 'proof_id')
    INTO proof_count, unique_proof_count
    FROM jsonb_array_elements(NEW.proofs_json) AS item;

    IF proof_count <> unique_proof_count THEN
        RAISE EXCEPTION 'Agent Ops proof_id values must be unique'
            USING ERRCODE = '23514';
    END IF;

    FOR proof IN SELECT value FROM jsonb_array_elements(NEW.proofs_json)
    LOOP
        IF jsonb_typeof(proof) <> 'object'
           OR btrim(COALESCE(proof ->> 'proof_id', '')) = ''
           OR btrim(COALESCE(proof ->> 'proof_type', '')) = ''
           OR btrim(COALESCE(proof ->> 'reference', '')) = '' THEN
            RAISE EXCEPTION 'each Agent Ops proof needs proof_id, proof_type, and reference'
                USING ERRCODE = '23514';
        END IF;
        IF proof ->> 'reference' ~ '^(\/|~|file:)'
           OR proof ->> 'reference' ~ '(^|\/)\.\.(\/|$)'
           OR position(chr(92) IN proof ->> 'reference') > 0 THEN
            RAISE EXCEPTION 'Agent Ops proof reference must be a logical ID, URL, or safe relative artifact reference'
                USING ERRCODE = '23514';
        END IF;
        IF proof ? 'sha256'
           AND COALESCE(proof ->> 'sha256', '') <> ''
           AND proof ->> 'sha256' !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'Agent Ops proof sha256 is invalid'
                USING ERRCODE = '23514';
        END IF;
        IF proof ? 'metadata' AND jsonb_typeof(proof -> 'metadata') <> 'object' THEN
            RAISE EXCEPTION 'Agent Ops proof metadata must be an object'
                USING ERRCODE = '23514';
        END IF;
    END LOOP;

    FOR relationship IN SELECT value FROM jsonb_array_elements(NEW.relationships_json)
    LOOP
        IF jsonb_typeof(relationship) <> 'object'
           OR btrim(COALESCE(relationship ->> 'relation_type', '')) = ''
           OR btrim(COALESCE(relationship ->> 'target_type', '')) = ''
           OR btrim(COALESCE(relationship ->> 'target_id', '')) = '' THEN
            RAISE EXCEPTION 'each Agent Ops relationship needs relation_type, target_type, and target_id'
                USING ERRCODE = '23514';
        END IF;
        IF relationship ? 'metadata'
           AND jsonb_typeof(relationship -> 'metadata') <> 'object' THEN
            RAISE EXCEPTION 'Agent Ops relationship metadata must be an object'
                USING ERRCODE = '23514';
        END IF;
    END LOOP;

    SELECT count(*), count(DISTINCT concat_ws(
        chr(31),
        item ->> 'relation_type',
        item ->> 'target_type',
        item ->> 'target_id'
    ))
    INTO relationship_count, unique_relationship_count
    FROM jsonb_array_elements(NEW.relationships_json) AS item;

    IF relationship_count <> unique_relationship_count THEN
        RAISE EXCEPTION 'Agent Ops relationship values must be unique'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_agentops_validate
BEFORE INSERT ON agentops
FOR EACH ROW EXECUTE FUNCTION suite_validate_agentops_row();

CREATE FUNCTION suite_agentops_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Agent Ops is append-only; create a new version instead of %', TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_agentops_append_only
BEFORE UPDATE OR DELETE ON agentops
FOR EACH ROW EXECUTE FUNCTION suite_agentops_append_only();
