from __future__ import annotations

import hashlib
import os
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.ids import palimpsest_id, registry_id, stable_uuid
from backend.db.migrate import MIGRATIONS_DIR, apply_migrations, verify_database
from backend.db.scratch import temporary_scratch_database
from backend.jobs.broker import BrokerError, RpkBroker
from backend.jobs.models import PRODUCTION_CONSUMER_GROUP, retry_backoff_ms
from backend.jobs.repository import (
    OUTBOX_INLINE_RESULT_MAX_BYTES,
    JobConflictError,
    _event_result,
    accept_broker_message,
    cancel_job,
    claim_next_job,
    dispatch_outbox,
    finish_job_failure,
    finish_job_success,
    get_job,
    list_job_events,
    release_job_lock,
    replay_dead_letter,
    replay_outbox,
    submit_job,
)
from backend.jobs.worker import BUILTIN_HANDLERS, run_one
from backend.search.cache import RedisClient, search_with_cache
from backend.search.father import father_search_generation, search_father
from backend.search.rag import OFFLINE_RAG_VERSION, retrieve_offline


ADMIN_DSN = os.environ.get("SUITE_TEST_ADMIN_DSN", "")


@contextmanager
def task10_database(tmp_path: Path):
    migrations = tmp_path / f"task10-migrations-{uuid.uuid4().hex}"
    migrations.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= 7:
            shutil.copy2(path, migrations / path.name)
    with temporary_scratch_database(ADMIN_DSN) as (_name, dsn):
        applied = apply_migrations(dsn, migrations)
        assert [item[:4] for item in applied["applied_now"]] == [f"{value:04d}" for value in range(1, 8)]
        assert all(verify_database(dsn, migrations)["checks"].values())
        yield dsn, migrations


def job_request(key: str, **overrides):
    value = {
        "idempotency_key": key,
        "job_type": "system.noop",
        "lane": "runtime_test",
        "lock_scope": "lane:runtime_test:job:system.noop",
        "payload": {"value": 1},
        "max_attempts": 2,
        "base_backoff_ms": 10,
        "max_backoff_ms": 20,
        "timeout_seconds": 10,
    }
    value.update(overrides)
    return value


def _insert_search_fathers(connection) -> dict[str, str]:
    row_registry = registry_id("row_type", "search_fixture", "note")
    notes_source = registry_id("source_lane", "search_fixture", "notes")
    other_source = registry_id("source_lane", "search_fixture", "other")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO suite_data_registry(
                registry_id, registry_level, child_table, row_type, data_id_column,
                identity_namespace, privacy_default, description
            ) VALUES (%s, 'row_type', 'search_fixture', 'note', 'note_id', %s, 'public_safe', 'search test')
            """,
            (row_registry, stable_uuid("namespace", "search_fixture", "row")),
        )
        for lane, source_id in (("notes", notes_source), ("other", other_source)):
            cursor.execute(
                """
                INSERT INTO suite_data_registry(
                    registry_id, registry_level, child_table, source_lane_id, data_id_column,
                    identity_namespace, privacy_default, description
                ) VALUES (%s, 'source_lane', 'search_fixture', %s, 'note_id', %s, 'public_safe', 'search test')
                """,
                (source_id, lane, stable_uuid("namespace", "search_fixture", lane)),
            )
        identifiers: dict[str, str] = {}
        rows = (
            ("internal", notes_source, "notes", "note", "Aurora internal guide", "internal", "active", "2026-07-10T00:00:00Z"),
            ("private", notes_source, "notes", "note", "Aurora private diary", "private", "active", "2026-07-10T00:00:01Z"),
            ("public", other_source, "other", "article", "Aurora public article", "public_safe", "active", "2026-07-10T00:00:02Z"),
            ("superseded", notes_source, "notes", "note", "Aurora old draft", "internal", "superseded", "2026-07-10T00:00:03Z"),
        )
        for key, source_registry, source_system, kind, title, privacy, state, event_at in rows:
            stable_id = f"search-{key}"
            father_id = palimpsest_id(row_registry, source_registry, stable_id)
            digest = hashlib.sha256(title.encode()).hexdigest()
            cursor.execute(
                """
                INSERT INTO palimpsest(
                    palimpsest_id, row_type_registry_id, source_lane_registry_id,
                    type_stable_id, kind, title, summary, body_text, state,
                    source_system, source_record_id, event_at, captured_at,
                    privacy_level, content_hash, metadata
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, 'offline aurora retrieval',
                        'aurora memory and search evidence', %s, %s, %s, %s,
                        %s, %s, %s, '{"projection_status":"accepted"}'::jsonb
                )
                """,
                (
                    father_id,
                    row_registry,
                    source_registry,
                    stable_id,
                    kind,
                    title,
                    state,
                    source_system,
                    stable_id,
                    event_at,
                    event_at,
                    privacy,
                    digest,
                ),
            )
            identifiers[key] = str(father_id)
    connection.commit()
    return identifiers


class FailingPublisher:
    def publish(self, **_kwargs):
        raise RuntimeError("broker unavailable for test")


class MemoryPublisher:
    def __init__(self):
        self.envelopes = []

    def publish(self, **kwargs):
        self.envelopes.append(dict(kwargs))
        return {"partition": 0, "offset": len(self.envelopes) - 1}


def test_oversized_job_result_keeps_postgres_truth_and_publishes_compact_pointer() -> None:
    result = {
        "schema_version": "suite-annotation-quote-v1",
        "lane": "x",
        "cache_namespace": "annotations",
        "priced_rows": 1_742,
        "recommended_budget_usd": 7.25,
        "provider_call_made": False,
        "father_ids": [str(uuid.uuid4()) for _ in range(100)],
        "rows": [{"packet": "x" * 5_000} for _ in range(100)],
    }
    compact = _event_result(result)
    assert compact["result_stored_in_postgres"] is True
    assert compact["result_truncated_for_broker"] is True
    assert compact["result_bytes"] > OUTBOX_INLINE_RESULT_MAX_BYTES
    assert compact["priced_rows"] == 1_742
    assert compact["father_ids"] == result["father_ids"]
    assert "rows" not in compact
    assert len(str(compact).encode("utf-8")) < OUTBOX_INLINE_RESULT_MAX_BYTES


def test_small_job_result_is_published_unchanged() -> None:
    result = {"cache_namespace": "annotations", "father_ids": [str(uuid.uuid4())]}
    assert _event_result(result) == result


def test_retry_policy_and_production_consumer_guard() -> None:
    job_id = stable_uuid("test.job", "retry")
    assert retry_backoff_ms(job_id, 1, 100, 1000) >= 100
    assert retry_backoff_ms(job_id, 2, 100, 1000) >= 200
    broker = RpkBroker(timeout_seconds=1)
    with pytest.raises(BrokerError, match="never join"):
        broker.consume_one_test(topic="suite.test.guard", group=PRODUCTION_CONSUMER_GROUP)


@pytest.mark.skipif(not ADMIN_DSN, reason="SUITE_TEST_ADMIN_DSN is required")
def test_postgres_job_lifecycle_outbox_lock_cancel_retry_and_replay(tmp_path: Path) -> None:
    with task10_database(tmp_path) as (dsn, _migrations):
        first_connection = connect(dsn)
        second_connection = connect(dsn)
        try:
            submitted, created = submit_job(first_connection, job_request("test:job:outbox-0001"))
            replayed, replay_created = submit_job(
                first_connection, job_request("test:job:outbox-0001")
            )
            assert created is True and replay_created is False
            assert replayed["job_id"] == submitted["job_id"]
            with pytest.raises(JobConflictError, match="different job request"):
                submit_job(
                    first_connection,
                    job_request("test:job:outbox-0001", payload={"value": 999}),
                )

            with first_connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE suite_job_outbox SET max_delivery_attempts = 1 WHERE job_id = %s",
                    (submitted["job_id"],),
                )
            first_connection.commit()
            failed_delivery = dispatch_outbox(first_connection, FailingPublisher(), limit=1)
            assert failed_delivery["dead_letter"] == 1
            with first_connection.cursor() as cursor:
                cursor.execute(
                    "SELECT outbox_id, envelope FROM suite_job_outbox WHERE job_id = %s ORDER BY sequence LIMIT 1",
                    (submitted["job_id"],),
                )
                outbox_id, envelope = cursor.fetchone()
            first_connection.rollback()
            replay_outbox(first_connection, outbox_id)
            publisher = MemoryPublisher()
            delivered = dispatch_outbox(first_connection, publisher, limit=1)
            assert delivered["delivered"] == 1
            assert accept_broker_message(
                first_connection,
                envelope=envelope,
                topic="suite.actions.events",
                consumer_group="suite-test-inbox-once",
                partition=0,
                offset=1,
            ) is True
            assert accept_broker_message(
                first_connection,
                envelope=envelope,
                topic="suite.actions.events",
                consumer_group="suite-test-inbox-once",
                partition=0,
                offset=1,
            ) is False
            outbox_job_state, outbox_job_cancelled = cancel_job(
                first_connection,
                job_id_value=submitted["job_id"],
                reason="outbox lifecycle proof complete",
            )
            assert outbox_job_cancelled is True
            assert outbox_job_state["status"] == "cancelled"

            cancellation_job, _ = submit_job(
                first_connection, job_request("test:job:cancellation-0001")
            )
            claimed = claim_next_job(first_connection, worker_id="worker-one", lease_seconds=2)
            assert claimed and claimed["job_id"] == cancellation_job["job_id"]
            assert claim_next_job(second_connection, worker_id="worker-two", lease_seconds=2) is None
            cancel_state, changed = cancel_job(
                second_connection,
                job_id_value=claimed["job_id"],
                reason="operator cancelled test",
            )
            assert changed is True and cancel_state["status"] == "cancel_requested"
            cancelled = finish_job_success(
                first_connection,
                job_id_value=claimed["job_id"],
                lease_token_value=claimed["lease_token"],
                worker_id="worker-one",
                result={"should_not_win": True},
            )
            assert cancelled["status"] == "cancelled"
            assert release_job_lock(first_connection, claimed["lock_scope"]) is True

            failure_job, _ = submit_job(
                first_connection,
                job_request("test:job:dead-letter-0001", base_backoff_ms=10, max_backoff_ms=10),
            )
            attempt_one = claim_next_job(first_connection, worker_id="worker-one", lease_seconds=1)
            assert attempt_one and attempt_one["job_id"] == failure_job["job_id"]
            retrying = finish_job_failure(
                first_connection,
                job_id_value=attempt_one["job_id"],
                lease_token_value=attempt_one["lease_token"],
                worker_id="worker-one",
                error_text="first bounded failure",
            )
            assert retrying["status"] == "retry_wait"
            release_job_lock(first_connection, attempt_one["lock_scope"])
            time.sleep(0.03)
            attempt_two = claim_next_job(first_connection, worker_id="worker-one", lease_seconds=1)
            assert attempt_two and attempt_two["attempt_count"] == 2
            dead = finish_job_failure(
                first_connection,
                job_id_value=attempt_two["job_id"],
                lease_token_value=attempt_two["lease_token"],
                worker_id="worker-one",
                error_text="second terminal failure",
            )
            assert dead["status"] == "dead_letter"
            release_job_lock(first_connection, attempt_two["lock_scope"])
            replay_job, replay_was_created = replay_dead_letter(
                first_connection,
                job_id_value=dead["job_id"],
                replay_key="operator:replay:0001",
            )
            assert replay_was_created is True
            assert replay_job["replay_of_job_id"] == dead["job_id"]
            replay_state, replay_cancelled = cancel_job(
                first_connection,
                job_id_value=replay_job["job_id"],
                reason="dead-letter replay proof complete",
            )
            assert replay_cancelled is True
            assert replay_state["status"] == "cancelled"

            events = list_job_events(first_connection, dead["job_id"])
            assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
            assert "job.dead_lettered" in {event["event_type"] for event in events}
            with pytest.raises(Exception):
                with first_connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE suite_job_events SET event_type='job.tampered' WHERE event_id=%s",
                        (events[0]["event_id"],),
                    )
            first_connection.rollback()

            noop_job, _ = submit_job(first_connection, job_request("test:job:worker-noop-0001"))
            run_result = run_one(
                first_connection,
                handlers=BUILTIN_HANDLERS,
                worker_id="worker-noop",
                lease_seconds=2,
            )
            assert run_result["status"] == "succeeded"
            assert get_job(first_connection, noop_job["job_id"])["attempt_count"] == 1
        finally:
            first_connection.close()
            second_connection.close()


@pytest.mark.skipif(not ADMIN_DSN, reason="SUITE_TEST_ADMIN_DSN is required")
def test_father_search_redis_fallback_staleness_and_offline_rag(tmp_path: Path) -> None:
    redis = RedisClient(timeout_seconds=1)
    assert redis.ping() is True
    keys: set[str] = set()
    with task10_database(tmp_path) as (dsn, _migrations):
        connection = connect(dsn)
        try:
            identifiers = _insert_search_fathers(connection)
            direct = search_father(
                connection,
                "aurora",
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
            )
            assert [row["palimpsest_id"] for row in direct["results"]] == [identifiers["internal"]]
            assert direct["accepted_only"] is True

            first = search_with_cache(
                connection,
                "aurora",
                redis_client=redis,
                ttl_seconds=60,
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
            )
            keys.add(first["cache"]["key"])
            assert first["cache"]["status"] == "postgres_fallback_miss"
            second = search_with_cache(
                connection,
                "aurora",
                redis_client=redis,
                ttl_seconds=60,
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
            )
            assert second["cache"]["status"] == "hit"

            old_generation = father_search_generation(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE palimpsest SET summary = summary || ' refreshed',
                        content_hash = %s
                    WHERE palimpsest_id = %s
                    """,
                    (hashlib.sha256(b"refreshed").hexdigest(), identifiers["internal"]),
                )
            connection.commit()
            assert father_search_generation(connection) > old_generation
            after_change = search_with_cache(
                connection,
                "aurora",
                redis_client=redis,
                ttl_seconds=60,
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
            )
            keys.add(after_change["cache"]["key"])
            assert after_change["cache"]["status"] == "postgres_fallback_miss"
            assert after_change["cache"]["key"] != first["cache"]["key"]

            outage = search_with_cache(
                connection,
                "aurora",
                redis_client=RedisClient(port=1, timeout_seconds=0.1),
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
            )
            assert outage["cache"]["status"] == "postgres_fallback_unavailable"
            assert [row["privacy_level"] for row in outage["results"]] == ["internal"]
            recovered = search_with_cache(
                connection,
                "aurora",
                redis_client=redis,
                ttl_seconds=60,
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
            )
            assert recovered["cache"]["status"] == "hit"

            rag = retrieve_offline(
                connection,
                "aurora memory",
                privacy_levels=("internal",),
                source_systems=("notes",),
                kinds=("note",),
                embedding_adapter=lambda _query, _rows: (_ for _ in ()).throw(
                    RuntimeError("optional adapter offline")
                ),
            )
            assert rag["retrieval_version"] == OFFLINE_RAG_VERSION
            assert rag["network_used"] is False and rag["paid_embeddings_used"] is False
            assert rag["optional_adapter"]["status"] == "failed_offline_fallback"
            assert [row["palimpsest_id"] for row in rag["results"]] == [identifiers["internal"]]
            assert all(row["privacy_level"] == "internal" for row in rag["results"])
        finally:
            connection.close()
            for key in keys:
                try:
                    redis.delete(key)
                except Exception:
                    pass


@pytest.mark.skipif(
    not ADMIN_DSN or shutil.which("docker") is None,
    reason="PostgreSQL and Docker Redpanda are required",
)
def test_real_redpanda_unique_topic_group_outage_and_recovery(tmp_path: Path) -> None:
    suffix = uuid.uuid4().hex
    topic = f"suite.test.jobs.{suffix}"
    group = f"suite-test-jobs-{suffix}"
    broker = RpkBroker(timeout_seconds=5)
    broker.create_test_topic(topic)
    try:
        with task10_database(tmp_path) as (dsn, _migrations):
            connection = connect(dsn)
            try:
                job, _ = submit_job(
                    connection,
                    job_request(f"test:job:broker:{suffix}"),
                    topic=topic,
                )
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT envelope FROM suite_job_outbox WHERE job_id=%s ORDER BY sequence LIMIT 1",
                        (job["job_id"],),
                    )
                    envelope = cursor.fetchone()[0]
                connection.rollback()
                outage = RpkBroker(brokers="127.0.0.1:1", timeout_seconds=1)
                with pytest.raises(BrokerError):
                    outage.publish(topic=topic, key=str(job["job_id"]), envelope=envelope)
                delivered = dispatch_outbox(connection, broker, limit=1)
                assert delivered["delivered"] == 1
                consumed = broker.consume_one_test(topic=topic, group=group)
                assert consumed["envelope"]["job_id"] == str(job["job_id"])
                assert accept_broker_message(
                    connection,
                    envelope=consumed["envelope"],
                    topic=topic,
                    consumer_group=group,
                    partition=consumed["partition"],
                    offset=consumed["offset"],
                ) is True
            finally:
                connection.close()
    finally:
        try:
            broker.delete_test_group(group)
        finally:
            broker.delete_test_topic(topic)
