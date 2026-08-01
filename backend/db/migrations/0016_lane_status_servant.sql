-- Operational lane catalogue. Mother keeps every lane identity and rule.
INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, source_lane_id, data_id_column,
    identity_namespace, cardinality, privacy_default, description, rules
) VALUES
('fdb4140a-22d2-5af0-80e6-8fbbcb1294aa','source_lane','youtube','youtube_created','youtube_id','61f9af03-e527-5100-a428-b0c72671dcad','many','internal','Videos created or uploaded by the user, imported from Google Takeout.','{"provider":"google_takeout","youtube_activity":"created","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('9326bbc1-51fd-552e-9137-64a9ce9b3a7e','source_lane','youtube','youtube_watch_history','youtube_id','527c5fe5-14b3-5889-9551-2762258f4c82','many','private','Normal YouTube watch history imported from Google Takeout.','{"provider":"google_takeout","youtube_activity":"watched","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('17e01455-b4d0-5f9a-a0f4-af85a90179bb','source_lane','youtube','youtube_music_history','youtube_id','72614aaa-bc40-5f2f-9772-952e918e49d2','many','private','YouTube Music listening history imported from Google Takeout.','{"provider":"google_takeout","youtube_activity":"music","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb);

CREATE TABLE suite_lane_status_versions (
    registry_id UUID NOT NULL
        REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK (version >= 1),
    operational_status TEXT NOT NULL CHECK (
        operational_status IN ('registered', 'configured', 'unconfigured', 'running', 'degraded', 'disabled')
    ),
    status_detail TEXT NOT NULL DEFAULT '',
    observed_at TIMESTAMPTZ NOT NULL,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    supersedes_version INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (registry_id, version),
    CONSTRAINT suite_lane_status_version_shape CHECK (
        (version = 1 AND supersedes_version IS NULL)
        OR (version > 1 AND supersedes_version = version - 1)
    ),
    CONSTRAINT suite_lane_status_mother_lane_fk FOREIGN KEY (registry_id, supersedes_version)
        REFERENCES suite_lane_status_versions(registry_id, version) ON DELETE RESTRICT
);

CREATE TRIGGER trg_suite_lane_status_versions_append_only
BEFORE UPDATE OR DELETE ON suite_lane_status_versions
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

INSERT INTO suite_lane_status_versions(
    registry_id, version, operational_status, status_detail, observed_at, metadata
)
SELECT registry_id, 1, 'registered', 'Registered in Mother.', clock_timestamp(),
       jsonb_build_object('identity_source', 'suite_data_registry', 'servant_mints_identity', false)
FROM suite_data_registry
WHERE is_active
  AND registry_level IN ('source_lane', 'consumption_lane', 'relationship_lane');

CREATE VIEW suite_lane_status_current AS
SELECT DISTINCT ON (status.registry_id)
       status.registry_id,
       mother.registry_level AS lane_class,
       mother.child_table,
       COALESCE(mother.source_lane_id, mother.consumption_lane_id, mother.relationship_lane_id) AS lane_id,
       mother.is_active AS mother_active,
       status.version,
       status.operational_status,
       status.status_detail,
       status.observed_at,
       status.metadata
FROM suite_lane_status_versions status
JOIN suite_data_registry mother USING(registry_id)
WHERE mother.is_active
ORDER BY status.registry_id, status.version DESC;
