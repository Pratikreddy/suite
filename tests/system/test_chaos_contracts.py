"""Destructive-in-scratch-only recovery checks for durable jobs."""

from __future__ import annotations

import os
import time

import pytest

from backend.db.connection import connect
from backend.db.migrate import apply_migrations, load_migrations
from backend.db.scratch import temporary_scratch_database
from backend.jobs.models import JobValidationError
from backend.jobs.repository import (
    claim_next_job,
    list_job_events,
    release_job_lock,
    submit_job,
)


ADMIN_DSN = os.environ.get("SUITE_TEST_ADMIN_DSN", "")


def _request(key: str) -> dict[str, object]:
    return {
        "idempotency_key": key,
        "job_type": "system.noop",
        "lane": "system_chaos",
        "lock_scope": "lane:system_chaos:job:system.noop",
        "payload": {"proof": "scratch-only"},
        "max_attempts": 3,
        "base_backoff_ms": 10,
        "max_backoff_ms": 20,
        "timeout_seconds": 10,
    }


@pytest.mark.chaos
def test_worker_crash_is_recovered_after_bounded_lease_expiry() -> None:
    assert ADMIN_DSN, "SUITE_TEST_ADMIN_DSN is required"
    with temporary_scratch_database(ADMIN_DSN) as (_database_name, dsn):
        assert apply_migrations(dsn)["applied_now"] == [
            migration.filename for migration in load_migrations()
        ]
        crashed_worker = connect(dsn)
        survivor = connect(dsn)
        try:
            submitted, created = submit_job(
                crashed_worker, _request("system:chaos:worker-crash-0001")
            )
            assert created is True
            first = claim_next_job(
                crashed_worker, worker_id="system-chaos-crashed", lease_seconds=1
            )
            assert first and first["job_id"] == submitted["job_id"]
            assert first["attempt_count"] == 1

            # A process crash drops its PostgreSQL session and therefore its
            # session advisory lock. The durable lease remains until expiry.
            crashed_worker.close()
            time.sleep(1.05)
            recovered = claim_next_job(
                survivor, worker_id="system-chaos-survivor", lease_seconds=2
            )
            assert recovered and recovered["job_id"] == submitted["job_id"]
            assert recovered["attempt_count"] == 2
            assert recovered["status"] == "running"
            events = list_job_events(survivor, submitted["job_id"])
            assert "job.lease_expired" in {row["event_type"] for row in events}
            assert release_job_lock(survivor, recovered["lock_scope"]) is True
        finally:
            if not crashed_worker.closed:
                crashed_worker.close()
            survivor.close()


@pytest.mark.chaos
def test_malformed_and_duplicate_requests_never_create_duplicate_truth() -> None:
    assert ADMIN_DSN, "SUITE_TEST_ADMIN_DSN is required"
    with temporary_scratch_database(ADMIN_DSN) as (_database_name, dsn):
        apply_migrations(dsn)
        connection = connect(dsn)
        try:
            with pytest.raises(JobValidationError, match="invalid idempotency_key"):
                submit_job(connection, {**_request("system:chaos:malformed-0001"), "idempotency_key": "x"})
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM suite_jobs")
                assert cursor.fetchone()[0] == 0
            connection.rollback()

            first, created = submit_job(
                connection, _request("system:chaos:duplicate-retry-0001")
            )
            replay, replay_created = submit_job(
                connection, _request("system:chaos:duplicate-retry-0001")
            )
            assert created is True and replay_created is False
            assert replay["job_id"] == first["job_id"]
            assert len(list_job_events(connection, first["job_id"])) == 1
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*), count(DISTINCT idempotency_key) FROM suite_jobs"
                )
                assert cursor.fetchone() == (1, 1)
            connection.rollback()
        finally:
            connection.close()
