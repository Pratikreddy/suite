-- Preserve the complete Twit SQLite version history inside PostgreSQL without
-- creating new product Fathers.  These rows are normalized internal detail of
-- the existing x Child/Father identity: they are not a new Mother row, servant,
-- consumption lane, or product-facing table.

CREATE INDEX idx_x_source_record_version
ON x(source_record_id, source_version DESC);

CREATE TABLE x_source_versions (
    x_source_version_id UUID PRIMARY KEY
        CHECK (substring(x_source_version_id::text FROM 15 FOR 1) = '5'),
    row_type_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    palimpsest_id UUID NOT NULL
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    parent_source_record_id TEXT NOT NULL
        CHECK (btrim(parent_source_record_id) <> ''),
    source_kind TEXT NOT NULL
        CHECK (source_kind IN ('post', 'comment')),
    source_entity_stable_id TEXT NOT NULL
        CHECK (btrim(source_entity_stable_id) <> ''),
    source_entity_rowid BIGINT NOT NULL CHECK (source_entity_rowid > 0),
    source_version_rowid BIGINT NOT NULL CHECK (source_version_rowid > 0),
    version_hash suite_sha256 NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    source_event_at TIMESTAMPTZ,
    source_event_at_text TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    author_handle TEXT NOT NULL DEFAULT '',
    author_name TEXT NOT NULL DEFAULT '',
    text_content TEXT,
    stats_json_text TEXT,
    raw_payload_text TEXT NOT NULL,
    source_method TEXT NOT NULL DEFAULT '',
    source_database_sha256 suite_sha256 NOT NULL,
    source_row_sha256 suite_sha256 NOT NULL,
    raw_payload_sha256 suite_sha256 NOT NULL,
    migration_batch_id UUID NOT NULL
        CHECK (substring(migration_batch_id::text FROM 15 FOR 1) = '5'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(source_kind, source_entity_stable_id, version_hash)
);

CREATE INDEX idx_x_source_versions_parent
ON x_source_versions(palimpsest_id, source_kind, observed_at);

CREATE INDEX idx_x_source_versions_source_identity
ON x_source_versions(parent_source_record_id, source_kind, source_entity_stable_id);

CREATE OR REPLACE FUNCTION suite_validate_x_source_version()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    parent_row RECORD;
BEGIN
    SELECT row_type_registry_id, source_lane_registry_id, palimpsest_id
    INTO parent_row
    FROM x
    WHERE source_record_id = NEW.parent_source_record_id
    ORDER BY source_version DESC
    LIMIT 1;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'X source-version detail has no matching x Child parent'
            USING ERRCODE = '23503';
    END IF;

    IF parent_row.row_type_registry_id <> NEW.row_type_registry_id
       OR parent_row.source_lane_registry_id <> NEW.source_lane_registry_id
       OR parent_row.palimpsest_id <> NEW.palimpsest_id THEN
        RAISE EXCEPTION 'X source-version detail disagrees with its Child/Father identity'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.source_kind = 'post'
       AND NEW.source_entity_stable_id <> NEW.parent_source_record_id THEN
        RAISE EXCEPTION 'X post version must use its status id as the stable identity'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION suite_x_source_versions_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'X source versions are append-only; % is forbidden', TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_x_source_versions_validate
BEFORE INSERT ON x_source_versions
FOR EACH ROW EXECUTE FUNCTION suite_validate_x_source_version();

CREATE TRIGGER trg_x_source_versions_append_only
BEFORE UPDATE OR DELETE ON x_source_versions
FOR EACH ROW EXECUTE FUNCTION suite_x_source_versions_append_only();

COMMENT ON TABLE x_source_versions IS
'Append-only internal detail for exact X post/comment source versions. Each row inherits an existing x Child and palimpsest Father identity; it creates no product Father.';
