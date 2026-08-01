-- Append-only manual Finance annotations. These are product metadata, not a servant.
CREATE TABLE finance_tag_versions (
    finance_tag_version_id UUID PRIMARY KEY,
    palimpsest_id UUID NOT NULL REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT,
    source_record_id TEXT NOT NULL CHECK (btrim(source_record_id) <> ''),
    version INTEGER NOT NULL CHECK (version > 0),
    tags TEXT[] NOT NULL DEFAULT '{}'::text[],
    actor TEXT NOT NULL CHECK (btrim(actor) <> ''),
    idempotency_key TEXT NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(palimpsest_id, version),
    CHECK (cardinality(tags) <= 100)
);

CREATE VIEW finance_tags_current AS
SELECT DISTINCT ON (palimpsest_id)
       palimpsest_id, source_record_id, version, tags, actor, created_at
FROM finance_tag_versions
ORDER BY palimpsest_id, version DESC;

CREATE TRIGGER trg_finance_tag_versions_append_only
BEFORE UPDATE OR DELETE ON finance_tag_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

COMMENT ON TABLE finance_tag_versions IS
'Append-only human Finance tags. Automatic enhancement remains denied.';
