-- Human-readable servant catalogue for Kafka/job events. It owns no Mother,
-- Child, or Father identity and stores no business content.
CREATE TABLE suite_job_event_catalog (
    event_type TEXT PRIMARY KEY CHECK (event_type ~ '^[a-z][a-z0-9_.-]+$'),
    simple_name TEXT NOT NULL CHECK (btrim(simple_name) <> ''),
    simple_description TEXT NOT NULL CHECK (btrim(simple_description) <> ''),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO suite_job_event_catalog(event_type,simple_name,simple_description) VALUES
('job.requested','Queued','The work was safely added to the queue.'),
('job.started','Started','The worker started the queued work.'),
('job.succeeded','Finished successfully','The work finished and its database result is ready.'),
('job.retry_scheduled','Will retry','The work paused after a problem and will try again.'),
('job.dead_lettered','Failed and needs review','Automatic retries ended; a person must review it.'),
('job.cancel_requested','Cancellation requested','The worker was asked to stop safely.'),
('job.cancelled','Cancelled','The work stopped without deleting completed database truth.'),
('job.dead_letter_replayed','Queued again','A reviewed failed job was safely queued again.');

CREATE TRIGGER trg_suite_job_event_catalog_append_only
BEFORE UPDATE OR DELETE ON suite_job_event_catalog
FOR EACH ROW EXECUTE FUNCTION suite_servant_append_only();

COMMENT ON TABLE suite_job_event_catalog IS
'Servant: simple labels for every allowed Kafka/job event. No Mother, Child, or Father identity.';
