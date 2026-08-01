-- Production job orchestration and Father-search cache generation.
-- Postgres is truth; Redpanda and Redis remain derived delivery/read layers.

CREATE TYPE suite_job_state AS ENUM (
    'queued', 'running', 'retry_wait', 'cancel_requested',
    'succeeded', 'cancelled', 'dead_letter'
);
CREATE TYPE suite_job_attempt_state AS ENUM (
    'running', 'succeeded', 'retry_scheduled',
    'cancelled', 'dead_lettered', 'abandoned'
);
CREATE TYPE suite_job_outbox_state AS ENUM (
    'pending', 'retry_wait', 'delivered', 'dead_letter'
);

CREATE TABLE suite_jobs (
    job_id UUID PRIMARY KEY CHECK (
        job_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(job_id::text FROM 15 FOR 1) = '5'
    ),
    idempotency_key TEXT NOT NULL UNIQUE CHECK (
        idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$'
    ),
    request_hash suite_sha256 NOT NULL,
    job_type TEXT NOT NULL CHECK (job_type ~ '^[a-z][a-z0-9_.-]{1,119}$'),
    lane TEXT NOT NULL CHECK (lane ~ '^[a-z][a-z0-9_.-]{1,119}$'),
    lock_scope TEXT NOT NULL CHECK (
        lock_scope ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{7,239}$'
    ),
    payload suite_json_object NOT NULL,
    status suite_job_state NOT NULL DEFAULT 'queued',
    priority SMALLINT NOT NULL DEFAULT 100 CHECK (priority BETWEEN 0 AND 1000),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
    base_backoff_ms INTEGER NOT NULL DEFAULT 1000 CHECK (
        base_backoff_ms BETWEEN 10 AND 3600000
    ),
    max_backoff_ms INTEGER NOT NULL DEFAULT 60000 CHECK (
        max_backoff_ms BETWEEN 10 AND 86400000
        AND max_backoff_ms >= base_backoff_ms
    ),
    timeout_seconds INTEGER NOT NULL DEFAULT 300 CHECK (
        timeout_seconds BETWEEN 1 AND 86400
    ),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    lease_owner TEXT NOT NULL DEFAULT '',
    lease_token UUID CHECK (
        lease_token IS NULL OR (
            lease_token <> '00000000-0000-0000-0000-000000000000'::uuid
            AND substring(lease_token::text FROM 15 FOR 1) = '5'
        )
    ),
    lease_expires_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,
    cancel_requested_at TIMESTAMPTZ,
    cancel_reason TEXT NOT NULL DEFAULT '',
    dead_lettered_at TIMESTAMPTZ,
    dead_letter_reason TEXT NOT NULL DEFAULT '',
    replay_of_job_id UUID REFERENCES suite_jobs(job_id) ON DELETE RESTRICT,
    result suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    last_error TEXT NOT NULL DEFAULT '',
    event_sequence INTEGER NOT NULL DEFAULT 0 CHECK (event_sequence >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT suite_jobs_attempt_limit CHECK (attempt_count <= max_attempts),
    CONSTRAINT suite_jobs_lease_shape CHECK (
        (
            status IN ('running', 'cancel_requested')
            AND lease_owner <> '' AND lease_token IS NOT NULL
            AND lease_expires_at IS NOT NULL AND heartbeat_at IS NOT NULL
            AND attempt_count > 0
        )
        OR (
            status NOT IN ('running', 'cancel_requested')
            AND lease_owner = '' AND lease_token IS NULL
            AND lease_expires_at IS NULL AND heartbeat_at IS NULL
        )
    ),
    CONSTRAINT suite_jobs_terminal_shape CHECK (
        (
            status IN ('succeeded', 'cancelled', 'dead_letter')
            AND completed_at IS NOT NULL
        )
        OR (status NOT IN ('succeeded', 'cancelled', 'dead_letter') AND completed_at IS NULL)
    ),
    CONSTRAINT suite_jobs_cancel_shape CHECK (
        (status IN ('cancel_requested', 'cancelled') AND cancel_requested_at IS NOT NULL AND cancel_reason <> '')
        OR (status NOT IN ('cancel_requested', 'cancelled'))
    ),
    CONSTRAINT suite_jobs_dead_letter_shape CHECK (
        (status = 'dead_letter' AND dead_lettered_at IS NOT NULL AND dead_letter_reason <> '')
        OR (status <> 'dead_letter' AND dead_lettered_at IS NULL AND dead_letter_reason = '')
    )
);

CREATE TABLE suite_job_attempts (
    attempt_id UUID PRIMARY KEY CHECK (
        attempt_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(attempt_id::text FROM 15 FOR 1) = '5'
    ),
    job_id UUID NOT NULL REFERENCES suite_jobs(job_id) ON DELETE RESTRICT,
    attempt_number INTEGER NOT NULL CHECK (attempt_number > 0),
    lease_token UUID NOT NULL UNIQUE CHECK (
        lease_token <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(lease_token::text FROM 15 FOR 1) = '5'
    ),
    worker_id TEXT NOT NULL CHECK (
        worker_id ~ '^[A-Za-z0-9][A-Za-z0-9._:@/-]{2,159}$'
    ),
    status suite_job_attempt_state NOT NULL DEFAULT 'running',
    started_at TIMESTAMPTZ NOT NULL,
    heartbeat_at TIMESTAMPTZ NOT NULL,
    lease_expires_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    result suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    error_text TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_job_attempt_number UNIQUE (job_id, attempt_number),
    CONSTRAINT suite_job_attempt_time CHECK (
        heartbeat_at >= started_at
        AND lease_expires_at >= heartbeat_at
        AND (finished_at IS NULL OR finished_at >= started_at)
    ),
    CONSTRAINT suite_job_attempt_finish_shape CHECK (
        (status = 'running' AND finished_at IS NULL)
        OR (status <> 'running' AND finished_at IS NOT NULL)
    ),
    CONSTRAINT suite_job_attempt_error_shape CHECK (
        status NOT IN ('retry_scheduled', 'dead_lettered', 'abandoned') OR error_text <> ''
    )
);

CREATE TABLE suite_job_events (
    event_id UUID PRIMARY KEY CHECK (
        event_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(event_id::text FROM 15 FOR 1) = '5'
    ),
    job_id UUID NOT NULL REFERENCES suite_jobs(job_id) ON DELETE RESTRICT,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    event_type TEXT NOT NULL CHECK (event_type ~ '^[a-z][a-z0-9_.-]{1,119}$'),
    attempt_number INTEGER CHECK (attempt_number IS NULL OR attempt_number > 0),
    payload suite_json_object NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_job_event_sequence UNIQUE (job_id, sequence)
);

CREATE TABLE suite_job_outbox (
    outbox_id UUID PRIMARY KEY CHECK (
        outbox_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(outbox_id::text FROM 15 FOR 1) = '5'
    ),
    event_id UUID NOT NULL UNIQUE REFERENCES suite_job_events(event_id) ON DELETE RESTRICT,
    job_id UUID NOT NULL REFERENCES suite_jobs(job_id) ON DELETE RESTRICT,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    topic TEXT NOT NULL CHECK (topic ~ '^[A-Za-z0-9][A-Za-z0-9._-]{2,199}$'),
    message_key TEXT NOT NULL CHECK (btrim(message_key) <> ''),
    envelope suite_json_object NOT NULL,
    state suite_job_outbox_state NOT NULL DEFAULT 'pending',
    delivery_attempts INTEGER NOT NULL DEFAULT 0 CHECK (delivery_attempts >= 0),
    max_delivery_attempts INTEGER NOT NULL DEFAULT 20 CHECK (
        max_delivery_attempts BETWEEN 1 AND 100
    ),
    available_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    last_error TEXT NOT NULL DEFAULT '',
    broker_partition INTEGER,
    broker_offset BIGINT,
    delivered_at TIMESTAMPTZ,
    dead_lettered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_job_outbox_order UNIQUE (job_id, sequence),
    CONSTRAINT suite_job_outbox_delivery_shape CHECK (
        (
            state = 'delivered' AND delivered_at IS NOT NULL
            AND last_error = '' AND dead_lettered_at IS NULL
        )
        OR (
            state = 'dead_letter' AND dead_lettered_at IS NOT NULL
            AND last_error <> '' AND delivered_at IS NULL
        )
        OR (
            state IN ('pending', 'retry_wait')
            AND delivered_at IS NULL AND dead_lettered_at IS NULL
        )
    )
);

CREATE TABLE suite_job_inbox (
    outbox_id UUID PRIMARY KEY CHECK (
        outbox_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND substring(outbox_id::text FROM 15 FOR 1) = '5'
    ),
    event_id UUID NOT NULL,
    job_id UUID NOT NULL REFERENCES suite_jobs(job_id) ON DELETE RESTRICT,
    message_hash suite_sha256 NOT NULL,
    topic TEXT NOT NULL CHECK (topic ~ '^[A-Za-z0-9][A-Za-z0-9._-]{2,199}$'),
    consumer_group TEXT NOT NULL CHECK (btrim(consumer_group) <> ''),
    broker_partition INTEGER,
    broker_offset BIGINT,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE suite_father_search_state (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    generation BIGINT NOT NULL DEFAULT 1 CHECK (generation > 0),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO suite_father_search_state(singleton, generation) VALUES (TRUE, 1);

CREATE INDEX ix_suite_jobs_claim
    ON suite_jobs(status, next_attempt_at, priority, created_at, job_id)
    WHERE status IN ('queued', 'retry_wait');
CREATE INDEX ix_suite_jobs_lease
    ON suite_jobs(lease_expires_at, job_id)
    WHERE status IN ('running', 'cancel_requested');
CREATE INDEX ix_suite_jobs_type_status ON suite_jobs(job_type, lane, status, created_at DESC);
CREATE INDEX ix_suite_jobs_replay ON suite_jobs(replay_of_job_id) WHERE replay_of_job_id IS NOT NULL;
CREATE INDEX ix_suite_job_attempts_job ON suite_job_attempts(job_id, attempt_number DESC);
CREATE INDEX ix_suite_job_events_job ON suite_job_events(job_id, sequence);
CREATE INDEX ix_suite_job_events_type ON suite_job_events(event_type, created_at DESC);
CREATE INDEX ix_suite_job_outbox_dispatch
    ON suite_job_outbox(state, available_at, job_id, sequence)
    WHERE state IN ('pending', 'retry_wait');
CREATE INDEX ix_suite_job_inbox_job ON suite_job_inbox(job_id, received_at DESC);

CREATE FUNCTION suite_validate_job_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.job_id <> OLD.job_id
       OR NEW.idempotency_key <> OLD.idempotency_key
       OR NEW.request_hash <> OLD.request_hash
       OR NEW.job_type <> OLD.job_type
       OR NEW.lane <> OLD.lane
       OR NEW.lock_scope <> OLD.lock_scope
       OR NEW.payload <> OLD.payload
       OR NEW.replay_of_job_id IS DISTINCT FROM OLD.replay_of_job_id THEN
        RAISE EXCEPTION 'immutable job request identity cannot be changed'
            USING ERRCODE = '55000';
    END IF;
    IF NEW.attempt_count < OLD.attempt_count OR NEW.event_sequence < OLD.event_sequence THEN
        RAISE EXCEPTION 'job attempt/event counters cannot move backwards'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.status <> OLD.status AND NOT (
        (OLD.status = 'queued' AND NEW.status IN ('running', 'cancelled'))
        OR (OLD.status = 'retry_wait' AND NEW.status IN ('running', 'cancelled'))
        OR (OLD.status = 'running' AND NEW.status IN (
            'cancel_requested', 'succeeded', 'retry_wait', 'dead_letter'
        ))
        OR (OLD.status = 'cancel_requested' AND NEW.status IN ('cancelled', 'dead_letter'))
    ) THEN
        RAISE EXCEPTION 'invalid job transition % -> %', OLD.status, NEW.status
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION suite_validate_job_attempt_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.attempt_id <> OLD.attempt_id
       OR NEW.job_id <> OLD.job_id
       OR NEW.attempt_number <> OLD.attempt_number
       OR NEW.lease_token <> OLD.lease_token
       OR NEW.worker_id <> OLD.worker_id
       OR NEW.started_at <> OLD.started_at THEN
        RAISE EXCEPTION 'immutable job-attempt identity cannot be changed'
            USING ERRCODE = '55000';
    END IF;
    IF OLD.status <> 'running' THEN
        RAISE EXCEPTION 'finished job attempts are immutable' USING ERRCODE = '55000';
    END IF;
    IF NEW.status NOT IN (
        'running', 'succeeded', 'retry_scheduled',
        'cancelled', 'dead_lettered', 'abandoned'
    ) THEN
        RAISE EXCEPTION 'invalid job-attempt transition' USING ERRCODE = '23514';
    END IF;
    IF NEW.heartbeat_at < OLD.heartbeat_at OR NEW.lease_expires_at < NEW.heartbeat_at THEN
        RAISE EXCEPTION 'job-attempt heartbeat/lease moved backwards'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION suite_reject_append_only_job_row()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is append-only; % is forbidden', TG_TABLE_NAME, TG_OP
        USING ERRCODE = '55000';
END;
$$;

CREATE FUNCTION suite_bump_father_search_generation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE suite_father_search_state
    SET generation = generation + 1, changed_at = clock_timestamp()
    WHERE singleton;
    RETURN COALESCE(NEW, OLD);
END;
$$;

CREATE TRIGGER trg_suite_jobs_transition
BEFORE UPDATE ON suite_jobs
FOR EACH ROW EXECUTE FUNCTION suite_validate_job_transition();
CREATE TRIGGER trg_suite_jobs_updated_at
BEFORE UPDATE ON suite_jobs
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE TRIGGER trg_suite_job_attempt_transition
BEFORE UPDATE ON suite_job_attempts
FOR EACH ROW EXECUTE FUNCTION suite_validate_job_attempt_transition();
CREATE TRIGGER trg_suite_job_attempt_updated_at
BEFORE UPDATE ON suite_job_attempts
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE TRIGGER trg_suite_job_events_append_only
BEFORE UPDATE OR DELETE ON suite_job_events
FOR EACH ROW EXECUTE FUNCTION suite_reject_append_only_job_row();
CREATE TRIGGER trg_suite_job_inbox_append_only
BEFORE UPDATE OR DELETE ON suite_job_inbox
FOR EACH ROW EXECUTE FUNCTION suite_reject_append_only_job_row();
CREATE TRIGGER trg_suite_job_outbox_updated_at
BEFORE UPDATE ON suite_job_outbox
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

CREATE TRIGGER trg_suite_father_search_generation
AFTER INSERT OR UPDATE OR DELETE ON palimpsest
FOR EACH STATEMENT EXECUTE FUNCTION suite_bump_father_search_generation();
