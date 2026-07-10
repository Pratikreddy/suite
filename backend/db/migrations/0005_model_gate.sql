-- Model Gate: immutable provider receipts plus append-only review transitions.
-- Only a currently accepted receipt may own an active Father projection.

CREATE TYPE model_gate_state AS ENUM (
    'candidate', 'accepted', 'rejected', 'duplicate',
    'semantic_duplicate', 'stale', 'failed'
);
CREATE TYPE model_gate_duplicate_class AS ENUM (
    'none', 'same_source_packet', 'same_output_hash',
    'semantic_duplicate', 'source_duplicate', 'stale_against_source'
);
CREATE TYPE model_gate_trust_state AS ENUM (
    'untrusted', 'candidate', 'reviewed', 'accepted',
    'rejected', 'duplicate', 'stale', 'failed'
);

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, row_type, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    '02495b57-e195-5a63-81c6-199e1e5c95fe',
    'row_type', 'model_gate_receipts', 'model_output_receipt', 'model_receipt_id',
    '15a6c7c2-8aec-5e85-ab27-70dcc7335e02', 'many', 'public_safe',
    'Immutable bounded model-call receipt and output candidate.',
    '{"accepted_only_father":true,"append_only":true,"provider_total_tokens_authoritative":true,"raw_child_admin_only":true}'
);

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, source_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    'feffc5d1-e711-5e0e-b296-6e9161ffec6c',
    'source_lane', 'model_gate_receipts', 'model_provider', 'model_receipt_id',
    'd8848dec-f0da-536d-86a1-d07e4fb74338', 'many', 'public_safe',
    'Explicitly authorized provider output over a bounded source packet.',
    '{"network_disabled_by_default":true,"openrouter_only_for_paid_calls":true,"requires_spend_and_wallet_gates":true}'
);

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, consumption_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    '756308b3-146d-5128-8752-1b9e3419e066',
    'consumption_lane', 'model_gate_receipts', 'model_gate_admin', 'model_receipt_id',
    '3df9325b-b171-5514-8986-0aebb4e793e4', 'many', 'private',
    'Explicit admin/review access to exact model receipts.',
    '{"child_detail_exception":true,"normal_product_reads":"palimpsest","redis_is_never_truth":true}'
);

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, row_type, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    '66d9a444-ba3d-5207-8262-36125e570b0d',
    'row_type', 'model_gate_reviews', 'model_review_transition', 'model_review_id',
    'b34aef04-f147-51c3-9396-e763dfaf43b3', 'many', 'public_safe',
    'One immutable review transition over a model receipt.',
    '{"append_only":true,"preserve_every_transition":true,"receipts_never_rewritten":true}'
);

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, source_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    'ee5dfd74-1e4b-5666-829a-21ab1176349b',
    'source_lane', 'model_gate_reviews', 'model_review_api', 'model_review_id',
    '31cfa8cf-2873-5fb6-8cc9-b45794ea1c9b', 'many', 'public_safe',
    'Authenticated human/system review transition.',
    '{"idempotency_required":true,"reviewer_and_reason_required":true}'
);

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, consumption_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES (
    '333f9e5f-e088-5fc1-acaf-fb57c64605d6',
    'consumption_lane', 'model_gate_reviews', 'model_gate_review_admin', 'model_review_id',
    '23ec8e7f-f703-501a-a303-327fc26e7809', 'many', 'private',
    'Explicit admin audit of the complete review history.',
    '{"child_detail_exception":true,"normal_product_reads":"palimpsest"}'
);

CREATE TABLE model_gate_receipts (
    model_receipt_id UUID PRIMARY KEY CHECK (
        model_receipt_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(model_receipt_id::text FROM 15 FOR 1) = '5'
    ),
    row_type_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    palimpsest_id UUID NOT NULL CHECK (
        palimpsest_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(palimpsest_id::text FROM 15 FOR 1) = '5'
    ),
    row_type TEXT NOT NULL DEFAULT 'model_output_receipt'
        CHECK (row_type = 'model_output_receipt'),
    source_lane_id TEXT NOT NULL DEFAULT 'model_provider'
        CHECK (source_lane_id = 'model_provider'),
    type_stable_id TEXT NOT NULL CHECK (btrim(type_stable_id) <> ''),
    source_system TEXT NOT NULL DEFAULT 'model_gate'
        CHECK (source_system = 'model_gate'),
    source_record_id TEXT NOT NULL CHECK (btrim(source_record_id) <> ''),
    source_version INTEGER NOT NULL CHECK (source_version > 0),
    privacy_level suite_privacy_level NOT NULL,
    event_at TIMESTAMPTZ NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    content_hash suite_sha256 NOT NULL,
    lineage suite_json_object NOT NULL,

    source_palimpsest_id UUID NOT NULL
        REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    input_row_type_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    input_source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    gate_kind TEXT NOT NULL CHECK (gate_kind ~ '^[a-z][a-z0-9_.-]{1,79}$'),
    output_slot TEXT NOT NULL CHECK (
        output_slot ~ '^[a-z][a-z0-9._:/-]{1,159}$'
    ),
    source_packet_ref TEXT NOT NULL CHECK (
        btrim(source_packet_ref) <> ''
        AND source_packet_ref !~ '^(\/|~|file:)'
        AND source_packet_ref !~ '(^|\/)\.\.(\/|$)'
        AND position(chr(92) IN source_packet_ref) = 0
    ),
    source_packet suite_json_object NOT NULL,
    source_packet_bytes INTEGER NOT NULL CHECK (
        source_packet_bytes BETWEEN 2 AND 65536
    ),
    source_packet_hash suite_sha256 NOT NULL,

    provider TEXT NOT NULL CHECK (provider ~ '^[a-z][a-z0-9_.-]{1,79}$'),
    provider_request_id TEXT NOT NULL CHECK (btrim(provider_request_id) <> ''),
    model_id TEXT NOT NULL CHECK (
        model_id ~ '^[A-Za-z0-9._-]+\/[A-Za-z0-9][A-Za-z0-9._:/-]{1,199}$'
    ),
    provider_policy_version TEXT NOT NULL CHECK (btrim(provider_policy_version) <> ''),
    prompt_version TEXT NOT NULL CHECK (btrim(prompt_version) <> ''),
    prompt_hash suite_sha256 NOT NULL,
    output_schema_id TEXT NOT NULL CHECK (btrim(output_schema_id) <> ''),
    output_schema_version INTEGER NOT NULL CHECK (output_schema_version > 0),
    output_schema suite_json_object NOT NULL,
    output_schema_hash suite_sha256 NOT NULL,

    request_idempotency_key TEXT NOT NULL UNIQUE CHECK (
        request_idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    request_hash suite_sha256 NOT NULL,
    expected_max_cost_usd NUMERIC(18, 8) NOT NULL DEFAULT 0
        CHECK (expected_max_cost_usd >= 0),
    request_metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    raw_output_ref TEXT NOT NULL CHECK (
        btrim(raw_output_ref) <> ''
        AND raw_output_ref !~ '^(\/|~|file:)'
        AND raw_output_ref !~ '(^|\/)\.\.(\/|$)'
        AND position(chr(92) IN raw_output_ref) = 0
    ),
    raw_output suite_json_object NOT NULL,
    normalized_output_ref TEXT,
    normalized_output JSONB,
    output_id UUID CHECK (
        output_id IS NULL OR (
            output_id <> '00000000-0000-0000-0000-000000000000'::uuid
            AND substring(output_id::text FROM 15 FOR 1) = '5'
        )
    ),
    output_hash suite_sha256,
    output_version INTEGER CHECK (output_version IS NULL OR output_version > 0),

    tokens_input BIGINT NOT NULL DEFAULT 0 CHECK (tokens_input >= 0),
    tokens_output BIGINT NOT NULL DEFAULT 0 CHECK (tokens_output >= 0),
    tokens_total BIGINT NOT NULL DEFAULT 0 CHECK (tokens_total >= 0),
    token_details suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    cost_usd NUMERIC(18, 8) NOT NULL DEFAULT 0 CHECK (cost_usd >= 0),
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,

    initial_state model_gate_state NOT NULL CHECK (
        initial_state IN ('candidate', 'duplicate', 'failed')
    ),
    duplicate_class model_gate_duplicate_class NOT NULL DEFAULT 'none',
    duplicate_of_receipt_id UUID
        REFERENCES model_gate_receipts(model_receipt_id) ON DELETE RESTRICT,
    trust_state model_gate_trust_state NOT NULL,
    failure_class TEXT NOT NULL DEFAULT '',
    failure_reason TEXT NOT NULL DEFAULT '',
    spend_authorization_ref TEXT NOT NULL DEFAULT '',
    wallet_check_ref TEXT NOT NULL DEFAULT '',
    supersedes_model_receipt_id UUID
        REFERENCES model_gate_receipts(model_receipt_id) ON DELETE RESTRICT,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),

    CONSTRAINT ux_model_gate_attempt UNIQUE (
        source_palimpsest_id, gate_kind, output_slot, source_version
    ),
    CONSTRAINT model_gate_receipt_time CHECK (
        captured_at >= event_at
        AND completed_at >= started_at
        AND captured_at >= completed_at
    ),
    CONSTRAINT model_gate_receipt_version_shape CHECK (
        (source_version = 1 AND supersedes_model_receipt_id IS NULL)
        OR (source_version > 1 AND supersedes_model_receipt_id IS NOT NULL)
    ),
    CONSTRAINT model_gate_receipt_state_shape CHECK (
        (
            initial_state = 'candidate'
            AND output_id IS NOT NULL AND output_hash IS NOT NULL
            AND output_version IS NOT NULL AND normalized_output_ref IS NOT NULL
            AND normalized_output IS NOT NULL
            AND duplicate_class = 'none' AND duplicate_of_receipt_id IS NULL
            AND trust_state = 'candidate'
            AND failure_class = '' AND failure_reason = ''
        ) OR (
            initial_state = 'duplicate'
            AND output_id IS NOT NULL AND output_hash IS NOT NULL
            AND output_version IS NOT NULL AND normalized_output_ref IS NOT NULL
            AND normalized_output IS NOT NULL
            AND duplicate_class IN (
                'same_source_packet', 'same_output_hash', 'source_duplicate'
            )
            AND duplicate_of_receipt_id IS NOT NULL
            AND trust_state = 'duplicate'
            AND failure_class = '' AND failure_reason = ''
        ) OR (
            initial_state = 'failed'
            AND output_id IS NULL AND output_version IS NULL
            AND duplicate_class = 'none' AND duplicate_of_receipt_id IS NULL
            AND trust_state = 'failed'
            AND btrim(failure_class) <> '' AND btrim(failure_reason) <> ''
        )
    )
);

CREATE INDEX ix_model_gate_source_slot
    ON model_gate_receipts(source_palimpsest_id, gate_kind, output_slot, source_version DESC);
CREATE INDEX ix_model_gate_output_hash
    ON model_gate_receipts(source_palimpsest_id, gate_kind, output_slot, output_hash);
CREATE INDEX ix_model_gate_packet_prompt
    ON model_gate_receipts(source_packet_hash, prompt_hash, provider, model_id);
CREATE INDEX ix_model_gate_state ON model_gate_receipts(initial_state, provider, model_id);
CREATE INDEX ix_model_gate_source_packet_gin ON model_gate_receipts USING GIN(source_packet);
CREATE INDEX ix_model_gate_normalized_gin ON model_gate_receipts USING GIN(normalized_output);
CREATE INDEX ix_model_gate_metadata_gin ON model_gate_receipts USING GIN(metadata);

CREATE TABLE model_gate_reviews (
    model_review_id UUID PRIMARY KEY CHECK (
        model_review_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(model_review_id::text FROM 15 FOR 1) = '5'
    ),
    registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    model_receipt_id UUID NOT NULL
        REFERENCES model_gate_receipts(model_receipt_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK (version > 0),
    review_idempotency_key TEXT NOT NULL UNIQUE CHECK (
        review_idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    request_hash suite_sha256 NOT NULL,
    from_state model_gate_state NOT NULL,
    to_state model_gate_state NOT NULL CHECK (
        to_state IN ('accepted', 'rejected', 'semantic_duplicate', 'stale')
    ),
    reviewer TEXT NOT NULL CHECK (
        reviewer ~ '^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,159}$'
    ),
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    trust_state model_gate_trust_state NOT NULL,
    privacy_level suite_privacy_level NOT NULL,
    duplicate_of_receipt_id UUID
        REFERENCES model_gate_receipts(model_receipt_id) ON DELETE RESTRICT,
    observed_source_packet_hash suite_sha256,
    observed_source_packet_ref TEXT,
    reviewed_at TIMESTAMPTZ NOT NULL,
    supersedes_model_review_id UUID
        REFERENCES model_gate_reviews(model_review_id) ON DELETE RESTRICT,
    review_hash suite_sha256 NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_model_gate_review_version UNIQUE(model_receipt_id, version),
    CONSTRAINT model_gate_review_version_shape CHECK (
        (version = 1 AND supersedes_model_review_id IS NULL)
        OR (version > 1 AND supersedes_model_review_id IS NOT NULL)
    ),
    CONSTRAINT model_gate_review_transition_shape CHECK (
        (to_state = 'accepted' AND trust_state = 'accepted' AND duplicate_of_receipt_id IS NULL)
        OR (to_state = 'rejected' AND trust_state = 'rejected')
        OR (
            to_state = 'semantic_duplicate' AND trust_state = 'reviewed'
            AND duplicate_of_receipt_id IS NOT NULL
        )
        OR (
            to_state = 'stale' AND trust_state = 'stale'
            AND observed_source_packet_hash IS NOT NULL
            AND btrim(observed_source_packet_ref) <> ''
        )
    )
);

CREATE INDEX ix_model_gate_review_current
    ON model_gate_reviews(model_receipt_id, version DESC);
CREATE INDEX ix_model_gate_review_state
    ON model_gate_reviews(to_state, reviewed_at DESC);
CREATE INDEX ix_model_gate_review_metadata_gin ON model_gate_reviews USING GIN(metadata);

CREATE FUNCTION suite_validate_model_gate_receipt()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    source_father palimpsest%ROWTYPE;
    prior model_gate_receipts%ROWTYPE;
    duplicate_receipt model_gate_receipts%ROWTYPE;
BEGIN
    SELECT * INTO source_father
    FROM palimpsest
    WHERE palimpsest_id = NEW.source_palimpsest_id;
    IF NOT FOUND
       OR source_father.row_type_registry_id <> NEW.input_row_type_registry_id
       OR source_father.source_lane_registry_id <> NEW.input_source_lane_registry_id THEN
        RAISE EXCEPTION 'model receipt source Father identity is missing or inconsistent'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.privacy_level > source_father.privacy_level THEN
        RAISE EXCEPTION 'model receipt privacy is broader than its source Father'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.event_at <> source_father.event_at THEN
        RAISE EXCEPTION 'model receipt event_at must inherit the source Father event time'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.source_version > 1 THEN
        SELECT * INTO prior
        FROM model_gate_receipts
        WHERE model_receipt_id = NEW.supersedes_model_receipt_id;
        IF NOT FOUND
           OR prior.source_palimpsest_id <> NEW.source_palimpsest_id
           OR prior.gate_kind <> NEW.gate_kind
           OR prior.output_slot <> NEW.output_slot
           OR prior.source_version <> NEW.source_version - 1
           OR prior.type_stable_id <> NEW.type_stable_id
           OR prior.palimpsest_id <> NEW.palimpsest_id THEN
            RAISE EXCEPTION 'model receipt must supersede the immediately prior slot attempt'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF NEW.duplicate_of_receipt_id IS NOT NULL THEN
        SELECT * INTO duplicate_receipt
        FROM model_gate_receipts
        WHERE model_receipt_id = NEW.duplicate_of_receipt_id;
        IF NOT FOUND
           OR duplicate_receipt.source_palimpsest_id <> NEW.source_palimpsest_id
           OR duplicate_receipt.gate_kind <> NEW.gate_kind
           OR duplicate_receipt.output_slot <> NEW.output_slot
           OR duplicate_receipt.output_hash IS DISTINCT FROM NEW.output_hash THEN
            RAISE EXCEPTION 'model duplicate_of receipt does not match exact output slot/hash'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.duplicate_class = 'same_source_packet'
           AND duplicate_receipt.source_packet_hash <> NEW.source_packet_hash THEN
            RAISE EXCEPTION 'same_source_packet duplicate must share packet hash'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_model_gate_receipt_typed_identity
BEFORE INSERT ON model_gate_receipts
FOR EACH ROW EXECUTE FUNCTION suite_validate_typed_child_identity();

CREATE TRIGGER trg_model_gate_receipt_validate
BEFORE INSERT ON model_gate_receipts
FOR EACH ROW EXECUTE FUNCTION suite_validate_model_gate_receipt();

CREATE TRIGGER trg_model_gate_receipt_append_only
BEFORE UPDATE OR DELETE ON model_gate_receipts
FOR EACH ROW EXECUTE FUNCTION suite_reject_typed_child_mutation();

CREATE FUNCTION suite_model_gate_current_state(receipt_id UUID)
RETURNS model_gate_state
LANGUAGE SQL
STABLE
AS $$
    SELECT COALESCE(
        (
            SELECT review.to_state
            FROM model_gate_reviews AS review
            WHERE review.model_receipt_id = receipt_id
            ORDER BY review.version DESC
            LIMIT 1
        ),
        (
            SELECT receipt.initial_state
            FROM model_gate_receipts AS receipt
            WHERE receipt.model_receipt_id = receipt_id
        )
    );
$$;

CREATE FUNCTION suite_validate_model_gate_review()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    receipt model_gate_receipts%ROWTYPE;
    prior model_gate_reviews%ROWTYPE;
    duplicate_receipt model_gate_receipts%ROWTYPE;
    current_state model_gate_state;
    output_father palimpsest%ROWTYPE;
    projected_child_id TEXT;
BEGIN
    IF NEW.registry_id <> '66d9a444-ba3d-5207-8262-36125e570b0d'::uuid
       OR NEW.source_lane_registry_id <> 'ee5dfd74-1e4b-5666-829a-21ab1176349b'::uuid THEN
        RAISE EXCEPTION 'model review Mother identity is invalid'
            USING ERRCODE = '23514';
    END IF;
    SELECT * INTO receipt
    FROM model_gate_receipts
    WHERE model_receipt_id = NEW.model_receipt_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'model receipt for review is missing' USING ERRCODE = '23503';
    END IF;
    IF NEW.privacy_level <> receipt.privacy_level THEN
        RAISE EXCEPTION 'model review privacy must exactly inherit its receipt'
            USING ERRCODE = '23514';
    END IF;
    current_state := suite_model_gate_current_state(NEW.model_receipt_id);
    IF NEW.from_state <> current_state THEN
        RAISE EXCEPTION 'model review from_state % is stale; current state is %',
            NEW.from_state, current_state USING ERRCODE = '23514';
    END IF;

    IF NEW.version > 1 THEN
        SELECT * INTO prior
        FROM model_gate_reviews
        WHERE model_review_id = NEW.supersedes_model_review_id;
        IF NOT FOUND
           OR prior.model_receipt_id <> NEW.model_receipt_id
           OR prior.version <> NEW.version - 1 THEN
            RAISE EXCEPTION 'model review must supersede the immediately prior transition'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF NOT (
        (current_state = 'candidate' AND NEW.to_state IN (
            'accepted', 'rejected', 'semantic_duplicate', 'stale'
        ))
        OR (current_state = 'semantic_duplicate' AND NEW.to_state IN (
            'accepted', 'rejected', 'stale'
        ))
        OR (current_state = 'accepted' AND NEW.to_state = 'stale')
    ) THEN
        RAISE EXCEPTION 'invalid model review transition % -> %', current_state, NEW.to_state
            USING ERRCODE = '23514';
    END IF;
    IF NEW.to_state = 'accepted' AND receipt.initial_state <> 'candidate' THEN
        RAISE EXCEPTION 'only a candidate receipt can be accepted' USING ERRCODE = '23514';
    END IF;
    IF NEW.to_state = 'stale'
       AND NEW.observed_source_packet_hash = receipt.source_packet_hash THEN
        RAISE EXCEPTION 'stale transition requires a changed source packet hash'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.to_state = 'semantic_duplicate' THEN
        SELECT * INTO duplicate_receipt
        FROM model_gate_receipts
        WHERE model_receipt_id = NEW.duplicate_of_receipt_id;
        IF NOT FOUND
           OR duplicate_receipt.model_receipt_id = receipt.model_receipt_id
           OR duplicate_receipt.source_palimpsest_id <> receipt.source_palimpsest_id
           OR duplicate_receipt.gate_kind <> receipt.gate_kind
           OR duplicate_receipt.output_slot <> receipt.output_slot THEN
            RAISE EXCEPTION 'semantic duplicate reference must be another receipt in the same slot'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    SELECT * INTO output_father
    FROM palimpsest
    WHERE palimpsest_id = receipt.palimpsest_id;
    IF output_father.palimpsest_id IS NOT NULL THEN
        projected_child_id := output_father.metadata #>> '{_suite_projection,child_id}';
    END IF;
    IF NEW.to_state = 'accepted' THEN
        IF output_father.palimpsest_id IS NULL
           OR output_father.state <> 'active'
           OR projected_child_id <> receipt.model_receipt_id::text THEN
            RAISE EXCEPTION 'accepted review requires the exact active receipt Father projection'
                USING ERRCODE = '23514';
        END IF;
    ELSIF output_father.palimpsest_id IS NOT NULL
          AND output_father.state = 'active'
          AND projected_child_id = receipt.model_receipt_id::text THEN
        RAISE EXCEPTION 'non-accepted review cannot leave this receipt active in Father'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_model_gate_review_validate
BEFORE INSERT ON model_gate_reviews
FOR EACH ROW EXECUTE FUNCTION suite_validate_model_gate_review();

CREATE FUNCTION suite_model_gate_review_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'model review transitions are append-only; insert a new version instead of %',
        TG_OP USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_model_gate_review_append_only
BEFORE UPDATE OR DELETE ON model_gate_reviews
FOR EACH ROW EXECUTE FUNCTION suite_model_gate_review_append_only();

CREATE VIEW model_gate_current_state AS
SELECT
    receipt.model_receipt_id,
    receipt.source_palimpsest_id,
    receipt.palimpsest_id,
    receipt.gate_kind,
    receipt.output_slot,
    receipt.source_version AS attempt_version,
    receipt.initial_state,
    COALESCE(review.to_state, receipt.initial_state) AS current_state,
    COALESCE(review.trust_state, receipt.trust_state) AS current_trust_state,
    receipt.duplicate_class,
    receipt.duplicate_of_receipt_id,
    receipt.provider,
    receipt.model_id,
    receipt.source_packet_hash,
    receipt.output_hash,
    receipt.output_version,
    receipt.privacy_level,
    review.model_review_id AS latest_review_id,
    review.version AS latest_review_version,
    review.reviewer AS latest_reviewer,
    review.reason AS latest_reason,
    COALESCE(review.reviewed_at, receipt.completed_at) AS state_changed_at
FROM model_gate_receipts AS receipt
LEFT JOIN LATERAL (
    SELECT transition.*
    FROM model_gate_reviews AS transition
    WHERE transition.model_receipt_id = receipt.model_receipt_id
    ORDER BY transition.version DESC
    LIMIT 1
) AS review ON TRUE;

CREATE FUNCTION suite_enforce_model_gate_father_acceptance()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    receipt model_gate_receipts%ROWTYPE;
    current_state model_gate_state;
    projected_child_id TEXT;
    expected_summary JSONB;
    expected_annotation JSONB;
    expected_links JSONB;
    expected_trust TEXT;
BEGIN
    IF NEW.row_type_registry_id <> '02495b57-e195-5a63-81c6-199e1e5c95fe'::uuid THEN
        RETURN NEW;
    END IF;
    projected_child_id := NEW.metadata #>> '{_suite_projection,child_id}';
    IF projected_child_id IS NULL THEN
        RAISE EXCEPTION 'model-output Father lacks exact projection child identity'
            USING ERRCODE = '23514';
    END IF;
    SELECT * INTO receipt
    FROM model_gate_receipts
    WHERE model_receipt_id = projected_child_id::uuid;
    IF NOT FOUND
       OR receipt.palimpsest_id <> NEW.palimpsest_id
       OR receipt.row_type_registry_id <> NEW.row_type_registry_id
       OR receipt.source_lane_registry_id <> NEW.source_lane_registry_id THEN
        RAISE EXCEPTION 'model-output Father does not match its immutable receipt'
            USING ERRCODE = '23514';
    END IF;
    expected_trust := CASE WHEN NEW.state = 'active' THEN 'accepted' ELSE 'stale' END;
    expected_summary := jsonb_build_object(
        'receipt_id', receipt.model_receipt_id::text,
        'output_id', receipt.output_id::text,
        'source_palimpsest_id', receipt.source_palimpsest_id::text,
        'source_packet_hash', receipt.source_packet_hash::text,
        'provider', receipt.provider,
        'provider_request_id', receipt.provider_request_id,
        'model_id', receipt.model_id,
        'prompt_version', receipt.prompt_version,
        'prompt_hash', receipt.prompt_hash::text,
        'output_schema_id', receipt.output_schema_id,
        'output_schema_version', receipt.output_schema_version,
        'output_hash', receipt.output_hash::text,
        'output_version', receipt.output_version,
        'tokens_total', receipt.tokens_total,
        'cost_usd', receipt.cost_usd::text,
        'latency_ms', receipt.latency_ms,
        'trust_state', expected_trust
    );
    expected_annotation := jsonb_build_object(
        'model_gate', jsonb_build_object(
            'current_receipt_id', receipt.model_receipt_id::text,
            'accepted_output_id', receipt.output_id::text,
            'trust_state', expected_trust
        )
    );
    expected_links := jsonb_build_array(
        jsonb_build_object(
            'kind', 'source_father',
            'palimpsest_id', receipt.source_palimpsest_id::text
        ),
        jsonb_build_object(
            'kind', 'model_receipt',
            'model_receipt_id', receipt.model_receipt_id::text
        )
    );
    IF receipt.normalized_output IS NULL
       OR NEW.title <> receipt.normalized_output ->> 'title'
       OR NEW.summary <> receipt.normalized_output ->> 'summary'
       OR NEW.body_text <> receipt.normalized_output ->> 'summary'
       OR NEW.source_uri IS NOT NULL
       OR (NEW.metadata::jsonb - '_suite_projection') <>
            jsonb_build_object('model_gate_summary', expected_summary)
       OR NEW.annotation::jsonb <> expected_annotation
       OR NEW.links::jsonb <> expected_links
       OR NEW.tags <> ARRAY['model-gate', receipt.gate_kind]::text[] THEN
        RAISE EXCEPTION 'model-output Father may contain only the accepted summary and receipt provenance'
            USING ERRCODE = '23514';
    END IF;
    current_state := suite_model_gate_current_state(receipt.model_receipt_id);
    IF NEW.state = 'active' AND current_state <> 'accepted' THEN
        RAISE EXCEPTION 'active model-output Father requires an accepted receipt; current state is %',
            current_state USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE CONSTRAINT TRIGGER trg_model_gate_father_acceptance
AFTER INSERT OR UPDATE ON palimpsest
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION suite_enforce_model_gate_father_acceptance();
