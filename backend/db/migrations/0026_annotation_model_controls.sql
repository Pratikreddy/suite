-- User-controlled model-maker gates and card/version-specific Annotation choices.
-- Catalogue identity stays provider-neutral; these are servant controls only.

CREATE TABLE suite_model_maker_approval_versions (
    model_maker_approval_version_id UUID PRIMARY KEY,
    model_maker TEXT NOT NULL CHECK (btrim(model_maker) <> ''),
    revision INTEGER NOT NULL CHECK (revision > 0),
    is_approved BOOLEAN NOT NULL,
    approval_agentops_id UUID NOT NULL REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    supersedes_model_maker_approval_version_id UUID
        REFERENCES suite_model_maker_approval_versions(model_maker_approval_version_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(model_maker, revision),
    CHECK (
        (revision = 1 AND supersedes_model_maker_approval_version_id IS NULL)
        OR (revision > 1 AND supersedes_model_maker_approval_version_id IS NOT NULL)
    )
);

CREATE VIEW suite_model_maker_approvals_current AS
SELECT DISTINCT ON (model_maker)
       model_maker_approval_version_id, model_maker, revision, is_approved,
       approval_agentops_id, idempotency_key, created_at
FROM suite_model_maker_approval_versions
ORDER BY model_maker, revision DESC, created_at DESC;

CREATE TABLE suite_annotation_model_choice_versions (
    annotation_model_choice_version_id UUID PRIMARY KEY,
    lane_key TEXT NOT NULL CHECK (lane_key ~ '^[a-z][a-z0-9_.-]{0,79}$'),
    version_key TEXT NOT NULL CHECK (version_key IN ('v1','v2','v3','v4')),
    content_mode TEXT NOT NULL CHECK (content_mode IN ('text','visual')),
    revision INTEGER NOT NULL CHECK (revision > 0),
    primary_model_id UUID NOT NULL REFERENCES suite_models(suite_model_id) ON DELETE RESTRICT,
    backup_model_id UUID REFERENCES suite_models(suite_model_id) ON DELETE RESTRICT,
    approval_agentops_id UUID NOT NULL REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    supersedes_annotation_model_choice_version_id UUID
        REFERENCES suite_annotation_model_choice_versions(annotation_model_choice_version_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(lane_key, version_key, content_mode, revision),
    CHECK (backup_model_id IS NULL OR backup_model_id <> primary_model_id),
    CHECK (
        (revision = 1 AND supersedes_annotation_model_choice_version_id IS NULL)
        OR (revision > 1 AND supersedes_annotation_model_choice_version_id IS NOT NULL)
    )
);

CREATE VIEW suite_annotation_model_choices_current AS
SELECT DISTINCT ON (lane_key, version_key, content_mode)
       annotation_model_choice_version_id, lane_key, version_key, content_mode,
       revision, primary_model_id, backup_model_id, approval_agentops_id,
       idempotency_key, created_at
FROM suite_annotation_model_choice_versions
ORDER BY lane_key, version_key, content_mode, revision DESC, created_at DESC;

CREATE TRIGGER trg_suite_model_maker_approval_versions_append_only
BEFORE UPDATE OR DELETE ON suite_model_maker_approval_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

CREATE TRIGGER trg_suite_annotation_model_choice_versions_append_only
BEFORE UPDATE OR DELETE ON suite_annotation_model_choice_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

COMMENT ON TABLE suite_model_maker_approval_versions IS
'Append-only user approval gate for model makers. No company is approved by catalogue presence.';

COMMENT ON TABLE suite_annotation_model_choice_versions IS
'Append-only card, Annotation version, and content-mode model choices. Servant only.';
