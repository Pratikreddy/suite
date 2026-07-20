-- Prompt snapshots belong to one data lane and one independent Annotation version.

DROP VIEW IF EXISTS suite_annotation_prompts_current;

ALTER TABLE suite_annotation_prompt_versions
    ADD COLUMN version_key TEXT NOT NULL DEFAULT 'v1'
    CHECK (version_key IN ('v1','v2','v3','v4'));

ALTER TABLE suite_annotation_prompt_versions
    DROP CONSTRAINT IF EXISTS suite_annotation_prompt_versions_lane_key_prompt_version_key;

ALTER TABLE suite_annotation_prompt_versions
    ADD CONSTRAINT ux_annotation_prompt_lane_version_revision
    UNIQUE(lane_key,version_key,prompt_version);

CREATE VIEW suite_annotation_prompts_current AS
SELECT DISTINCT ON (lane_key,version_key)
       annotation_prompt_version_id,lane_key,version_key,prompt_version,
       system_prompt,general_prompt,lane_prompt,prompt_hash,change_note,
       idempotency_key,approval_agentops_id,created_at
FROM suite_annotation_prompt_versions
ORDER BY lane_key,version_key,prompt_version DESC,created_at DESC;

COMMENT ON VIEW suite_annotation_prompts_current IS
'Current append-only System, General, and lane prompt snapshot per Annotation lane and independent version.';
