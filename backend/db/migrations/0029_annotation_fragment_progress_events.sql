-- Fragment-level paid Annotation progress is catalogued before workers emit it.
INSERT INTO suite_job_event_catalog(event_type,simple_name,simple_description) VALUES
('annotation.fragment_finished','Saved one annotation fragment','One lossless source fragment finished and its actual model-call receipt was saved.'),
('annotation.fragment_failed','Annotation fragment failed','One lossless source fragment failed; the failure receipt was saved before retry handling.')
ON CONFLICT (event_type) DO NOTHING;
