-- Suite PostgreSQL core: Mother registry plus Father Palimpsest spine.
-- Child/detail tables and shared relationship tables are added by later tasks.

CREATE TYPE suite_privacy_level AS ENUM ('private', 'internal', 'public_safe');
CREATE TYPE suite_registry_level AS ENUM (
    'row_type',
    'source_lane',
    'consumption_lane',
    'relationship_lane'
);
CREATE TYPE suite_cardinality AS ENUM ('one', 'zero_or_one', 'many', 'one_or_many');
CREATE TYPE suite_record_state AS ENUM ('active', 'superseded', 'deleted');

CREATE DOMAIN suite_sha256 AS TEXT
    CHECK (VALUE ~ '^[0-9a-f]{64}$');

CREATE DOMAIN suite_json_object AS JSONB
    CHECK (jsonb_typeof(VALUE) = 'object');

CREATE DOMAIN suite_json_array AS JSONB
    CHECK (jsonb_typeof(VALUE) = 'array');

CREATE TABLE suite_data_registry (
    registry_id UUID PRIMARY KEY CHECK (
        registry_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(registry_id::text FROM 15 FOR 1) = '5'
    ),
    registry_level suite_registry_level NOT NULL,
    child_table TEXT NOT NULL CHECK (child_table ~ '^[a-z][a-z0-9_]*$'),
    row_type TEXT CHECK (row_type IS NULL OR row_type ~ '^[a-z][a-z0-9_.-]*$'),
    source_lane_id TEXT CHECK (source_lane_id IS NULL OR source_lane_id ~ '^[a-z][a-z0-9_.-]*$'),
    consumption_lane_id TEXT CHECK (
        consumption_lane_id IS NULL OR consumption_lane_id ~ '^[a-z][a-z0-9_.-]*$'
    ),
    relationship_lane_id TEXT CHECK (
        relationship_lane_id IS NULL OR relationship_lane_id ~ '^[a-z][a-z0-9_.-]*$'
    ),
    data_id_column TEXT NOT NULL CHECK (data_id_column ~ '^[a-z][a-z0-9_]*$'),
    identity_namespace UUID NOT NULL CHECK (
        identity_namespace <> '00000000-0000-0000-0000-000000000000'::uuid
    ),
    cardinality suite_cardinality NOT NULL DEFAULT 'many',
    privacy_default suite_privacy_level NOT NULL DEFAULT 'private',
    description TEXT NOT NULL DEFAULT '',
    rules suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT suite_data_registry_level_shape CHECK (
        CASE registry_level
            WHEN 'row_type' THEN
                row_type IS NOT NULL
                AND source_lane_id IS NULL
                AND consumption_lane_id IS NULL
                AND relationship_lane_id IS NULL
            WHEN 'source_lane' THEN
                row_type IS NULL
                AND source_lane_id IS NOT NULL
                AND consumption_lane_id IS NULL
                AND relationship_lane_id IS NULL
            WHEN 'consumption_lane' THEN
                row_type IS NULL
                AND source_lane_id IS NULL
                AND consumption_lane_id IS NOT NULL
                AND relationship_lane_id IS NULL
            WHEN 'relationship_lane' THEN
                row_type IS NULL
                AND source_lane_id IS NULL
                AND consumption_lane_id IS NULL
                AND relationship_lane_id IS NOT NULL
        END
    )
);

CREATE UNIQUE INDEX ux_registry_row_type
    ON suite_data_registry (child_table, row_type)
    WHERE registry_level = 'row_type';
CREATE UNIQUE INDEX ux_registry_source_lane
    ON suite_data_registry (child_table, source_lane_id)
    WHERE registry_level = 'source_lane';
CREATE UNIQUE INDEX ux_registry_consumption_lane
    ON suite_data_registry (child_table, consumption_lane_id)
    WHERE registry_level = 'consumption_lane';
CREATE UNIQUE INDEX ux_registry_relationship_lane
    ON suite_data_registry (child_table, relationship_lane_id)
    WHERE registry_level = 'relationship_lane';
CREATE INDEX ix_registry_active_level
    ON suite_data_registry (registry_level, child_table)
    WHERE is_active;
CREATE INDEX ix_registry_rules_gin ON suite_data_registry USING GIN (rules);

CREATE FUNCTION suite_set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_registry_updated_at
BEFORE UPDATE ON suite_data_registry
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE TABLE palimpsest (
    palimpsest_id UUID PRIMARY KEY CHECK (
        palimpsest_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(palimpsest_id::text FROM 15 FOR 1) = '5'
    ),
    row_type_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    type_stable_id TEXT NOT NULL CHECK (btrim(type_stable_id) <> ''),
    kind TEXT NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_.-]*$'),
    title TEXT NOT NULL CHECK (btrim(title) <> ''),
    summary TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL DEFAULT '',
    state suite_record_state NOT NULL DEFAULT 'active',
    source_system TEXT NOT NULL CHECK (source_system ~ '^[a-z][a-z0-9_.-]*$'),
    source_record_id TEXT NOT NULL CHECK (btrim(source_record_id) <> ''),
    source_uri TEXT CHECK (
        source_uri IS NULL OR source_uri ~ '^[a-z][a-z0-9+.-]*://[^[:space:]]+$'
    ),
    event_at TIMESTAMPTZ NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    privacy_level suite_privacy_level NOT NULL,
    content_hash suite_sha256 NOT NULL,
    tags TEXT[] NOT NULL DEFAULT '{}'::text[],
    links suite_json_array NOT NULL DEFAULT '[]'::jsonb,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    annotation suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    supersedes_palimpsest_id UUID
        REFERENCES palimpsest(palimpsest_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    search_document TSVECTOR GENERATED ALWAYS AS (
        to_tsvector(
            'simple',
            coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(body_text, '')
        )
    ) STORED,
    CONSTRAINT ux_palimpsest_type_stable UNIQUE (row_type_registry_id, type_stable_id),
    CONSTRAINT ux_palimpsest_source_stable UNIQUE (
        source_lane_registry_id,
        source_system,
        source_record_id
    ),
    CONSTRAINT palimpsest_not_self_superseding CHECK (
        supersedes_palimpsest_id IS NULL OR supersedes_palimpsest_id <> palimpsest_id
    )
);

CREATE INDEX ix_palimpsest_event_at ON palimpsest (event_at DESC, palimpsest_id);
CREATE INDEX ix_palimpsest_kind_state ON palimpsest (kind, state, event_at DESC);
CREATE INDEX ix_palimpsest_privacy_state ON palimpsest (privacy_level, state);
CREATE INDEX ix_palimpsest_source_identity
    ON palimpsest (source_system, source_record_id);
CREATE INDEX ix_palimpsest_search_gin ON palimpsest USING GIN (search_document);
CREATE INDEX ix_palimpsest_tags_gin ON palimpsest USING GIN (tags);
CREATE INDEX ix_palimpsest_links_gin ON palimpsest USING GIN (links);
CREATE INDEX ix_palimpsest_metadata_gin ON palimpsest USING GIN (metadata);

CREATE FUNCTION suite_validate_palimpsest_identity()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
BEGIN
    SELECT * INTO row_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.row_type_registry_id;

    IF NOT FOUND OR row_registry.registry_level <> 'row_type' OR NOT row_registry.is_active THEN
        RAISE EXCEPTION 'row_type_registry_id % is not an active row_type registry',
            NEW.row_type_registry_id
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO source_registry
    FROM suite_data_registry
    WHERE registry_id = NEW.source_lane_registry_id;

    IF NOT FOUND OR source_registry.registry_level <> 'source_lane' OR NOT source_registry.is_active THEN
        RAISE EXCEPTION 'source_lane_registry_id % is not an active source_lane registry',
            NEW.source_lane_registry_id
            USING ERRCODE = '23514';
    END IF;

    IF row_registry.child_table <> source_registry.child_table THEN
        RAISE EXCEPTION 'row type table % does not match source lane table %',
            row_registry.child_table,
            source_registry.child_table
            USING ERRCODE = '23514';
    END IF;

    IF NEW.privacy_level > row_registry.privacy_default
       OR NEW.privacy_level > source_registry.privacy_default THEN
        RAISE EXCEPTION 'father privacy % is broader than its registry defaults', NEW.privacy_level
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_palimpsest_registry_identity
BEFORE INSERT OR UPDATE OF row_type_registry_id, source_lane_registry_id, privacy_level
ON palimpsest
FOR EACH ROW EXECUTE FUNCTION suite_validate_palimpsest_identity();

CREATE TRIGGER trg_palimpsest_updated_at
BEFORE UPDATE ON palimpsest
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();
