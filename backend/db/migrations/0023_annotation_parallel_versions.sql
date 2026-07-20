-- Independent, append-only Annotation versions.  Versions are parallel
-- contracts: Legacy/V1/V2 never gate V3/V4 and no version overwrites another.

CREATE TABLE suite_annotation_contract_versions (
    annotation_contract_id UUID PRIMARY KEY,
    lane_key TEXT NOT NULL CHECK (lane_key ~ '^[a-z][a-z0-9_.-]{0,79}$'),
    version_key TEXT NOT NULL CHECK (version_key ~ '^[a-z][a-z0-9_.-]{0,79}$'),
    version_label TEXT NOT NULL CHECK (btrim(version_label) <> ''),
    contract_sequence INTEGER NOT NULL CHECK (contract_sequence >= 0),
    contract_status TEXT NOT NULL DEFAULT 'active'
        CHECK (contract_status IN ('active', 'retired', 'draft')),
    prompt_contract JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(prompt_contract) = 'object'),
    approval_agentops_id UUID NOT NULL REFERENCES agentops(agentops_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(lane_key, version_key),
    UNIQUE(lane_key, contract_sequence)
);

CREATE TABLE annotation_versions (
    annotation_version_id UUID PRIMARY KEY,
    palimpsest_id UUID NOT NULL REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    annotation_contract_id UUID NOT NULL
        REFERENCES suite_annotation_contract_versions(annotation_contract_id) ON DELETE RESTRICT,
    revision INTEGER NOT NULL CHECK (revision > 0),
    annotation JSONB NOT NULL CHECK (jsonb_typeof(annotation) = 'object'),
    labels JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(labels) = 'object'),
    tags TEXT[] NOT NULL DEFAULT '{}'::text[] CHECK (cardinality(tags) <= 100),
    model_call_receipt_id UUID REFERENCES model_call_receipts(model_call_receipt_id) ON DELETE RESTRICT,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('model_run', 'recovered', 'manual')),
    idempotency_key TEXT NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    supersedes_annotation_version_id UUID REFERENCES annotation_versions(annotation_version_id) ON DELETE RESTRICT,
    provenance JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(provenance) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(palimpsest_id, annotation_contract_id, revision),
    CHECK (
        (revision = 1 AND supersedes_annotation_version_id IS NULL)
        OR (revision > 1 AND supersedes_annotation_version_id IS NOT NULL)
    )
);

CREATE VIEW annotation_versions_current AS
SELECT DISTINCT ON (version.palimpsest_id, contract.lane_key, contract.version_key)
       version.annotation_version_id,
       version.palimpsest_id,
       contract.lane_key,
       contract.version_key,
       contract.version_label,
       contract.contract_sequence,
       version.revision,
       version.annotation,
       version.labels,
       version.tags,
       version.model_call_receipt_id,
       version.source_kind,
       version.provenance,
       version.created_at
FROM annotation_versions version
JOIN suite_annotation_contract_versions contract USING (annotation_contract_id)
ORDER BY version.palimpsest_id, contract.lane_key, contract.version_key, version.revision DESC;

CREATE TRIGGER trg_suite_annotation_contract_versions_append_only
BEFORE UPDATE OR DELETE ON suite_annotation_contract_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

CREATE TRIGGER trg_annotation_versions_append_only
BEFORE UPDATE OR DELETE ON annotation_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

COMMENT ON TABLE suite_annotation_contract_versions IS
'Registered independent Annotation contracts. A higher sequence is not a prerequisite gate.';

COMMENT ON TABLE annotation_versions IS
'Append-only enhancement versions attached to Father rows. Version families remain parallel and independently queryable.';
