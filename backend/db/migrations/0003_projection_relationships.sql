-- Generic typed-Child contract plus the one shared cross-entity relationship layer.
-- Source details remain append-only; Father and the current-edge view are derived reads.

INSERT INTO suite_data_registry(
    registry_id,
    registry_level,
    child_table,
    relationship_lane_id,
    data_id_column,
    identity_namespace,
    cardinality,
    privacy_default,
    description,
    rules
) VALUES (
    '8b38da4c-d5eb-5a0a-bc27-bcad64a61859',
    'relationship_lane',
    'suite_relationship_edges',
    'shared_father_edges',
    'relationship_edge_id',
    '6c9364d2-22cb-50f7-841a-cccd5a406ec9',
    'many',
    'internal',
    'One versioned relationship layer whose endpoints are Father identities.',
    '{"endpoints":"palimpsest","normal_reads":"suite_current_relationship_edges","raw_versions_append_only":true}'
);

-- Future typed Child migrations attach these two triggers.  They deliberately
-- operate on a common column contract instead of creating a generic blob table.
CREATE FUNCTION suite_validate_typed_child_identity()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    payload JSONB := to_jsonb(NEW);
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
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
    IF FOUND AND (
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

CREATE FUNCTION suite_reject_typed_child_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'typed Child source versions are immutable; insert a new version instead of %',
        TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TYPE suite_relationship_direction AS ENUM ('directed', 'undirected');
CREATE TYPE suite_relationship_trust AS ENUM (
    'asserted',
    'verified',
    'disputed',
    'rejected'
);

CREATE TABLE suite_relationship_edges (
    relationship_edge_id UUID PRIMARY KEY CHECK (
        relationship_edge_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(relationship_edge_id::text FROM 15 FOR 1) = '5'
    ),
    relationship_stable_id UUID NOT NULL CHECK (
        relationship_stable_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(relationship_stable_id::text FROM 15 FOR 1) = '5'
    ),
    version INTEGER NOT NULL CHECK (version > 0),
    relationship_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    relationship_type TEXT NOT NULL CHECK (
        relationship_type ~ '^[a-z][a-z0-9_.-]*$'
    ),
    direction suite_relationship_direction NOT NULL,
    from_palimpsest_id UUID NOT NULL
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    to_palimpsest_id UUID NOT NULL
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    evidence_palimpsest_id UUID NOT NULL
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    evidence_row_type_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    evidence_source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    evidence_child_id UUID NOT NULL,
    evidence_child_table TEXT NOT NULL CHECK (
        evidence_child_table ~ '^[a-z][a-z0-9_]*$'
    ),
    evidence_type_stable_id TEXT NOT NULL CHECK (btrim(evidence_type_stable_id) <> ''),
    evidence_source_system TEXT NOT NULL CHECK (
        evidence_source_system ~ '^[a-z][a-z0-9_.-]*$'
    ),
    evidence_source_record_id TEXT NOT NULL CHECK (btrim(evidence_source_record_id) <> ''),
    evidence_source_version INTEGER NOT NULL CHECK (evidence_source_version > 0),
    evidence_privacy_level suite_privacy_level NOT NULL,
    evidence_event_at TIMESTAMPTZ NOT NULL,
    evidence_captured_at TIMESTAMPTZ NOT NULL,
    evidence_content_hash suite_sha256 NOT NULL,
    evidence_lineage suite_json_object NOT NULL,
    evidence suite_json_object NOT NULL,
    trust_state suite_relationship_trust NOT NULL,
    privacy_level suite_privacy_level NOT NULL,
    state suite_record_state NOT NULL DEFAULT 'active',
    valid_from TIMESTAMPTZ NOT NULL,
    valid_to TIMESTAMPTZ,
    asserted_at TIMESTAMPTZ NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    supersedes_relationship_edge_id UUID
        REFERENCES suite_relationship_edges(relationship_edge_id) ON DELETE RESTRICT,
    relationship_hash suite_sha256 NOT NULL,
    lineage suite_json_object NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_relationship_stable_version UNIQUE (relationship_stable_id, version),
    CONSTRAINT relationship_distinct_endpoints CHECK (
        from_palimpsest_id <> to_palimpsest_id
    ),
    CONSTRAINT relationship_undirected_canonical CHECK (
        direction <> 'undirected' OR from_palimpsest_id < to_palimpsest_id
    ),
    CONSTRAINT relationship_valid_window CHECK (
        valid_to IS NULL OR valid_to > valid_from
    ),
    CONSTRAINT relationship_evidence_time CHECK (
        evidence_captured_at >= evidence_event_at
    ),
    CONSTRAINT relationship_version_shape CHECK (
        (version = 1 AND supersedes_relationship_edge_id IS NULL)
        OR (version > 1 AND supersedes_relationship_edge_id IS NOT NULL)
    ),
    CONSTRAINT relationship_evidence_nonempty CHECK (
        evidence_lineage <> '{}'::jsonb
        AND evidence <> '{}'::jsonb
        AND lineage <> '{}'::jsonb
    )
);

CREATE INDEX ix_relationship_from_current
    ON suite_relationship_edges (from_palimpsest_id, relationship_type, version DESC);
CREATE INDEX ix_relationship_to_current
    ON suite_relationship_edges (to_palimpsest_id, relationship_type, version DESC);
CREATE INDEX ix_relationship_evidence_father
    ON suite_relationship_edges (evidence_palimpsest_id, version DESC);
CREATE INDEX ix_relationship_evidence_child
    ON suite_relationship_edges (evidence_child_table, evidence_child_id);
CREATE INDEX ix_relationship_validity
    ON suite_relationship_edges (state, valid_from, valid_to);
CREATE INDEX ix_relationship_evidence_gin ON suite_relationship_edges USING GIN (evidence);
CREATE INDEX ix_relationship_lineage_gin ON suite_relationship_edges USING GIN (lineage);
CREATE INDEX ix_relationship_metadata_gin ON suite_relationship_edges USING GIN (metadata);

CREATE FUNCTION suite_validate_relationship_edge()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    lane_registry suite_data_registry%ROWTYPE;
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
    from_father palimpsest%ROWTYPE;
    to_father palimpsest%ROWTYPE;
    evidence_father palimpsest%ROWTYPE;
    prior_edge suite_relationship_edges%ROWTYPE;
    child_payload JSONB;
    child_privacy suite_privacy_level;
BEGIN
    SELECT * INTO lane_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.relationship_lane_registry_id;
    IF NOT FOUND
       OR lane_registry.registry_level <> 'relationship_lane'
       OR lane_registry.child_table <> 'suite_relationship_edges'
       OR lane_registry.relationship_lane_id <> 'shared_father_edges'
       OR NOT lane_registry.is_active THEN
        RAISE EXCEPTION 'relationship lane is not the active shared Father edge registry'
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO row_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.evidence_row_type_registry_id;
    SELECT * INTO source_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.evidence_source_lane_registry_id;
    IF row_registry.registry_id IS NULL
       OR source_registry.registry_id IS NULL
       OR row_registry.registry_level <> 'row_type'
       OR source_registry.registry_level <> 'source_lane'
       OR NOT row_registry.is_active
       OR NOT source_registry.is_active
       OR row_registry.child_table <> NEW.evidence_child_table
       OR source_registry.child_table <> NEW.evidence_child_table
       OR row_registry.data_id_column <> source_registry.data_id_column THEN
        RAISE EXCEPTION 'relationship evidence Mother identity is invalid'
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO from_father FROM palimpsest WHERE palimpsest_id = NEW.from_palimpsest_id;
    SELECT * INTO to_father FROM palimpsest WHERE palimpsest_id = NEW.to_palimpsest_id;
    SELECT * INTO evidence_father
    FROM palimpsest WHERE palimpsest_id = NEW.evidence_palimpsest_id;
    IF from_father.palimpsest_id IS NULL
       OR to_father.palimpsest_id IS NULL
       OR evidence_father.palimpsest_id IS NULL THEN
        RAISE EXCEPTION 'relationship Father endpoint or evidence Father is missing'
            USING ERRCODE = '23503';
    END IF;

    IF evidence_father.row_type_registry_id <> NEW.evidence_row_type_registry_id
       OR evidence_father.source_lane_registry_id <> NEW.evidence_source_lane_registry_id
       OR evidence_father.type_stable_id <> NEW.evidence_type_stable_id
       OR evidence_father.source_system <> NEW.evidence_source_system
       OR evidence_father.source_record_id <> NEW.evidence_source_record_id THEN
        RAISE EXCEPTION 'relationship evidence Father identity is inconsistent'
            USING ERRCODE = '23514';
    END IF;

    EXECUTE format(
        'SELECT to_jsonb(t) FROM public.%I AS t WHERE %I = $1',
        NEW.evidence_child_table,
        row_registry.data_id_column
    ) INTO child_payload USING NEW.evidence_child_id;
    IF child_payload IS NULL THEN
        RAISE EXCEPTION 'relationship evidence Child row is missing'
            USING ERRCODE = '23503';
    END IF;

    IF NEW.evidence_child_table = 'agentops' THEN
        IF (child_payload ->> 'registry_id')::uuid <> NEW.evidence_row_type_registry_id
           OR (child_payload ->> 'source_lane_registry_id')::uuid <>
                NEW.evidence_source_lane_registry_id
           OR (child_payload ->> 'palimpsest_id')::uuid <> NEW.evidence_palimpsest_id
           OR (child_payload ->> 'logical_key') || ':v' || (child_payload ->> 'version') <>
                NEW.evidence_type_stable_id
           OR NEW.evidence_source_system <> 'agentops'
           OR (child_payload ->> 'logical_key') || ':v' || (child_payload ->> 'version') <>
                NEW.evidence_source_record_id
           OR (child_payload ->> 'version')::integer <> NEW.evidence_source_version
           OR (child_payload ->> 'privacy_level')::suite_privacy_level <>
                NEW.evidence_privacy_level
           OR (child_payload ->> 'effective_at')::timestamptz <> NEW.evidence_event_at
           OR (child_payload ->> 'created_at')::timestamptz <> NEW.evidence_captured_at
           OR child_payload ->> 'content_hash' <> NEW.evidence_content_hash::text THEN
            RAISE EXCEPTION 'relationship evidence does not exactly match Agent Ops Child'
                USING ERRCODE = '23514';
        END IF;
    ELSE
        IF (child_payload ->> 'row_type_registry_id')::uuid <>
                NEW.evidence_row_type_registry_id
           OR (child_payload ->> 'source_lane_registry_id')::uuid <>
                NEW.evidence_source_lane_registry_id
           OR (child_payload ->> 'palimpsest_id')::uuid <> NEW.evidence_palimpsest_id
           OR child_payload ->> 'type_stable_id' <> NEW.evidence_type_stable_id
           OR child_payload ->> 'source_system' <> NEW.evidence_source_system
           OR child_payload ->> 'source_record_id' <> NEW.evidence_source_record_id
           OR (child_payload ->> 'source_version')::integer <> NEW.evidence_source_version
           OR (child_payload ->> 'privacy_level')::suite_privacy_level <>
                NEW.evidence_privacy_level
           OR (child_payload ->> 'event_at')::timestamptz <> NEW.evidence_event_at
           OR (child_payload ->> 'captured_at')::timestamptz <> NEW.evidence_captured_at
           OR child_payload ->> 'content_hash' <> NEW.evidence_content_hash::text
           OR child_payload -> 'lineage' <> NEW.evidence_lineage::jsonb THEN
            RAISE EXCEPTION 'relationship evidence does not exactly match typed Child'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    child_privacy := NEW.evidence_privacy_level;
    IF NEW.privacy_level > lane_registry.privacy_default
       OR NEW.privacy_level > row_registry.privacy_default
       OR NEW.privacy_level > source_registry.privacy_default
       OR NEW.privacy_level > from_father.privacy_level
       OR NEW.privacy_level > to_father.privacy_level
       OR NEW.privacy_level > evidence_father.privacy_level
       OR NEW.privacy_level > child_privacy THEN
        RAISE EXCEPTION 'relationship privacy is broader than endpoint or evidence truth'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.version > 1 THEN
        SELECT * INTO prior_edge
        FROM suite_relationship_edges
        WHERE relationship_edge_id = NEW.supersedes_relationship_edge_id;
        IF NOT FOUND
           OR prior_edge.relationship_stable_id <> NEW.relationship_stable_id
           OR prior_edge.version <> NEW.version - 1 THEN
            RAISE EXCEPTION 'relationship version must supersede the immediately prior stable edge'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_relationship_validate
BEFORE INSERT ON suite_relationship_edges
FOR EACH ROW EXECUTE FUNCTION suite_validate_relationship_edge();

CREATE FUNCTION suite_relationship_edge_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'relationship versions are append-only; insert a new version instead of %', TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_relationship_append_only
BEFORE UPDATE OR DELETE ON suite_relationship_edges
FOR EACH ROW EXECUTE FUNCTION suite_relationship_edge_append_only();

CREATE VIEW suite_current_relationship_edges AS
SELECT
    latest.relationship_edge_id,
    latest.relationship_stable_id,
    latest.version,
    latest.relationship_lane_registry_id,
    latest.relationship_type,
    latest.direction,
    latest.from_palimpsest_id,
    latest.to_palimpsest_id,
    latest.evidence_palimpsest_id,
    latest.trust_state,
    latest.privacy_level,
    latest.state,
    latest.valid_from,
    latest.valid_to,
    latest.asserted_at,
    latest.captured_at,
    latest.relationship_hash,
    latest.metadata,
    latest.created_at
FROM (
    SELECT DISTINCT ON (relationship_stable_id) *
    FROM suite_relationship_edges
    ORDER BY relationship_stable_id, version DESC, relationship_edge_id DESC
) AS latest
WHERE latest.state = 'active'
  AND latest.valid_from <= statement_timestamp()
  AND (latest.valid_to IS NULL OR latest.valid_to > statement_timestamp());
