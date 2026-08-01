-- Simple names for the X run-all dispatcher. These are servant job events;
-- they do not receive Mother, Child, or Father identities.
INSERT INTO suite_job_event_catalog(event_type,simple_name,simple_description) VALUES
('annotation.campaign_started','Preparing all X annotations','The confirmed X campaign started creating one bounded job per pending Father.'),
('annotation.campaign_queued','Queued X annotation jobs','The campaign queued another confirmed block of one-Father X annotation jobs.')
ON CONFLICT (event_type) DO NOTHING;
