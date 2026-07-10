-- Operator-approved consumption cleanup: clear destination names, Father-only
-- Tool reads, and retirement of obsolete model/repository paths.
UPDATE suite_data_registry
SET is_active = FALSE,
    rules = rules || '{"retired_by_user":true,"retired_reason":"replaced by clear destination lane"}'::jsonb
WHERE is_active
  AND registry_level = 'consumption_lane'
  AND consumption_lane_id = 'palimpsest_product';

UPDATE suite_data_registry
SET is_active = FALSE,
    rules = rules || '{"retired_by_user":true,"retired_reason":"servant-backed Wallet or removed workflow"}'::jsonb
WHERE is_active
  AND registry_level = 'consumption_lane'
  AND consumption_lane_id IN (
      'model_gate_admin', 'model_gate_review_admin', 'pattern_reuse'
  );

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, consumption_lane_id,
    data_id_column, identity_namespace, cardinality, privacy_default,
    description, rules
) VALUES
('82ce8a47-8f35-5486-bc69-c9f5724a71a0','consumption_lane','palimpsest','ai_chats_tool','palimpsest_id','82ce8a47-8f35-5486-bc69-c9f5724a71a0','many','private','Father data shown in the AI Chats Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.ai_chats","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('c16d24c0-b53d-5ff9-a7bc-7d8f48ca7381','consumption_lane','palimpsest','meetings_tool','palimpsest_id','c16d24c0-b53d-5ff9-a7bc-7d8f48ca7381','many','private','Father data shown in the Meetings Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.meetings","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('9d83be3e-1138-5d29-bf37-210b84882473','consumption_lane','palimpsest','x_tool','palimpsest_id','9d83be3e-1138-5d29-bf37-210b84882473','many','internal','Father data shown in the X Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.x","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('2afbe46d-8568-5e55-b617-e865c4beec2e','consumption_lane','palimpsest','website_events_tool','palimpsest_id','2afbe46d-8568-5e55-b617-e865c4beec2e','many','private','Father data shown in the Website Events Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.website_events","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('f1658791-9b1f-5b7f-9f92-cc2ac660a28b','consumption_lane','palimpsest','finances_tool','palimpsest_id','f1658791-9b1f-5b7f-9f92-cc2ac660a28b','many','private','Father data shown in the Finances Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.finances","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('5e3da4e6-2574-5c43-8dc6-7470668c1028','consumption_lane','palimpsest','media_tool','palimpsest_id','5e3da4e6-2574-5c43-8dc6-7470668c1028','many','private','Father data shown in the Media Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.media","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('5a921ae1-75ef-5cfe-8c80-1bedda719df7','consumption_lane','palimpsest','gmail_tool','palimpsest_id','5a921ae1-75ef-5cfe-8c80-1bedda719df7','many','private','Father data shown in the Gmail Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.gmail","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('af2be7e9-702a-5b44-a984-a1e25224bc68','consumption_lane','palimpsest','whis_tool','palimpsest_id','af2be7e9-702a-5b44-a984-a1e25224bc68','many','private','Father data shown in the Whis Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.whis","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('748d8b24-6262-5ffb-9887-357409adcc3e','consumption_lane','palimpsest','switchboard_tool','palimpsest_id','748d8b24-6262-5ffb-9887-357409adcc3e','many','internal','Father data shown in the Switchboard Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.switchboard","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('3089572f-e178-5ddb-bbfc-c29dce82832a','consumption_lane','palimpsest','notes_tool','palimpsest_id','3089572f-e178-5ddb-bbfc-c29dce82832a','many','private','Father data shown in the Notes Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.notes","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('8f0b85fb-53ad-5065-912b-adbd6a4e7e38','consumption_lane','palimpsest','articles_tool','palimpsest_id','8f0b85fb-53ad-5065-912b-adbd6a4e7e38','many','public_safe','Father data shown in the Articles Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.articles","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('f72e5ebf-7767-5c53-9015-da7fc9a506f5','consumption_lane','palimpsest','maps_tool','palimpsest_id','f72e5ebf-7767-5c53-9015-da7fc9a506f5','many','public_safe','Father data shown in the Maps Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.maps","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('76bbd54f-bad9-5921-9164-a4f909804fce','consumption_lane','palimpsest','charts_tool','palimpsest_id','76bbd54f-bad9-5921-9164-a4f909804fce','many','public_safe','Father data shown in the Charts Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.charts","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb),
('9e753ce4-152e-57a4-8b6c-7610fcea0925','consumption_lane','palimpsest','youtube_tool','palimpsest_id','9e753ce4-152e-57a4-8b6c-7610fcea0925','many','internal','Father data shown in the YouTube Tool.','{"reads":"postgresql.palimpsest","father_only":true,"destination":"tools.youtube","enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb);

INSERT INTO suite_lane_status_versions(
    registry_id, version, operational_status, status_detail, observed_at, metadata
)
SELECT registry_id, 1, 'registered', 'Approved Tool destination.', clock_timestamp(),
       jsonb_build_object('identity_source','suite_data_registry','servant_mints_identity',false)
FROM suite_data_registry
WHERE registry_level='consumption_lane'
  AND child_table='palimpsest'
  AND consumption_lane_id IN (
      'ai_chats_tool','meetings_tool','x_tool','website_events_tool',
      'finances_tool','media_tool','gmail_tool','whis_tool','switchboard_tool',
      'notes_tool','articles_tool','maps_tool','charts_tool','youtube_tool'
  );
