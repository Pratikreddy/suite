-- Media byte receipts stay append-only, but a bad recovered location can be
-- superseded by a later receipt. This keeps the original evidence intact.
ALTER TABLE suite_media_assets
    ADD COLUMN receipt_version INTEGER NOT NULL DEFAULT 1 CHECK (receipt_version > 0),
    ADD COLUMN supersedes_media_asset_id UUID NULL
        REFERENCES suite_media_assets(media_asset_id) ON DELETE RESTRICT;

ALTER TABLE suite_media_assets
    DROP CONSTRAINT suite_media_assets_media_id_key;

ALTER TABLE suite_media_assets
    ADD CONSTRAINT suite_media_assets_media_id_receipt_version_key
        UNIQUE (media_id, receipt_version);

CREATE VIEW suite_media_assets_current AS
SELECT DISTINCT ON (media_id)
       media_asset_id, media_id, storage_ref, content_type, byte_size,
       content_hash, provenance, created_at, receipt_version,
       supersedes_media_asset_id
FROM suite_media_assets
ORDER BY media_id, receipt_version DESC, created_at DESC, media_asset_id DESC;
