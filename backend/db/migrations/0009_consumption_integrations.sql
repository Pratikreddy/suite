-- Deterministic Father-only consumption exports for Obsidian and pratikr.com.
-- Generated files are disposable read models; PostgreSQL/Palimpsest remains truth.

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, consumption_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES
(
    '8c5be089-835c-50e8-b872-1a7528cd423c',
    'consumption_lane', 'palimpsest', 'obsidian', 'palimpsest_id',
    'e5466ef5-18a7-5c8c-a89e-450eaf491635', 'many', 'private',
    'Disposable generated Obsidian view over active Father rows and current Father relationships.',
    '{"reads":["palimpsest","suite_current_relationship_edges"],"father_only":true,"generated":true,"source_of_truth":false,"user_authored_area_overwrite_forbidden":true}'::jsonb
),
(
    'db8f3759-a82e-5069-b2a1-8e47c5d8fc2d',
    'consumption_lane', 'palimpsest', 'pratikr_public_export', 'palimpsest_id',
    'bd2d916d-f2b4-5ab3-a566-bf5379e9a6e9', 'many', 'public_safe',
    'Approved public bundle generated only from active, accepted, public-safe Father rows.',
    '{"reads":["palimpsest"],"father_only":true,"generated":true,"source_of_truth":false,"raw_child_export_forbidden":true,"public_approval_required":true,"accepted_trust_only":true}'::jsonb
);

CREATE TYPE suite_consumption_export_status AS ENUM ('succeeded', 'failed');

CREATE TABLE consumption_export_receipts (
    export_id UUID PRIMARY KEY CHECK (
        export_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(export_id::text FROM 15 FOR 1) = '5'
    ),
    lane TEXT NOT NULL CHECK (lane IN ('obsidian', 'pratikr_public_export')),
    consumption_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL CHECK (
        idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    request_hash suite_sha256 NOT NULL,
    configuration_fingerprint suite_sha256 NOT NULL,
    source_father_generation BIGINT NOT NULL CHECK (source_father_generation > 0),
    source_watermark TIMESTAMPTZ,
    status suite_consumption_export_status NOT NULL,
    schema_version TEXT NOT NULL CHECK (
        schema_version ~ '^[a-z][a-z0-9._-]{2,79}$'
    ),
    target_label TEXT NOT NULL CHECK (
        target_label ~ '^[a-z][a-z0-9._-]{2,79}$'
    ),
    manifest_hash suite_sha256,
    record_count INTEGER NOT NULL DEFAULT 0 CHECK (record_count >= 0),
    attachment_count INTEGER NOT NULL DEFAULT 0 CHECK (attachment_count >= 0),
    byte_count BIGINT NOT NULL DEFAULT 0 CHECK (byte_count >= 0),
    failure_code TEXT NOT NULL DEFAULT '',
    failure_detail TEXT NOT NULL DEFAULT '',
    manifest suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_consumption_export_idempotency UNIQUE (lane, idempotency_key),
    CONSTRAINT consumption_export_time CHECK (completed_at >= started_at),
    CONSTRAINT consumption_export_lane_registry CHECK (
        (lane = 'obsidian' AND consumption_lane_registry_id =
            '8c5be089-835c-50e8-b872-1a7528cd423c'::uuid)
        OR
        (lane = 'pratikr_public_export' AND consumption_lane_registry_id =
            'db8f3759-a82e-5069-b2a1-8e47c5d8fc2d'::uuid)
    ),
    CONSTRAINT consumption_export_result_shape CHECK (
        (
            status = 'succeeded'
            AND manifest_hash IS NOT NULL
            AND manifest <> '{}'::jsonb
            AND failure_code = ''
            AND failure_detail = ''
        ) OR (
            status = 'failed'
            AND manifest_hash IS NULL
            AND manifest = '{}'::jsonb
            AND record_count = 0
            AND attachment_count = 0
            AND byte_count = 0
            AND btrim(failure_code) <> ''
            AND btrim(failure_detail) <> ''
        )
    )
);

CREATE TABLE consumption_export_items (
    export_id UUID NOT NULL
        REFERENCES consumption_export_receipts(export_id) ON DELETE RESTRICT,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    palimpsest_id UUID REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    item_kind TEXT NOT NULL CHECK (
        item_kind IN ('father_note', 'relationship_index', 'base_view',
                      'approved_attachment', 'public_record', 'manifest')
    ),
    relative_path TEXT NOT NULL CHECK (
        btrim(relative_path) <> ''
        AND relative_path !~ '^(\/|~|file:)'
        AND relative_path !~ '(^|\/)\.\.(\/|$)'
        AND position(chr(92) IN relative_path) = 0
    ),
    content_hash suite_sha256 NOT NULL,
    byte_count BIGINT NOT NULL CHECK (byte_count >= 0),
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (export_id, ordinal),
    CONSTRAINT ux_consumption_export_path UNIQUE (export_id, relative_path),
    CONSTRAINT consumption_export_item_father_shape CHECK (
        (item_kind IN ('father_note', 'approved_attachment', 'public_record')
            AND palimpsest_id IS NOT NULL)
        OR
        (item_kind IN ('relationship_index', 'base_view', 'manifest')
            AND palimpsest_id IS NULL)
    )
);

CREATE TABLE consumption_export_checkpoints (
    lane TEXT PRIMARY KEY CHECK (lane IN ('obsidian', 'pratikr_public_export')),
    consumption_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    generation BIGINT NOT NULL DEFAULT 0 CHECK (generation >= 0),
    last_export_id UUID
        REFERENCES consumption_export_receipts(export_id) ON DELETE RESTRICT,
    configuration_fingerprint suite_sha256 NOT NULL,
    source_father_generation BIGINT NOT NULL CHECK (source_father_generation > 0),
    source_watermark TIMESTAMPTZ,
    manifest_hash suite_sha256,
    record_count INTEGER NOT NULL DEFAULT 0 CHECK (record_count >= 0),
    attachment_count INTEGER NOT NULL DEFAULT 0 CHECK (attachment_count >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT consumption_checkpoint_shape CHECK (
        (generation = 0 AND last_export_id IS NULL AND manifest_hash IS NULL)
        OR (generation > 0 AND last_export_id IS NOT NULL AND manifest_hash IS NOT NULL)
    ),
    CONSTRAINT consumption_checkpoint_lane_registry CHECK (
        (lane = 'obsidian' AND consumption_lane_registry_id =
            '8c5be089-835c-50e8-b872-1a7528cd423c'::uuid)
        OR
        (lane = 'pratikr_public_export' AND consumption_lane_registry_id =
            'db8f3759-a82e-5069-b2a1-8e47c5d8fc2d'::uuid)
    )
);

CREATE INDEX ix_consumption_receipts_lane_time
    ON consumption_export_receipts(lane, completed_at DESC, export_id);
CREATE INDEX ix_consumption_items_father
    ON consumption_export_items(palimpsest_id, export_id)
    WHERE palimpsest_id IS NOT NULL;

CREATE FUNCTION suite_consumption_receipt_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is append-only; % is forbidden', TG_TABLE_NAME, TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_consumption_export_receipts_append_only
BEFORE UPDATE OR DELETE ON consumption_export_receipts
FOR EACH ROW EXECUTE FUNCTION suite_consumption_receipt_append_only();

CREATE TRIGGER trg_consumption_export_items_append_only
BEFORE UPDATE OR DELETE ON consumption_export_items
FOR EACH ROW EXECUTE FUNCTION suite_consumption_receipt_append_only();
