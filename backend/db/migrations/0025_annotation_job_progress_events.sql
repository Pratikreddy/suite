-- Small durable progress events for the restored Annotation run viewer.
-- These are servant/control evidence only: no Mother, Child, or Father IDs.
INSERT INTO suite_job_event_catalog(event_type,simple_name,simple_description) VALUES
('annotation.item_started','Annotating one item','The Annotation worker started one approved Father packet.'),
('annotation.item_finished','Saved one annotation','One model result and its receipt were saved successfully.');
