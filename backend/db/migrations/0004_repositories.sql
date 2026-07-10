-- Repository evidence pipeline: canonical identity, source mentions, local state, and reviewed patterns.
-- Other people's source trees are derived local checkouts, never Suite database truth.

CREATE TYPE repo_url_status AS ENUM ('validated', 'corrected', 'verified');
CREATE TYPE repo_mention_kind AS ENUM (
    'tweet', 'comment', 'manual', 'github_star', 'github_follow', 'local_inventory'
);
CREATE TYPE repo_mention_resolution AS ENUM ('review', 'linked', 'rejected');
CREATE TYPE repo_checkout_status AS ENUM (
    'queued', 'in_progress', 'verified', 'failed', 'review_required', 'missing'
);
CREATE TYPE repo_pattern_status AS ENUM ('draft', 'reviewed', 'adopted', 'rejected');
CREATE TYPE repo_license_status AS ENUM ('unknown', 'review', 'compatible', 'incompatible');

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, row_type, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES
    ('01749875-21d1-533c-bb24-322aea83dc53', 'row_type', 'repos', 'repo', 'repo_id',
     '330c11d2-2c5c-5126-b322-49f78d257005', 'many', 'internal',
     'One canonical normalized repository identity.',
     '{"durable_source":"postgresql.repos","invalid_candidates_live_in":"repo_mentions"}'),
    ('fd79d008-7a6f-5bc2-bf5c-655023ec39a7', 'row_type', 'repo_mentions', 'repo_mention', 'mention_id',
     '7924d681-a41c-52f3-bf9a-e57afbdf4b86', 'many', 'internal',
     'Every source occurrence, including unresolved repository text.',
     '{"canonical_repo_nullable_until_correction":true,"preserve_raw_url":true,"requires_source_father":true}'),
    ('19dec9e7-0a89-52ff-a9de-0a7f3d13d922', 'row_type', 'repo_checkouts', 'repo_checkout', 'checkout_id',
     '1e1a9b69-37a2-597a-8d6e-664175e641bb', 'many', 'internal',
     'Derived, rebuildable local checkout and scan state.',
     '{"business_truth":false,"checkout_default":"disabled","path_must_be_relative":true}'),
    ('4f45318b-da1e-52dc-9a33-cb76488d141f', 'row_type', 'repo_patterns', 'repo_pattern', 'pattern_id',
     'bbbd2fc0-5b07-571a-8bf5-e30b96566888', 'many', 'internal',
     'Human-reviewed reusable ideas with license, evidence, and Suite task mapping.',
     '{"review_required_before_adoption":true,"copying_without_license_review":false}');

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, source_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES
    ('cf9ae9ec-04df-59e7-a514-95c621a960d7', 'source_lane', 'repos', 'repository_identity', 'repo_id',
     'c3188fa6-707b-5849-b573-c781762fda7e', 'many', 'internal',
     'Normalized repository identity resolved from reviewed source evidence.',
     '{"allowed_host":"github.com","network_required":false}'),
    ('d019ff6f-1b15-5815-8e6b-8c343544b2ed', 'source_lane', 'repo_mentions', 'tweet', 'mention_id',
     'a6185d61-b0a9-5dbe-b402-fa4fa0710d3f', 'many', 'internal',
     'Repository mention in an X post.', '{"source_father_required":true}'),
    ('4e6724b7-351c-5dd5-ae0a-787b51f44359', 'source_lane', 'repo_mentions', 'comment', 'mention_id',
     'fdd0ae63-0d9d-5ec2-b0b5-b6f16e254a93', 'many', 'internal',
     'Repository mention in an X comment or reply.', '{"source_father_required":true}'),
    ('64bd9251-7dbb-5b5e-b270-7fa5d180f544', 'source_lane', 'repo_mentions', 'manual', 'mention_id',
     '6f04b35f-1376-58ac-b6fd-1e61175a3c5c', 'many', 'internal',
     'Operator-supplied repository mention.', '{"source_father_required":true}'),
    ('f13e4628-ba14-538d-9582-8ad286c5ed1e', 'source_lane', 'repo_mentions', 'github_star', 'mention_id',
     'ff90ec9f-6184-5392-a5a4-d1223ad15bd8', 'many', 'internal',
     'Repository observed in a GitHub starred-repository source receipt.', '{"source_father_required":true}'),
    ('3b8f5a8d-0585-56b3-8449-356ff5b7f6ef', 'source_lane', 'repo_mentions', 'github_follow', 'mention_id',
     'afd415a7-0aa3-53e8-8048-5b8958f0c518', 'many', 'internal',
     'Repository seed observed through a followed user or organization.', '{"source_father_required":true}'),
    ('d19e553f-a889-5913-9833-65d506886863', 'source_lane', 'repo_mentions', 'local_inventory', 'mention_id',
     'bbef5a35-9202-540f-a01f-1d4524c33f2b', 'many', 'internal',
     'Observed owner/repository directory in an operator-selected inventory root.',
     '{"executes_repo_code":false,"source_father_required":true}'),
    ('c8c09ccc-602d-541e-81d3-f3af2afb1279', 'source_lane', 'repo_checkouts', 'local_inventory', 'checkout_id',
     '80e01cdb-f7a3-5af7-9921-227f55fbb2a3', 'many', 'internal',
     'Read-only reconciliation of a pre-existing local Git checkout.',
     '{"executes_repo_code":false,"rebuildable":true}'),
    ('286ec805-500e-55b1-8378-eaaef7765ead', 'source_lane', 'repo_checkouts', 'checkout_worker', 'checkout_id',
     '8e2f7771-bace-5792-a5de-849c56ce4deb', 'many', 'internal',
     'Explicitly enabled, confined Git checkout worker.',
     '{"default_enabled":false,"hooks":false,"lfs":false,"submodules":false,"build":false,"install":false}'),
    ('e3ead60a-1a2f-5dff-9ce1-009d9e2382d1', 'source_lane', 'repo_patterns', 'pattern_review', 'pattern_id',
     'd2692595-02cb-5209-a1f4-5ce0f46931e8', 'many', 'internal',
     'Human review of one reusable repository idea.',
     '{"license_evidence_task_mapping_required_for_reviewed":true}');

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, consumption_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES
    ('a98d6ddc-b1df-52e6-9514-c9af02a34068', 'consumption_lane', 'repos', 'repo_browser', 'repo_id',
     '5ffea449-1dad-596d-b4fc-3a56390d7e87', 'many', 'internal',
     'Father-backed repository browser and source-mention view.',
     '{"reads":"palimpsest","child_detail_exception":"source_mentions_and_checkout_scan"}'),
    ('19f14e09-7cab-5bd5-9be1-161c2d9a14eb', 'consumption_lane', 'repo_patterns', 'pattern_reuse', 'pattern_id',
     'ff75adc3-3984-5dc6-9343-557aa5ac21e9', 'many', 'internal',
     'Reviewed pattern candidates mapped to approved Suite tasks.',
     '{"reads":"palimpsest","requires_license_status":["compatible"]}');

CREATE TABLE repos (
    repo_id UUID PRIMARY KEY CHECK (
        repo_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(repo_id::text FROM 15 FOR 1) = '5'
    ),
    registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    palimpsest_id UUID NOT NULL UNIQUE REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    host TEXT NOT NULL CHECK (host = 'github.com'),
    owner TEXT NOT NULL CHECK (
        owner = lower(owner) AND owner ~ '^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?$'
    ),
    name TEXT NOT NULL CHECK (
        name = lower(name) AND name ~ '^[a-z0-9](?:[a-z0-9_.-]{0,98}[a-z0-9_-])?$'
    ),
    full_name TEXT GENERATED ALWAYS AS (owner || '/' || name) STORED,
    canonical_url TEXT NOT NULL UNIQUE,
    clone_url TEXT NOT NULL UNIQUE,
    url_status repo_url_status NOT NULL,
    default_branch TEXT NOT NULL DEFAULT '',
    description_text TEXT NOT NULL DEFAULT '',
    license_spdx TEXT NOT NULL DEFAULT 'NOASSERTION',
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    metadata_json suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    privacy_level suite_privacy_level NOT NULL DEFAULT 'internal',
    content_hash suite_sha256 NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_repos_identity UNIQUE (host, owner, name),
    CONSTRAINT repos_canonical_url_shape CHECK (
        canonical_url = 'https://' || host || '/' || owner || '/' || name
    ),
    CONSTRAINT repos_clone_url_shape CHECK (clone_url = canonical_url || '.git')
);

CREATE TABLE repo_mentions (
    mention_id UUID PRIMARY KEY CHECK (
        mention_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(mention_id::text FROM 15 FOR 1) = '5'
    ),
    registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_palimpsest_id UUID NOT NULL REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    repo_id UUID REFERENCES repos(repo_id) ON DELETE RESTRICT,
    resolved_repo_palimpsest_id UUID REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    source_kind repo_mention_kind NOT NULL,
    source_record_id TEXT NOT NULL CHECK (btrim(source_record_id) <> ''),
    source_parent_type TEXT NOT NULL DEFAULT '',
    source_parent_id TEXT NOT NULL DEFAULT '',
    source_author TEXT NOT NULL DEFAULT '',
    raw_url TEXT NOT NULL CHECK (btrim(raw_url) <> '' AND length(raw_url) <= 2048),
    candidate_text TEXT NOT NULL DEFAULT '',
    normalized_url TEXT,
    resolution repo_mention_resolution NOT NULL,
    review_reason TEXT NOT NULL DEFAULT '',
    correction_json suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    dedupe_key suite_sha256 NOT NULL UNIQUE,
    mentioned_at TIMESTAMPTZ NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    privacy_level suite_privacy_level NOT NULL DEFAULT 'internal',
    metadata_json suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    content_hash suite_sha256 NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT repo_mentions_parent_pair CHECK (
        (source_parent_type = '' AND source_parent_id = '')
        OR (source_parent_type <> '' AND source_parent_id <> '')
    ),
    CONSTRAINT repo_mentions_time_order CHECK (captured_at >= mentioned_at),
    CONSTRAINT repo_mentions_resolution_shape CHECK (
        (
            resolution = 'linked'
            AND repo_id IS NOT NULL
            AND resolved_repo_palimpsest_id IS NOT NULL
            AND normalized_url IS NOT NULL
            AND review_reason = ''
        )
        OR (
            resolution IN ('review', 'rejected')
            AND repo_id IS NULL
            AND resolved_repo_palimpsest_id IS NULL
            AND normalized_url IS NULL
            AND review_reason <> ''
        )
    )
);

CREATE TABLE repo_checkouts (
    checkout_id UUID PRIMARY KEY CHECK (
        checkout_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(checkout_id::text FROM 15 FOR 1) = '5'
    ),
    registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    palimpsest_id UUID NOT NULL UNIQUE REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    repo_id UUID NOT NULL REFERENCES repos(repo_id) ON DELETE RESTRICT,
    requested_by_mention_id UUID REFERENCES repo_mentions(mention_id) ON DELETE SET NULL,
    relative_path TEXT NOT NULL CHECK (
        relative_path = lower(relative_path)
        AND relative_path ~ '^github[.]com/[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?/[a-z0-9](?:[a-z0-9_.-]{0,98}[a-z0-9_-])?$'
        AND relative_path !~ '(^|/)[.][.]?(/|$)'
    ),
    requested_ref TEXT NOT NULL DEFAULT 'HEAD',
    expected_commit_sha TEXT CHECK (
        expected_commit_sha IS NULL OR expected_commit_sha ~ '^(?:[0-9a-f]{40}|[0-9a-f]{64})$'
    ),
    observed_remote_url TEXT NOT NULL DEFAULT '',
    commit_sha TEXT CHECK (commit_sha IS NULL OR commit_sha ~ '^(?:[0-9a-f]{40}|[0-9a-f]{64})$'),
    tree_hash TEXT CHECK (tree_hash IS NULL OR tree_hash ~ '^(?:[0-9a-f]{40}|[0-9a-f]{64})$'),
    size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
    file_count BIGINT NOT NULL DEFAULT 0 CHECK (file_count >= 0),
    status repo_checkout_status NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 5),
    last_error TEXT NOT NULL DEFAULT '',
    scan_json suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    privacy_level suite_privacy_level NOT NULL DEFAULT 'internal',
    content_hash suite_sha256 NOT NULL,
    queued_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at TIMESTAMPTZ,
    scanned_at TIMESTAMPTZ,
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_repo_checkouts_path UNIQUE (repo_id, relative_path),
    CONSTRAINT repo_checkouts_attempt_shape CHECK (attempt_count <= max_attempts),
    CONSTRAINT repo_checkouts_status_shape CHECK (
        (
            status = 'verified'
            AND observed_remote_url <> ''
            AND commit_sha IS NOT NULL
            AND tree_hash IS NOT NULL
            AND scanned_at IS NOT NULL
            AND verified_at IS NOT NULL
            AND last_error = ''
        )
        OR (status = 'in_progress' AND started_at IS NOT NULL AND attempt_count > 0)
        OR (status = 'failed' AND last_error <> '' AND attempt_count > 0)
        OR (status = 'review_required' AND last_error <> '')
        OR status IN ('queued', 'missing')
    )
);

CREATE TABLE repo_patterns (
    pattern_id UUID PRIMARY KEY CHECK (
        pattern_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(pattern_id::text FROM 15 FOR 1) = '5'
    ),
    registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    source_lane_registry_id UUID NOT NULL REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    palimpsest_id UUID NOT NULL UNIQUE REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    repo_id UUID NOT NULL REFERENCES repos(repo_id) ON DELETE RESTRICT,
    pattern_key TEXT NOT NULL CHECK (pattern_key ~ '^[a-z0-9][a-z0-9._-]{1,119}$'),
    title TEXT NOT NULL CHECK (btrim(title) <> ''),
    idea_markdown TEXT NOT NULL CHECK (btrim(idea_markdown) <> ''),
    source_commit_sha TEXT NOT NULL CHECK (
        source_commit_sha ~ '^(?:[0-9a-f]{40}|[0-9a-f]{64})$'
    ),
    license_spdx TEXT NOT NULL DEFAULT 'NOASSERTION' CHECK (btrim(license_spdx) <> ''),
    license_status repo_license_status NOT NULL DEFAULT 'unknown',
    evidence_json suite_json_array NOT NULL DEFAULT '[]'::jsonb,
    task_mapping_json suite_json_array NOT NULL DEFAULT '[]'::jsonb,
    status repo_pattern_status NOT NULL DEFAULT 'draft',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TIMESTAMPTZ,
    metadata_json suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    privacy_level suite_privacy_level NOT NULL DEFAULT 'internal',
    content_hash suite_sha256 NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_repo_patterns_version UNIQUE (repo_id, pattern_key, source_commit_sha),
    CONSTRAINT repo_patterns_review_shape CHECK (
        status = 'draft'
        OR (
            reviewed_by <> ''
            AND reviewed_at IS NOT NULL
            AND jsonb_array_length(evidence_json) > 0
            AND jsonb_array_length(task_mapping_json) > 0
            AND license_status <> 'unknown'
        )
    ),
    CONSTRAINT repo_patterns_adoption_license CHECK (
        status <> 'adopted' OR license_status = 'compatible'
    )
);

CREATE INDEX ix_repos_full_name ON repos (full_name);
CREATE INDEX ix_repos_status_updated ON repos (url_status, updated_at DESC);
CREATE INDEX ix_repos_metadata_gin ON repos USING GIN (metadata_json);

CREATE INDEX ix_repo_mentions_repo ON repo_mentions (repo_id, mentioned_at DESC);
CREATE INDEX ix_repo_mentions_source ON repo_mentions (source_kind, source_record_id);
CREATE INDEX ix_repo_mentions_source_father ON repo_mentions (source_palimpsest_id);
CREATE INDEX ix_repo_mentions_review ON repo_mentions (resolution, captured_at DESC)
    WHERE resolution <> 'linked';
CREATE INDEX ix_repo_mentions_metadata_gin ON repo_mentions USING GIN (metadata_json);

CREATE INDEX ix_repo_checkouts_status ON repo_checkouts (status, queued_at, checkout_id);
CREATE INDEX ix_repo_checkouts_commit ON repo_checkouts (repo_id, commit_sha);
CREATE INDEX ix_repo_checkouts_scan_gin ON repo_checkouts USING GIN (scan_json);

CREATE INDEX ix_repo_patterns_repo_status ON repo_patterns (repo_id, status, updated_at DESC);
CREATE INDEX ix_repo_patterns_evidence_gin ON repo_patterns USING GIN (evidence_json);
CREATE INDEX ix_repo_patterns_tasks_gin ON repo_patterns USING GIN (task_mapping_json);

CREATE FUNCTION suite_validate_repository_child()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
    father palimpsest%ROWTYPE;
    stable_id TEXT;
    expected_row_type TEXT;
    expected_kind TEXT;
    repository_row repos%ROWTYPE;
    item JSONB;
BEGIN
    SELECT * INTO row_registry FROM suite_data_registry WHERE registry_id = NEW.registry_id;
    SELECT * INTO source_registry FROM suite_data_registry WHERE registry_id = NEW.source_lane_registry_id;

    IF TG_TABLE_NAME = 'repos' THEN
        stable_id := NEW.repo_id::text;
        expected_row_type := 'repo';
        expected_kind := 'repos.repo';
    ELSIF TG_TABLE_NAME = 'repo_checkouts' THEN
        stable_id := NEW.checkout_id::text;
        expected_row_type := 'repo_checkout';
        expected_kind := 'repos.repo_checkout';
    ELSIF TG_TABLE_NAME = 'repo_patterns' THEN
        stable_id := NEW.pattern_id::text;
        expected_row_type := 'repo_pattern';
        expected_kind := 'repos.repo_pattern';
    ELSE
        RAISE EXCEPTION 'unsupported repository child table %', TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;

    IF row_registry.registry_id IS NULL
       OR row_registry.registry_level <> 'row_type'
       OR row_registry.child_table <> TG_TABLE_NAME
       OR row_registry.row_type <> expected_row_type
       OR NOT row_registry.is_active THEN
        RAISE EXCEPTION 'registry_id % is not active row type % for %',
            NEW.registry_id, expected_row_type, TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;
    IF source_registry.registry_id IS NULL
       OR source_registry.registry_level <> 'source_lane'
       OR source_registry.child_table <> TG_TABLE_NAME
       OR NOT source_registry.is_active THEN
        RAISE EXCEPTION 'source_lane_registry_id % is not active for %',
            NEW.source_lane_registry_id, TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;
    IF (TG_TABLE_NAME = 'repos' AND source_registry.source_lane_id <> 'repository_identity')
       OR (
            TG_TABLE_NAME = 'repo_checkouts'
            AND source_registry.source_lane_id NOT IN ('local_inventory', 'checkout_worker')
       )
       OR (TG_TABLE_NAME = 'repo_patterns' AND source_registry.source_lane_id <> 'pattern_review') THEN
        RAISE EXCEPTION 'source lane % is not allowed for %',
            source_registry.source_lane_id, TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;

    IF TG_TABLE_NAME = 'repo_checkouts' THEN
        SELECT * INTO repository_row FROM repos WHERE repo_id = NEW.repo_id;
        IF NOT FOUND
           OR NEW.relative_path <> repository_row.host || '/' || repository_row.full_name THEN
            RAISE EXCEPTION 'checkout path does not match its canonical repository identity'
                USING ERRCODE = '23514';
        END IF;
    ELSIF TG_TABLE_NAME = 'repo_patterns' THEN
        IF NEW.status <> 'draft' THEN
            FOR item IN SELECT value FROM jsonb_array_elements(NEW.evidence_json)
            LOOP
                IF jsonb_typeof(item) <> 'object'
                   OR btrim(COALESCE(item ->> 'path', '')) = ''
                   OR item ->> 'path' ~ '^(\/|~)'
                   OR item ->> 'path' ~ '(^|\/)[.][.](\/|$)'
                   OR position(chr(92) IN item ->> 'path') > 0 THEN
                    RAISE EXCEPTION 'reviewed repository pattern evidence needs a safe relative path'
                        USING ERRCODE = '23514';
                END IF;
            END LOOP;
            FOR item IN SELECT value FROM jsonb_array_elements(NEW.task_mapping_json)
            LOOP
                IF jsonb_typeof(item) <> 'object'
                   OR btrim(COALESCE(item ->> 'task_id', '')) = '' THEN
                    RAISE EXCEPTION 'reviewed repository pattern task mapping needs task_id'
                        USING ERRCODE = '23514';
                END IF;
            END LOOP;
        END IF;
    END IF;

    SELECT * INTO father FROM palimpsest WHERE palimpsest_id = NEW.palimpsest_id;
    IF NOT FOUND
       OR father.row_type_registry_id <> NEW.registry_id
       OR father.source_lane_registry_id <> NEW.source_lane_registry_id
       OR father.type_stable_id <> stable_id
       OR father.kind <> expected_kind
       OR father.source_system <> 'repos'
       OR father.source_record_id <> stable_id
       OR father.privacy_level <> NEW.privacy_level
       OR father.content_hash <> NEW.content_hash THEN
        RAISE EXCEPTION 'palimpsest_id % does not match % identity/content',
            NEW.palimpsest_id, TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE FUNCTION suite_validate_repo_mention()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    row_registry suite_data_registry%ROWTYPE;
    source_registry suite_data_registry%ROWTYPE;
    source_father palimpsest%ROWTYPE;
    resolved repos%ROWTYPE;
BEGIN
    SELECT * INTO row_registry FROM suite_data_registry WHERE registry_id = NEW.registry_id;
    SELECT * INTO source_registry FROM suite_data_registry WHERE registry_id = NEW.source_lane_registry_id;
    SELECT * INTO source_father FROM palimpsest WHERE palimpsest_id = NEW.source_palimpsest_id;

    IF row_registry.registry_id IS NULL
       OR row_registry.registry_level <> 'row_type'
       OR row_registry.child_table <> 'repo_mentions'
       OR row_registry.row_type <> 'repo_mention'
       OR NOT row_registry.is_active THEN
        RAISE EXCEPTION 'registry_id % is not the active repo mention row type', NEW.registry_id
            USING ERRCODE = '23514';
    END IF;
    IF source_registry.registry_id IS NULL
       OR source_registry.registry_level <> 'source_lane'
       OR source_registry.child_table <> 'repo_mentions'
       OR source_registry.source_lane_id <> NEW.source_kind::text
       OR NOT source_registry.is_active THEN
        RAISE EXCEPTION 'source lane % does not match mention kind %',
            NEW.source_lane_registry_id, NEW.source_kind USING ERRCODE = '23514';
    END IF;
    IF source_father.palimpsest_id IS NULL THEN
        RAISE EXCEPTION 'source_palimpsest_id % does not exist', NEW.source_palimpsest_id
            USING ERRCODE = '23514';
    END IF;
    IF source_father.source_record_id <> NEW.source_record_id THEN
        RAISE EXCEPTION 'source Father record % does not match mention source record %',
            source_father.source_record_id, NEW.source_record_id USING ERRCODE = '23514';
    END IF;
    IF NEW.privacy_level > row_registry.privacy_default
       OR NEW.privacy_level > source_registry.privacy_default
       OR NEW.privacy_level > source_father.privacy_level THEN
        RAISE EXCEPTION 'repo mention privacy % is broader than source or Mother defaults',
            NEW.privacy_level USING ERRCODE = '23514';
    END IF;

    IF NEW.resolution = 'linked' THEN
        SELECT * INTO resolved FROM repos WHERE repo_id = NEW.repo_id;
        IF NOT FOUND
           OR resolved.palimpsest_id <> NEW.resolved_repo_palimpsest_id
           OR resolved.canonical_url <> NEW.normalized_url THEN
            RAISE EXCEPTION 'linked repository identity does not match resolved repository Father'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_repos_validate
BEFORE INSERT OR UPDATE ON repos
FOR EACH ROW EXECUTE FUNCTION suite_validate_repository_child();
CREATE TRIGGER trg_repo_checkouts_validate
BEFORE INSERT OR UPDATE ON repo_checkouts
FOR EACH ROW EXECUTE FUNCTION suite_validate_repository_child();
CREATE TRIGGER trg_repo_patterns_validate
BEFORE INSERT OR UPDATE ON repo_patterns
FOR EACH ROW EXECUTE FUNCTION suite_validate_repository_child();
CREATE TRIGGER trg_repo_mentions_validate
BEFORE INSERT OR UPDATE ON repo_mentions
FOR EACH ROW EXECUTE FUNCTION suite_validate_repo_mention();

CREATE TRIGGER trg_repos_updated_at
BEFORE UPDATE ON repos
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();
CREATE TRIGGER trg_repo_mentions_updated_at
BEFORE UPDATE ON repo_mentions
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();
CREATE TRIGGER trg_repo_checkouts_updated_at
BEFORE UPDATE ON repo_checkouts
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();
CREATE TRIGGER trg_repo_patterns_updated_at
BEFORE UPDATE ON repo_patterns
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();
