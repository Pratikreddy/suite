-- PostgreSQL-only collector foundation and exact typed source/detail Child tables.
-- This is a clean replacement contract; legacy SQLite/file collectors are not invoked here.

CREATE TYPE suite_collector_status AS ENUM (
    'unconfigured',
    'configured',
    'running',
    'empty',
    'success',
    'failure'
);

CREATE TABLE collector_sources (
    collector_source_id UUID PRIMARY KEY CHECK (
        collector_source_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(collector_source_id::text FROM 15 FOR 1) = '5'
    ),
    lane TEXT NOT NULL CHECK (
        lane IN (
            'x', 'meetings', 'media', 'finances', 'gmail', 'communications',
            'switchboard', 'notes', 'articles', 'maps', 'charts', 'youtube',
            'webs', 'aichats'
        )
    ),
    source_lane_registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    provider TEXT NOT NULL CHECK (provider ~ '^[a-z][a-z0-9_.-]*$'),
    configuration_key TEXT NOT NULL CHECK (
        configuration_key ~ '^[a-z0-9][a-z0-9._:-]{1,159}$'
    ),
    configuration_fingerprint suite_sha256 NOT NULL,
    status suite_collector_status NOT NULL,
    last_error_code TEXT NOT NULL DEFAULT '',
    last_error_detail TEXT NOT NULL DEFAULT '',
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    configured_at TIMESTAMPTZ,
    last_started_at TIMESTAMPTZ,
    last_finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_collector_source UNIQUE (lane, provider, configuration_key),
    CONSTRAINT collector_source_status_shape CHECK (
        (status = 'unconfigured' AND configured_at IS NULL)
        OR status <> 'unconfigured'
    )
);

CREATE TRIGGER trg_collector_sources_updated_at
BEFORE UPDATE ON collector_sources
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE TABLE collector_runs (
    collector_run_id UUID PRIMARY KEY CHECK (
        collector_run_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(collector_run_id::text FROM 15 FOR 1) = '5'
    ),
    collector_source_id UUID NOT NULL
        REFERENCES collector_sources(collector_source_id) ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL CHECK (
        idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{7,199}$'
    ),
    status suite_collector_status NOT NULL,
    cursor_before suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    cursor_after suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    records_seen INTEGER NOT NULL DEFAULT 0 CHECK (records_seen >= 0),
    records_inserted INTEGER NOT NULL DEFAULT 0 CHECK (records_inserted >= 0),
    records_unchanged INTEGER NOT NULL DEFAULT 0 CHECK (records_unchanged >= 0),
    records_tombstoned INTEGER NOT NULL DEFAULT 0 CHECK (records_tombstoned >= 0),
    input_hash suite_sha256 NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    error_detail TEXT NOT NULL DEFAULT '',
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_collector_run_idempotency UNIQUE (collector_source_id, idempotency_key),
    CONSTRAINT collector_run_time_shape CHECK (finished_at >= started_at),
    CONSTRAINT collector_run_result_shape CHECK (
        (status = 'failure' AND error_code <> '' AND error_detail <> '')
        OR (status <> 'failure' AND error_code = '' AND error_detail = '')
    )
);

CREATE FUNCTION suite_collector_run_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'collector run receipts are append-only; % is forbidden', TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_collector_runs_append_only
BEFORE UPDATE OR DELETE ON collector_runs
FOR EACH ROW EXECUTE FUNCTION suite_collector_run_append_only();

CREATE TABLE collector_checkpoints (
    collector_source_id UUID PRIMARY KEY
        REFERENCES collector_sources(collector_source_id) ON DELETE RESTRICT,
    cursor suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    generation BIGINT NOT NULL DEFAULT 0 CHECK (generation >= 0),
    last_successful_run_id UUID
        REFERENCES collector_runs(collector_run_id) ON DELETE RESTRICT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX ix_collector_runs_source_time
    ON collector_runs (collector_source_id, started_at DESC, collector_run_id);
CREATE INDEX ix_collector_sources_status
    ON collector_sources (status, lane, provider);

-- One migration-only helper creates the Mother row/source/consumption identities.
CREATE FUNCTION suite_register_collector_lane(
    p_table TEXT,
    p_row_type TEXT,
    p_source_lane TEXT,
    p_id_column TEXT,
    p_privacy suite_privacy_level,
    p_row_registry UUID,
    p_row_namespace UUID,
    p_source_registry UUID,
    p_source_namespace UUID,
    p_consumption_registry UUID,
    p_consumption_namespace UUID
)
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO suite_data_registry(
        registry_id, registry_level, child_table, row_type, data_id_column,
        identity_namespace, privacy_default, description, rules
    ) VALUES (
        p_row_registry, 'row_type', p_table, p_row_type, p_id_column,
        p_row_namespace, p_privacy,
        'Immutable typed source versions for collector lane ' || p_table || '.',
        jsonb_build_object(
            'durable_source', 'postgresql.' || p_table,
            'append_only', true,
            'original_payload_preserved', true
        )
    );
    INSERT INTO suite_data_registry(
        registry_id, registry_level, child_table, source_lane_id, data_id_column,
        identity_namespace, privacy_default, description, rules
    ) VALUES (
        p_source_registry, 'source_lane', p_table, p_source_lane, p_id_column,
        p_source_namespace, p_privacy,
        'PostgreSQL checkpointed collector source for ' || p_table || '.',
        jsonb_build_object(
            'checkpoint_store', 'postgresql.collector_checkpoints',
            'file_cursor_forbidden', true,
            'sqlite_forbidden', true
        )
    );
    INSERT INTO suite_data_registry(
        registry_id, registry_level, child_table, consumption_lane_id, data_id_column,
        identity_namespace, privacy_default, description, rules
    ) VALUES (
        p_consumption_registry, 'consumption_lane', p_table, 'palimpsest_product', p_id_column,
        p_consumption_namespace, p_privacy,
        'Normal product reads use the Palimpsest Father projection.',
        '{"reads":"palimpsest","child_detail_exception":"explicit_admin_only"}'::jsonb
    );
END;
$$;

SELECT suite_register_collector_lane(
    'x', 'post', 'x_new', 'x_id', 'internal',
    'dae6a65d-ab12-57da-9d95-4c5dd7d60297', '8ea25979-a91a-570e-93a8-2ad71123e384',
    '1ed95c3a-d9da-5298-adf5-63e43781dea5', '7267dc4c-ded0-5718-b6fd-201546ca7170',
    '0de59233-4bd9-5282-88b6-efc1b7dd8520', '20a69052-cea2-5f43-992d-92bdb235f4e8'
);
SELECT suite_register_collector_lane(
    'meetings', 'meeting', 'desktop_new', 'meeting_id', 'private',
    'e15f2646-543f-5329-b4d7-5502c89426be', 'ef15fb9c-bb26-5985-ba82-d48d8e8a285a',
    '27ece2ab-9fc9-5fe4-affc-70674bc72ce4', '07c58d44-21a1-59c4-9bab-cc94a4bcf167',
    '5b48065a-c743-5ab4-801d-1e68229065b4', '05aede84-bd45-59d6-8a44-dca94319513f'
);
SELECT suite_register_collector_lane(
    'media', 'media', 'local_media', 'media_id', 'private',
    'e9dbe093-2792-5241-b94f-e13606673b3e', '210f536c-0c3c-5d55-bc0a-4698d7a54b95',
    'b0bdf5f3-0b17-5d01-b89f-5f3b709fd350', '5d055de4-be3f-5b89-b4f2-6144ebba3721',
    'ec856459-f8eb-5505-b225-1b1ea9ff0d9e', 'b418b91c-feaa-59aa-9c85-93094a06ae28'
);
SELECT suite_register_collector_lane(
    'finances', 'transaction', 'finance_new', 'finance_id', 'private',
    'bbcbd7ce-bc03-528f-b204-750c8f4ba480', '35714a43-6de0-5df3-bfe2-478f11bda68d',
    '1a686dbd-7346-5b44-aec7-cf21c55c9a1c', '495415bb-761c-578a-8339-c94793aad930',
    '32e33497-6471-579e-b2ea-22023347da5e', 'b72458be-3988-5a58-92fc-23fd52f3e427'
);
SELECT suite_register_collector_lane(
    'gmail', 'message', 'gmail_api', 'gmail_id', 'private',
    '6bed2761-0ca1-58b7-b1af-32d7885f4358', '613ea960-4136-5ded-9dd7-5cdc711c9ffb',
    'e3a027fc-bbe1-55ef-80ef-bed0d6a75584', 'e4aa421f-a8bd-5317-8a0c-223ac3f82a2e',
    '87bcb009-f575-5fa6-bf96-ea3fcd76c659', 'd73d6388-3458-5e3d-bdfe-e213289f362d'
);
SELECT suite_register_collector_lane(
    'communications', 'message', 'matrix', 'communication_id', 'private',
    '956d379f-c19a-5723-a8f8-34c7e0b6cf2a', 'b2f4ed59-d475-5499-ad6c-fc3680f9da8c',
    'de529aee-c292-57fe-9dd4-32b87ff99971', '0285b503-f5a9-58da-a491-883da18e584e',
    '2947989b-2db7-5863-b98b-5547456f5be1', '8283e089-16c8-57b3-8332-74116ca0692d'
);
SELECT suite_register_collector_lane(
    'switchboard', 'control_event', 'agentops_control', 'switchboard_id', 'internal',
    '4e5c7a14-bef0-5570-91ff-300be685276b', '60fa8d34-26ce-54ab-a832-364244674a63',
    'e55a0472-c908-597e-9cb5-69a27739e97e', '617f4383-dd4c-555a-bf9f-fda9348941a7',
    '6d76b489-7bb1-5486-a392-b2e96ad7292e', '8edcafd6-8272-574a-8eec-5170e5ec4bef'
);
SELECT suite_register_collector_lane(
    'notes', 'note', 'apple_notes', 'note_id', 'private',
    '75059c54-0610-56bb-aefb-3ff39f693131', '8a65e74b-19d6-5eef-8aac-9acf4e82df8b',
    'c8234bfb-9c31-5ef2-b053-70f5cc839913', '984ad79d-8639-5e00-890a-aaf930e67623',
    'cf8a4c75-7a8e-5cd3-9a4c-5e14ca487632', '9bedf4bd-a033-5a5c-855b-8ce91ce50ae8'
);
SELECT suite_register_collector_lane(
    'articles', 'article', 'article_intake', 'article_id', 'public_safe',
    '074b49bc-5e33-589c-b0e8-67447def5a09', 'b9d8800c-81ca-5a30-b93b-f7b85b54e0bc',
    '8cf7a657-ba32-541e-babe-dd1ce1a9196c', '77a78b05-6eed-56d0-af5c-6b177f8225f9',
    '7a2cc779-426b-5366-a255-fc70a7deefbc', 'b1d1136b-412e-5a8a-b23a-ed300b56c48a'
);
SELECT suite_register_collector_lane(
    'maps', 'map', 'map_intake', 'map_id', 'public_safe',
    'f80a0b7b-8fa1-5377-b8f2-3d9ba3e86c12', '1e7abdb1-b22a-551c-9415-3b01fbaaf8b2',
    '757266d3-4b5e-5d79-9d7d-e102cf411663', 'd7ceae69-7965-55cd-a8f8-4b124b1881f7',
    '374a0672-2a4c-5f63-b454-fc862b7498b3', 'b680a324-7ac1-561e-a0c5-93fabd6c6ef9'
);
SELECT suite_register_collector_lane(
    'charts', 'chart', 'chart_intake', 'chart_id', 'public_safe',
    'fc2a6645-3ca9-59de-bcf3-1d0c2009832f', 'f41170c1-10c9-5f38-8ea1-680c177392e1',
    '9d72c76c-2741-5dd0-9cd1-b093595651fd', '2312fc7a-a75a-5e63-af6c-40737b700500',
    '5b4c01a7-21b6-5a2f-b57d-7778deea3717', '2cdc07f9-a860-50cd-9ae9-c14c8a3ae75f'
);
SELECT suite_register_collector_lane(
    'youtube', 'video', 'youtube_new', 'youtube_id', 'internal',
    '5fa9b2c4-55b5-5542-9599-772e50e8d590', 'b365df80-bd04-51d9-97db-0a1ae79259bf',
    'd1207082-d741-5976-a069-92c15624d6db', 'be3f6d2d-f4ff-5677-b950-fd370a35a193',
    '5545095b-85e5-5a32-b1a1-78bac09205b6', 'c41896d1-4833-5e31-94a7-44db2d44f7e3'
);
SELECT suite_register_collector_lane(
    'webs', 'event', 'pratikr_web', 'web_id', 'private',
    '53668da0-333c-5537-9107-abed0dc30505', 'bf30c325-391a-523c-a8f6-eb5980fb9cad',
    '46705f40-0082-5248-a862-eb2af9627eb4', '56639ae3-21b6-5f2e-b473-37a6dde0b167',
    '47217dc1-cc75-5425-8e2f-5f25bde34f1f', '288ffe99-a6cb-5352-b6c8-c2bfd1ac3f9f'
);
SELECT suite_register_collector_lane(
    'aichats', 'message', 'new_sessions', 'aichat_id', 'private',
    '09af36fd-96d1-51d4-ba76-280cc30e851e', '52adf3be-da55-53ba-9e85-9757c4ef040a',
    'e5fb081a-4b3a-5ba6-83a3-654c8d76e51f', '6c4d45c0-edaf-5acb-8f7f-fd7ef11d1eef',
    'b9a6e7a8-dd00-52eb-b729-290ec2ae69d4', 'b62a5498-5b7e-5d25-ac3c-2ab40a4f9bb4'
);

DROP FUNCTION suite_register_collector_lane(
    TEXT, TEXT, TEXT, TEXT, suite_privacy_level,
    UUID, UUID, UUID, UUID, UUID, UUID
);

-- LIKE copies this exact common source/version contract into each typed table.
-- The template is dropped before this migration finishes; no generic blob table remains.
CREATE TABLE suite_collector_child_template (
    row_type_registry_id UUID NOT NULL,
    source_lane_registry_id UUID NOT NULL,
    palimpsest_id UUID NOT NULL,
    row_type TEXT NOT NULL CHECK (row_type ~ '^[a-z][a-z0-9_.-]*$'),
    source_lane_id TEXT NOT NULL CHECK (source_lane_id ~ '^[a-z][a-z0-9_.-]*$'),
    type_stable_id TEXT NOT NULL CHECK (btrim(type_stable_id) <> ''),
    source_system TEXT NOT NULL CHECK (source_system ~ '^[a-z][a-z0-9_.-]*$'),
    source_record_id TEXT NOT NULL CHECK (btrim(source_record_id) <> ''),
    source_version INTEGER NOT NULL CHECK (source_version > 0),
    privacy_level suite_privacy_level NOT NULL,
    state suite_record_state NOT NULL DEFAULT 'active',
    is_tombstone BOOLEAN NOT NULL DEFAULT FALSE,
    event_at TIMESTAMPTZ NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    tombstoned_at TIMESTAMPTZ,
    source_cursor TEXT NOT NULL CHECK (btrim(source_cursor) <> ''),
    content_hash suite_sha256 NOT NULL,
    lineage suite_json_object NOT NULL,
    original_payload suite_json_object NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT collector_child_tombstone_shape CHECK (
        (is_tombstone AND state = 'deleted' AND tombstoned_at IS NOT NULL)
        OR (NOT is_tombstone AND state <> 'deleted' AND tombstoned_at IS NULL)
    ),
    CONSTRAINT collector_child_observation_shape CHECK (
        captured_at >= observed_at
    ),
    CONSTRAINT collector_child_payload_nonempty CHECK (
        lineage <> '{}'::jsonb AND original_payload <> '{}'::jsonb
    )
);

CREATE TABLE x (
    LIKE suite_collector_child_template INCLUDING ALL,
    x_id UUID PRIMARY KEY CHECK (substring(x_id::text FROM 15 FOR 1) = '5'),
    author_handle TEXT NOT NULL DEFAULT '',
    post_text TEXT NOT NULL DEFAULT '',
    conversation_id TEXT NOT NULL DEFAULT '',
    metrics suite_json_object NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE meetings (
    LIKE suite_collector_child_template INCLUDING ALL,
    meeting_id UUID PRIMARY KEY CHECK (substring(meeting_id::text FROM 15 FOR 1) = '5'),
    source_meeting_id TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    transcript_text TEXT NOT NULL DEFAULT '',
    duration_seconds INTEGER NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),
    artifact_manifest suite_json_object NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE media (
    LIKE suite_collector_child_template INCLUDING ALL,
    media_id UUID PRIMARY KEY CHECK (substring(media_id::text FROM 15 FOR 1) = '5'),
    media_kind TEXT NOT NULL CHECK (media_kind ~ '^[a-z][a-z0-9_.-]*$'),
    mime_type TEXT NOT NULL DEFAULT '',
    original_sha256 suite_sha256 NOT NULL,
    size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
    dimensions suite_json_object NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE finances (
    LIKE suite_collector_child_template INCLUDING ALL,
    finance_id UUID PRIMARY KEY CHECK (substring(finance_id::text FROM 15 FOR 1) = '5'),
    transaction_date DATE NOT NULL,
    description_text TEXT NOT NULL,
    amount_minor BIGINT NOT NULL,
    currency TEXT NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    account_ref TEXT NOT NULL DEFAULT ''
);
CREATE TABLE gmail (
    LIKE suite_collector_child_template INCLUDING ALL,
    gmail_id UUID PRIMARY KEY CHECK (substring(gmail_id::text FROM 15 FOR 1) = '5'),
    message_id TEXT NOT NULL,
    thread_id TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    from_address TEXT NOT NULL DEFAULT '',
    snippet TEXT NOT NULL DEFAULT '',
    labels suite_json_array NOT NULL DEFAULT '[]'::jsonb
);
CREATE TABLE communications (
    LIKE suite_collector_child_template INCLUDING ALL,
    communication_id UUID PRIMARY KEY CHECK (substring(communication_id::text FROM 15 FOR 1) = '5'),
    conversation_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    sender TEXT NOT NULL DEFAULT '',
    message_type TEXT NOT NULL DEFAULT 'm.text',
    body_text TEXT NOT NULL DEFAULT '',
    attachments suite_json_array NOT NULL DEFAULT '[]'::jsonb
);
CREATE TABLE switchboard (
    LIKE suite_collector_child_template INCLUDING ALL,
    switchboard_id UUID PRIMARY KEY CHECK (substring(switchboard_id::text FROM 15 FOR 1) = '5'),
    control_event_type TEXT NOT NULL CHECK (control_event_type ~ '^[a-z][a-z0-9_.-]*$'),
    subject_key TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    status_from TEXT NOT NULL DEFAULT '',
    status_to TEXT NOT NULL DEFAULT '',
    details suite_json_object NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE notes (
    LIKE suite_collector_child_template INCLUDING ALL,
    note_id UUID PRIMARY KEY CHECK (substring(note_id::text FROM 15 FOR 1) = '5'),
    apple_note_id TEXT NOT NULL,
    folder_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL DEFAULT '',
    attachment_count INTEGER NOT NULL DEFAULT 0 CHECK (attachment_count >= 0)
);
CREATE TABLE articles (
    LIKE suite_collector_child_template INCLUDING ALL,
    article_id UUID PRIMARY KEY CHECK (substring(article_id::text FROM 15 FOR 1) = '5'),
    canonical_url TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    article_text TEXT NOT NULL DEFAULT '',
    published_at TIMESTAMPTZ
);
CREATE TABLE maps (
    LIKE suite_collector_child_template INCLUDING ALL,
    map_id UUID PRIMARY KEY CHECK (substring(map_id::text FROM 15 FOR 1) = '5'),
    map_key TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    geo_scope TEXT NOT NULL DEFAULT '',
    annotations suite_json_array NOT NULL DEFAULT '[]'::jsonb
);
CREATE TABLE charts (
    LIKE suite_collector_child_template INCLUDING ALL,
    chart_id UUID PRIMARY KEY CHECK (substring(chart_id::text FROM 15 FOR 1) = '5'),
    chart_key TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    chart_type TEXT NOT NULL DEFAULT '',
    series suite_json_array NOT NULL DEFAULT '[]'::jsonb
);
CREATE TABLE youtube (
    LIKE suite_collector_child_template INCLUDING ALL,
    youtube_id UUID PRIMARY KEY CHECK (substring(youtube_id::text FROM 15 FOR 1) = '5'),
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    watch_action TEXT NOT NULL DEFAULT 'observed'
);
CREATE TABLE webs (
    LIKE suite_collector_child_template INCLUDING ALL,
    web_id UUID PRIMARY KEY CHECK (substring(web_id::text FROM 15 FOR 1) = '5'),
    event_name TEXT NOT NULL CHECK (event_name ~ '^[a-z][a-z0-9_.-]*$'),
    page_path TEXT NOT NULL DEFAULT '/',
    page_host TEXT NOT NULL DEFAULT '',
    referrer_host TEXT NOT NULL DEFAULT '',
    visitor_hash suite_sha256 NOT NULL,
    properties suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT webs_no_query_or_fragment CHECK (
        position('?' IN page_path) = 0 AND position('#' IN page_path) = 0
        AND position('/' IN page_host) = 0 AND position('/' IN referrer_host) = 0
    )
);
CREATE TABLE aichats (
    LIKE suite_collector_child_template INCLUDING ALL,
    aichat_id UUID PRIMARY KEY CHECK (substring(aichat_id::text FROM 15 FOR 1) = '5'),
    session_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    model TEXT NOT NULL DEFAULT '',
    content_text TEXT NOT NULL DEFAULT '',
    is_new_session BOOLEAN NOT NULL DEFAULT TRUE CHECK (is_new_session)
);

CREATE FUNCTION suite_validate_collector_child()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    payload JSONB := to_jsonb(NEW);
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
    IF payload::text ~ '"(?:/Users/|/home/|/private/|/tmp/|file:|[A-Za-z]:\\\\)' THEN
        RAISE EXCEPTION 'absolute local source paths are forbidden in collector durable rows'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION suite_finalize_collector_child(p_table TEXT, p_id_column TEXT)
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
    EXECUTE format(
        'ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (row_type_registry_id) REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT',
        p_table, 'fk_' || p_table || '_row_registry'
    );
    EXECUTE format(
        'ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (source_lane_registry_id) REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT',
        p_table, 'fk_' || p_table || '_source_registry'
    );
    EXECUTE format(
        'ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (palimpsest_id) REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED',
        p_table, 'fk_' || p_table || '_father'
    );
    EXECUTE format(
        'ALTER TABLE %I ADD CONSTRAINT %I UNIQUE (source_lane_registry_id, source_system, source_record_id, source_version)',
        p_table, 'ux_' || p_table || '_source_version'
    );
    EXECUTE format(
        'CREATE INDEX %I ON %I (type_stable_id, source_version DESC)',
        'ix_' || p_table || '_stable_version', p_table
    );
    EXECUTE format(
        'CREATE INDEX %I ON %I (event_at DESC, observed_at DESC)',
        'ix_' || p_table || '_source_observed', p_table
    );
    EXECUTE format(
        'CREATE TRIGGER %I BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION suite_validate_typed_child_identity()',
        'trg_' || p_table || '_typed_identity', p_table
    );
    EXECUTE format(
        'CREATE TRIGGER %I BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION suite_validate_collector_child()',
        'trg_' || p_table || '_collector_identity', p_table
    );
    EXECUTE format(
        'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION suite_reject_typed_child_mutation()',
        'trg_' || p_table || '_immutable', p_table
    );
END;
$$;

SELECT suite_finalize_collector_child('x', 'x_id');
SELECT suite_finalize_collector_child('meetings', 'meeting_id');
SELECT suite_finalize_collector_child('media', 'media_id');
SELECT suite_finalize_collector_child('finances', 'finance_id');
SELECT suite_finalize_collector_child('gmail', 'gmail_id');
SELECT suite_finalize_collector_child('communications', 'communication_id');
SELECT suite_finalize_collector_child('switchboard', 'switchboard_id');
SELECT suite_finalize_collector_child('notes', 'note_id');
SELECT suite_finalize_collector_child('articles', 'article_id');
SELECT suite_finalize_collector_child('maps', 'map_id');
SELECT suite_finalize_collector_child('charts', 'chart_id');
SELECT suite_finalize_collector_child('youtube', 'youtube_id');
SELECT suite_finalize_collector_child('webs', 'web_id');
SELECT suite_finalize_collector_child('aichats', 'aichat_id');

DROP FUNCTION suite_finalize_collector_child(TEXT, TEXT);
DROP TABLE suite_collector_child_template;
