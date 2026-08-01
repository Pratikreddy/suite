-- Editable Annotation prompts are append-only servant contracts.  The three
-- parts stay separate so shared safety rules are not hidden inside lane text.

CREATE TABLE suite_annotation_prompt_versions (
    annotation_prompt_version_id UUID PRIMARY KEY,
    lane_key TEXT NOT NULL CHECK (lane_key ~ '^[a-z][a-z0-9_.-]{0,79}$'),
    prompt_version INTEGER NOT NULL CHECK (prompt_version > 0),
    system_prompt TEXT NOT NULL CHECK (btrim(system_prompt) <> ''),
    general_prompt TEXT NOT NULL CHECK (btrim(general_prompt) <> ''),
    lane_prompt TEXT NOT NULL CHECK (btrim(lane_prompt) <> ''),
    prompt_hash suite_sha256 NOT NULL,
    change_note TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    approval_agentops_id UUID NOT NULL REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(lane_key, prompt_version)
);

CREATE VIEW suite_annotation_prompts_current AS
SELECT DISTINCT ON (lane_key)
       annotation_prompt_version_id,lane_key,prompt_version,system_prompt,
       general_prompt,lane_prompt,prompt_hash,change_note,idempotency_key,
       approval_agentops_id,created_at
FROM suite_annotation_prompt_versions
ORDER BY lane_key,prompt_version DESC,created_at DESC;

CREATE TRIGGER trg_suite_annotation_prompt_versions_append_only
BEFORE UPDATE OR DELETE ON suite_annotation_prompt_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

COMMENT ON TABLE suite_annotation_prompt_versions IS
'Append-only System, General, and lane-specific Annotation prompts. Servant only; no Mother/Father/Child identity.';
