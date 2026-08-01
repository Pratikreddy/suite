-- Internal file receipts for Media bytes. Servant only: no Mother/Father/Child identity.
CREATE TABLE suite_media_assets (
    media_asset_id UUID PRIMARY KEY CHECK (substring(media_asset_id::text FROM 15 FOR 1) = '5'),
    media_id UUID NOT NULL UNIQUE REFERENCES media(media_id) ON DELETE RESTRICT,
    storage_ref TEXT NOT NULL CHECK (
        storage_ref ~ '^[a-zA-Z0-9._/-]+$'
        AND storage_ref !~ '(^/|(^|/)[.][.]?(/|$))'
    ),
    content_type TEXT NOT NULL CHECK (content_type ~ '^[a-z0-9.+-]+/[a-zA-Z0-9.+-]+$'),
    byte_size BIGINT NOT NULL CHECK (byte_size >= 0),
    content_hash suite_sha256 NOT NULL,
    provenance suite_json_object NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TRIGGER trg_suite_media_assets_append_only
BEFORE UPDATE OR DELETE ON suite_media_assets
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();
