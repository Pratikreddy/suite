-- Backup-model Annotation progress must be catalogued before workers emit it.
INSERT INTO suite_job_event_catalog(event_type,simple_name,simple_description) VALUES
('annotation.fragment_fallback','Trying backup annotation model','The primary model failed for one source fragment and the approved backup model is being tried.')
ON CONFLICT (event_type) DO NOTHING;
