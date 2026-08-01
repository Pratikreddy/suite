-- User-approved lane retirements. Registrations remain in Mother as inactive history.
UPDATE suite_data_registry
SET is_active = FALSE,
    rules = rules || '{"retired_by_user":true,"retired_reason":"explicitly unapproved or replaced"}'::jsonb
WHERE is_active AND (
    (registry_level = 'source_lane' AND (child_table, source_lane_id) IN (
        ('finances','finance_new'),
        ('meetings','desktop_new'),
        ('model_gate_receipts','model_provider'),
        ('model_gate_reviews','model_review_api'),
        ('notes','apple_notes'),
        ('repo_checkouts','checkout_worker'),
        ('repo_patterns','pattern_review'),
        ('x','x_new'),
        ('media','media_library'),
        ('media','pratikr_proof'),
        ('media','screenshots'),
        ('youtube','youtube_new'),
        ('youtube','youtube_takeout')
    ))
    OR (registry_level = 'relationship_lane'
        AND child_table = 'suite_relationship_edges'
        AND relationship_lane_id = 'shared_father_edges')
);
