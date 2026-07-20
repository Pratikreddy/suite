"""Transactional PostgreSQL job truth, attempts, events, outbox, and inbox."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Mapping, Protocol
from uuid import UUID

from .models import (
    DEFAULT_TOPIC,
    EVENT_SCHEMA_VERSION,
    OUTBOX_SCHEMA_VERSION,
    JobRequest,
    JobValidationError,
    canonical_json,
    job_attempt_id,
    job_event_id,
    job_lease_token,
    job_outbox_id,
    replay_idempotency_key,
    retry_backoff_ms,
    sha256_payload,
    validate_worker_id,
)


TERMINAL_STATES = frozenset({"succeeded", "cancelled", "dead_letter"})
OUTBOX_INLINE_RESULT_MAX_BYTES = 240_000


class JobDatabaseError(RuntimeError):
    pass


class JobConflictError(JobDatabaseError):
    pass


def _event_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """Keep full job truth in PostgreSQL and publish only a bounded event copy.

    Large no-spend quotes contain one receipt row per Father item and can exceed
    the brokers message limit.  Kafka needs the completion signal and cache
    invalidation fields, not a second durable copy of the full result.
    """

    full = dict(result)
    encoded = canonical_json(full).encode("utf-8")
    if len(encoded) <= OUTBOX_INLINE_RESULT_MAX_BYTES:
        return full

    scalar_keys = (
        "schema_version",
        "cache_namespace",
        "lane",
        "version",
        "annotated",
        "spend_usd",
        "quote_id",
        "requested_rows",
        "priced_rows",
        "projected_total_usd",
        "likely_total_usd",
        "maximum_total_usd",
        "recommended_budget_usd",
        "provider_call_made",
        "ready",
        "status",
    )
    compact = {key: full[key] for key in scalar_keys if key in full}
    father_ids = full.get("father_ids")
    if isinstance(father_ids, (list, tuple)):
        compact["father_ids"] = [str(value) for value in father_ids]
    blockers = full.get("blockers")
    if isinstance(blockers, (list, tuple)):
        compact["blockers"] = [str(value) for value in blockers[:25]]
        compact["blocker_count"] = len(blockers)
    compact.update({
        "result_stored_in_postgres": True,
        "result_truncated_for_broker": True,
        "result_bytes": len(encoded),
        "result_sha256": sha256_payload(full),
    })
    return compact


class OutboxPublisher(Protocol):
    def publish(self, *, topic: str, key: str, envelope: Mapping[str, Any]) -> Mapping[str, Any]: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _row(cursor: Any, raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    names = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
    return dict(zip(names, raw, strict=True))


def _ensure_idle(connection: Any) -> None:
    try:
        from psycopg2.extensions import TRANSACTION_STATUS_IDLE
    except ImportError as exc:  # pragma: no cover
        raise JobDatabaseError("psycopg2 is required for jobs") from exc
    if connection.get_transaction_status() != TRANSACTION_STATUS_IDLE:
        raise JobDatabaseError("job operation requires an idle PostgreSQL connection")


def _json(value: Mapping[str, Any] | None):
    from psycopg2.extras import Json

    return Json(dict(value or {}), dumps=canonical_json)


def _append_event(
    cursor: Any,
    *,
    job_id: UUID | str,
    event_type: str,
    payload: Mapping[str, Any],
    attempt_number: int | None = None,
    publish: bool = True,
    topic: str = DEFAULT_TOPIC,
) -> dict[str, Any]:
    cursor.execute(
        """
        UPDATE suite_jobs
        SET event_sequence = event_sequence + 1
        WHERE job_id = %s
        RETURNING event_sequence
        """,
        (job_id,),
    )
    raw = cursor.fetchone()
    if raw is None:
        raise JobConflictError(f"job disappeared while appending event: {job_id}")
    sequence = int(raw["event_sequence"] if isinstance(raw, Mapping) else raw[0])
    event_id = job_event_id(job_id, sequence, event_type)
    outbox_id = job_outbox_id(event_id)
    created_at = _now()
    event_payload = dict(payload)
    cursor.execute(
        """
        INSERT INTO suite_job_events(
            event_id, job_id, sequence, event_type, attempt_number, payload, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (event_id, job_id, sequence, event_type, attempt_number, _json(event_payload), created_at),
    )
    event = _row(cursor, cursor.fetchone())
    if publish:
        envelope = {
            "schema_version": OUTBOX_SCHEMA_VERSION,
            "outbox_id": str(outbox_id),
            "event_id": str(event_id),
            "job_id": str(job_id),
            "sequence": sequence,
            "event_type": event_type,
            "attempt_number": attempt_number,
            "created_at": created_at.isoformat(),
            "payload": event_payload,
        }
        cursor.execute(
            """
            INSERT INTO suite_job_outbox(
                outbox_id, event_id, job_id, sequence, topic, message_key, envelope
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (outbox_id, event_id, job_id, sequence, topic, str(job_id), _json(envelope)),
        )
    return event


def submit_job(
    connection: Any,
    body: Mapping[str, Any],
    *,
    topic: str = DEFAULT_TOPIC,
) -> tuple[dict[str, Any], bool]:
    request = JobRequest.from_mapping(body)
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"suite-job:idempotency:{request.idempotency_key}",),
            )
            cursor.execute(
                "SELECT * FROM suite_jobs WHERE idempotency_key = %s",
                (request.idempotency_key,),
            )
            prior_raw = cursor.fetchone()
            if prior_raw is not None:
                prior = _row(cursor, prior_raw)
                if prior["request_hash"] != request.request_hash:
                    raise JobConflictError("idempotency_key was used for a different job request")
                connection.commit()
                return prior, False
            if request.replay_of_job_id:
                cursor.execute(
                    "SELECT status::text FROM suite_jobs WHERE job_id = %s FOR SHARE",
                    (request.replay_of_job_id,),
                )
                replay_source = cursor.fetchone()
                if replay_source is None or replay_source["status"] != "dead_letter":
                    raise JobConflictError("replay source must be an existing dead-letter job")
            cursor.execute(
                """
                INSERT INTO suite_jobs(
                    job_id, idempotency_key, request_hash, job_type, lane, lock_scope,
                    payload, priority, max_attempts, base_backoff_ms, max_backoff_ms,
                    timeout_seconds, replay_of_job_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    request.job_id,
                    request.idempotency_key,
                    request.request_hash,
                    request.job_type,
                    request.lane,
                    request.lock_scope,
                    _json(request.payload),
                    request.priority,
                    request.max_attempts,
                    request.base_backoff_ms,
                    request.max_backoff_ms,
                    request.timeout_seconds,
                    request.replay_of_job_id or None,
                ),
            )
            created = _row(cursor, cursor.fetchone())
            _append_event(
                cursor,
                job_id=request.job_id,
                event_type="job.requested",
                payload={
                    "schema_version": EVENT_SCHEMA_VERSION,
                    "job_type": request.job_type,
                    "lane": request.lane,
                    "idempotency_key": request.idempotency_key,
                    "request_hash": request.request_hash,
                    "replay_of_job_id": request.replay_of_job_id,
                },
                topic=topic,
            )
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s", (request.job_id,))
            created = _row(cursor, cursor.fetchone())
        connection.commit()
        return created, True
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"submitting job failed: {exc}") from exc


def get_job(connection: Any, job_id_value: UUID | str) -> dict[str, Any]:
    job_id = UUID(str(job_id_value))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s", (job_id,))
            raw = cursor.fetchone()
            job = _row(cursor, raw) if raw is not None else None
        connection.rollback()
    except Exception:
        connection.rollback()
        raise
    if raw is None:
        raise JobConflictError(f"unknown job: {job_id}")
    return job


def list_job_events(connection: Any, job_id_value: UUID | str) -> list[dict[str, Any]]:
    job_id = UUID(str(job_id_value))
    from psycopg2.extras import RealDictCursor

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT * FROM suite_job_events WHERE job_id = %s ORDER BY sequence",
            (job_id,),
        )
        rows = [_row(cursor, row) for row in cursor.fetchall()]
    connection.rollback()
    return rows


def append_worker_progress(
    connection: Any,
    *,
    job_id_value: UUID | str,
    lease_token_value: UUID | str,
    worker_id: str,
    event_type: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Append one catalogued, non-broker progress event for a live job viewer."""

    job_id = UUID(str(job_id_value))
    token = UUID(str(lease_token_value))
    worker = validate_worker_id(worker_id)
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute(
                """
                SELECT attempt_count FROM suite_jobs
                WHERE job_id=%s AND lease_token=%s AND lease_owner=%s
                  AND status IN ('running','cancel_requested')
                FOR UPDATE
                """,
                (job_id, token, worker),
            )
            job = cursor.fetchone()
            if job is None:
                raise JobConflictError("job progress lease is missing or no longer active")
            cursor.execute(
                "SELECT 1 FROM suite_job_event_catalog WHERE event_type=%s AND is_active",
                (event_type,),
            )
            if cursor.fetchone() is None:
                raise JobConflictError("job progress event is not registered")
            event = _append_event(
                cursor,
                job_id=job_id,
                event_type=event_type,
                attempt_number=int(job["attempt_count"] or 0) or None,
                payload=payload,
                publish=False,
            )
        connection.commit()
        return event
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"appending job progress failed: {exc}") from exc


def claim_next_job(
    connection: Any,
    *,
    worker_id: str,
    lease_seconds: int = 30,
    topic: str = DEFAULT_TOPIC,
    require_broker_receipt: bool = False,
) -> dict[str, Any] | None:
    """Claim a job and keep its session advisory lock until explicit release."""

    worker = validate_worker_id(worker_id)
    lease_seconds = max(1, min(int(lease_seconds), 3600))
    _ensure_idle(connection)
    held_scope = ""
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute(
                """
                SELECT job.job_id, job.lock_scope
                FROM suite_jobs AS job
                WHERE ((
                    job.status IN ('queued', 'retry_wait') AND job.next_attempt_at <= clock_timestamp()
                ) OR (
                    job.status IN ('running', 'cancel_requested')
                    AND job.lease_expires_at <= clock_timestamp()
                ))
                AND (
                    NOT %s OR EXISTS (
                        SELECT 1
                        FROM suite_job_inbox AS inbox
                        JOIN suite_job_events AS event ON event.event_id = inbox.event_id
                        WHERE inbox.job_id = job.job_id AND event.event_type = 'job.requested'
                    )
                )
                ORDER BY job.priority ASC, job.next_attempt_at ASC, job.created_at ASC, job.job_id ASC
                LIMIT 50
                """,
                (require_broker_receipt,),
            )
            candidates = cursor.fetchall()
            for candidate in candidates:
                candidate_id = candidate["job_id"]
                lock_scope = candidate["lock_scope"]
                cursor.execute(
                    "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
                    (lock_scope,),
                )
                if not bool(cursor.fetchone()["acquired"]):
                    continue
                held_scope = str(lock_scope)
                cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s FOR UPDATE", (candidate_id,))
                current_raw = cursor.fetchone()
                if current_raw is None:
                    cursor.execute(
                        "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_scope,)
                    )
                    held_scope = ""
                    continue
                current = _row(cursor, current_raw)
                now = _now()
                due = current["next_attempt_at"] <= now
                lease_expired = current["lease_expires_at"] is not None and current["lease_expires_at"] <= now
                if current["status"] in {"queued", "retry_wait"} and not due:
                    cursor.execute(
                        "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_scope,)
                    )
                    held_scope = ""
                    continue
                if current["status"] in {"running", "cancel_requested"} and not lease_expired:
                    cursor.execute(
                        "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_scope,)
                    )
                    held_scope = ""
                    continue
                if current["status"] == "cancel_requested":
                    cursor.execute(
                        """
                        UPDATE suite_job_attempts
                        SET status = 'abandoned', finished_at = %s,
                            error_text = 'lease expired after cancellation request'
                        WHERE job_id = %s AND attempt_number = %s AND status = 'running'
                        """,
                        (now, candidate_id, current["attempt_count"]),
                    )
                    cursor.execute(
                        """
                        UPDATE suite_jobs SET
                            status = 'cancelled', lease_owner = '', lease_token = NULL,
                            lease_expires_at = NULL, heartbeat_at = NULL, completed_at = %s
                        WHERE job_id = %s
                        """,
                        (now, candidate_id),
                    )
                    _append_event(
                        cursor,
                        job_id=candidate_id,
                        event_type="job.cancelled",
                        attempt_number=current["attempt_count"],
                        payload={"reason": current["cancel_reason"], "lease_expired": True},
                        topic=topic,
                    )
                    cursor.execute(
                        "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_scope,)
                    )
                    held_scope = ""
                    continue
                if current["status"] == "running":
                    cursor.execute(
                        """
                        UPDATE suite_job_attempts
                        SET status = 'abandoned', finished_at = %s,
                            error_text = 'worker lease expired before completion'
                        WHERE job_id = %s AND attempt_number = %s AND status = 'running'
                        """,
                        (now, candidate_id, current["attempt_count"]),
                    )
                    _append_event(
                        cursor,
                        job_id=candidate_id,
                        event_type="job.lease_expired",
                        attempt_number=current["attempt_count"],
                        payload={"previous_worker": current["lease_owner"]},
                        topic=topic,
                    )
                attempt_number = int(current["attempt_count"]) + 1
                if attempt_number > int(current["max_attempts"]):
                    cursor.execute(
                        """
                        UPDATE suite_jobs SET
                            status = 'dead_letter', lease_owner = '', lease_token = NULL,
                            lease_expires_at = NULL, heartbeat_at = NULL,
                            dead_lettered_at = %s,
                            dead_letter_reason = 'lease recovery exhausted max attempts',
                            completed_at = %s
                        WHERE job_id = %s
                        """,
                        (now, now, candidate_id),
                    )
                    _append_event(
                        cursor,
                        job_id=candidate_id,
                        event_type="job.dead_lettered",
                        payload={"reason": "lease recovery exhausted max attempts"},
                        topic=topic,
                    )
                    cursor.execute(
                        "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_scope,)
                    )
                    held_scope = ""
                    continue
                token = job_lease_token(candidate_id, attempt_number, worker)
                expires = now + timedelta(seconds=lease_seconds)
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'running', attempt_count = %s,
                        lease_owner = %s, lease_token = %s,
                        lease_expires_at = %s, heartbeat_at = %s,
                        next_attempt_at = %s, last_error = '', completed_at = NULL
                    WHERE job_id = %s
                    RETURNING *
                    """,
                    (attempt_number, worker, token, expires, now, now, candidate_id),
                )
                claimed = _row(cursor, cursor.fetchone())
                cursor.execute(
                    """
                    INSERT INTO suite_job_attempts(
                        attempt_id, job_id, attempt_number, lease_token, worker_id,
                        started_at, heartbeat_at, lease_expires_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        job_attempt_id(candidate_id, attempt_number),
                        candidate_id,
                        attempt_number,
                        token,
                        worker,
                        now,
                        now,
                        expires,
                    ),
                )
                _append_event(
                    cursor,
                    job_id=candidate_id,
                    event_type="job.started",
                    attempt_number=attempt_number,
                    payload={"worker_id": worker, "lease_expires_at": expires.isoformat()},
                    topic=topic,
                )
                cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s", (candidate_id,))
                claimed = _row(cursor, cursor.fetchone())
                connection.commit()
                claimed["_advisory_lock_scope"] = lock_scope
                return claimed
        connection.commit()
        return None
    except (JobValidationError, JobConflictError):
        connection.rollback()
        if held_scope:
            release_job_lock(connection, held_scope)
        raise
    except Exception as exc:
        connection.rollback()
        if held_scope:
            try:
                release_job_lock(connection, held_scope)
            except Exception:
                pass
        raise JobDatabaseError(f"claiming job failed: {exc}") from exc


def release_job_lock(connection: Any, lock_scope: str) -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_scope,))
            released = bool(cursor.fetchone()[0])
        connection.commit()
        return released
    except Exception:
        connection.rollback()
        raise


def heartbeat_job(
    connection: Any,
    *,
    job_id_value: UUID | str,
    lease_token_value: UUID | str,
    worker_id: str,
    lease_seconds: int = 30,
) -> dict[str, Any]:
    job_id = UUID(str(job_id_value))
    token = UUID(str(lease_token_value))
    worker = validate_worker_id(worker_id)
    now = _now()
    expires = now + timedelta(seconds=max(1, min(int(lease_seconds), 3600)))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute(
                """
                UPDATE suite_jobs SET heartbeat_at = %s, lease_expires_at = %s
                WHERE job_id = %s AND lease_token = %s AND lease_owner = %s
                  AND status IN ('running', 'cancel_requested')
                RETURNING *
                """,
                (now, expires, job_id, token, worker),
            )
            raw = cursor.fetchone()
            if raw is None:
                raise JobConflictError("job lease is missing, expired, or owned by another worker")
            job = _row(cursor, raw)
            cursor.execute(
                """
                UPDATE suite_job_attempts
                SET heartbeat_at = %s, lease_expires_at = %s
                WHERE job_id = %s AND attempt_number = %s
                  AND lease_token = %s AND status = 'running'
                """,
                (now, expires, job_id, job["attempt_count"], token),
            )
            if cursor.rowcount != 1:
                raise JobConflictError("running attempt is missing for the active lease")
        connection.commit()
        return job
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"job heartbeat failed: {exc}") from exc


def cancel_job(
    connection: Any,
    *,
    job_id_value: UUID | str,
    reason: str,
    topic: str = DEFAULT_TOPIC,
) -> tuple[dict[str, Any], bool]:
    job_id = UUID(str(job_id_value))
    reason_text = str(reason or "").strip()
    if not reason_text:
        raise JobValidationError("cancellation reason is required")
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s FOR UPDATE", (job_id,))
            raw = cursor.fetchone()
            if raw is None:
                raise JobConflictError(f"unknown job: {job_id}")
            job = _row(cursor, raw)
            if job["status"] in TERMINAL_STATES or job["status"] == "cancel_requested":
                connection.commit()
                return job, False
            now = _now()
            if job["status"] in {"queued", "retry_wait"}:
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'cancelled', cancel_requested_at = %s,
                        cancel_reason = %s, completed_at = %s
                    WHERE job_id = %s RETURNING *
                    """,
                    (now, reason_text, now, job_id),
                )
                event_type = "job.cancelled"
            else:
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'cancel_requested', cancel_requested_at = %s,
                        cancel_reason = %s
                    WHERE job_id = %s RETURNING *
                    """,
                    (now, reason_text, job_id),
                )
                event_type = "job.cancel_requested"
            updated = _row(cursor, cursor.fetchone())
            _append_event(
                cursor,
                job_id=job_id,
                event_type=event_type,
                attempt_number=job["attempt_count"] or None,
                payload={"reason": reason_text},
                topic=topic,
            )
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s", (job_id,))
            updated = _row(cursor, cursor.fetchone())
        connection.commit()
        return updated, True
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"cancelling job failed: {exc}") from exc


def finalize_expired_cancellation(
    connection: Any,
    *,
    job_id_value: UUID | str,
    topic: str = DEFAULT_TOPIC,
) -> tuple[dict[str, Any], bool]:
    """Finish one specific cancellation whose worker lease has already expired.

    This is intentionally narrower than claiming the next available job: it
    cannot start, retry, or otherwise touch another queued action.
    """

    job_id = UUID(str(job_id_value))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s FOR UPDATE", (job_id,))
            raw = cursor.fetchone()
            if raw is None:
                raise JobConflictError(f"unknown job: {job_id}")
            job = _row(cursor, raw)
            if job["status"] in TERMINAL_STATES:
                connection.commit()
                return job, False
            now = _now()
            if job["status"] != "cancel_requested" or job["lease_expires_at"] is None or job["lease_expires_at"] > now:
                raise JobConflictError("job is not an expired cancellation")
            cursor.execute(
                """
                UPDATE suite_job_attempts
                SET status = 'abandoned', finished_at = %s,
                    error_text = 'lease expired after cancellation request'
                WHERE job_id = %s AND attempt_number = %s AND status = 'running'
                """,
                (now, job_id, job["attempt_count"]),
            )
            cursor.execute(
                """
                UPDATE suite_jobs SET
                    status = 'cancelled', lease_owner = '', lease_token = NULL,
                    lease_expires_at = NULL, heartbeat_at = NULL, completed_at = %s
                WHERE job_id = %s
                """,
                (now, job_id),
            )
            _append_event(
                cursor,
                job_id=job_id,
                event_type="job.cancelled",
                attempt_number=job["attempt_count"],
                payload={"reason": job["cancel_reason"], "lease_expired": True, "finalized_by": "operator"},
                topic=topic,
            )
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s", (job_id,))
            finished = _row(cursor, cursor.fetchone())
        connection.commit()
        return finished, True
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"finalizing expired cancellation failed: {exc}") from exc


def finish_job_success(
    connection: Any,
    *,
    job_id_value: UUID | str,
    lease_token_value: UUID | str,
    worker_id: str,
    result: Mapping[str, Any] | None = None,
    topic: str = DEFAULT_TOPIC,
) -> dict[str, Any]:
    return _finish_job(
        connection,
        job_id_value=job_id_value,
        lease_token_value=lease_token_value,
        worker_id=worker_id,
        succeeded=True,
        result=result,
        error_text="",
        topic=topic,
    )


def finish_job_failure(
    connection: Any,
    *,
    job_id_value: UUID | str,
    lease_token_value: UUID | str,
    worker_id: str,
    error_text: str,
    topic: str = DEFAULT_TOPIC,
) -> dict[str, Any]:
    error = str(error_text or "").strip()
    if not error:
        raise JobValidationError("failure error_text is required")
    return _finish_job(
        connection,
        job_id_value=job_id_value,
        lease_token_value=lease_token_value,
        worker_id=worker_id,
        succeeded=False,
        result=None,
        error_text=error[:4000],
        topic=topic,
    )


def _finish_job(
    connection: Any,
    *,
    job_id_value: UUID | str,
    lease_token_value: UUID | str,
    worker_id: str,
    succeeded: bool,
    result: Mapping[str, Any] | None,
    error_text: str,
    topic: str,
) -> dict[str, Any]:
    job_id = UUID(str(job_id_value))
    token = UUID(str(lease_token_value))
    worker = validate_worker_id(worker_id)
    result_object = dict(result or {})
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s FOR UPDATE", (job_id,))
            raw = cursor.fetchone()
            if raw is None:
                raise JobConflictError(f"unknown job: {job_id}")
            job = _row(cursor, raw)
            if (
                job["status"] not in {"running", "cancel_requested"}
                or job["lease_token"] != token
                or job["lease_owner"] != worker
            ):
                raise JobConflictError("job completion does not own the active lease")
            now = _now()
            attempt_number = int(job["attempt_count"])
            if job["status"] == "cancel_requested":
                attempt_state = "cancelled"
                job_state = "cancelled"
                event_type = "job.cancelled"
                payload = {"reason": job["cancel_reason"], "worker_id": worker}
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'cancelled', lease_owner = '', lease_token = NULL,
                        lease_expires_at = NULL, heartbeat_at = NULL, completed_at = %s
                    WHERE job_id = %s
                    """,
                    (now, job_id),
                )
            elif succeeded:
                attempt_state = "succeeded"
                job_state = "succeeded"
                event_type = "job.succeeded"
                payload = {"worker_id": worker, "result": _event_result(result_object)}
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'succeeded', lease_owner = '', lease_token = NULL,
                        lease_expires_at = NULL, heartbeat_at = NULL,
                        result = %s, last_error = '', completed_at = %s
                    WHERE job_id = %s
                    """,
                    (_json(result_object), now, job_id),
                )
            elif attempt_number < int(job["max_attempts"]):
                attempt_state = "retry_scheduled"
                job_state = "retry_wait"
                event_type = "job.retry_scheduled"
                delay_ms = retry_backoff_ms(
                    job_id, attempt_number, job["base_backoff_ms"], job["max_backoff_ms"]
                )
                next_attempt = now + timedelta(milliseconds=delay_ms)
                payload = {
                    "worker_id": worker,
                    "error": error_text,
                    "backoff_ms": delay_ms,
                    "next_attempt_at": next_attempt.isoformat(),
                }
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'retry_wait', lease_owner = '', lease_token = NULL,
                        lease_expires_at = NULL, heartbeat_at = NULL,
                        next_attempt_at = %s, last_error = %s
                    WHERE job_id = %s
                    """,
                    (next_attempt, error_text, job_id),
                )
            else:
                attempt_state = "dead_lettered"
                job_state = "dead_letter"
                event_type = "job.dead_lettered"
                payload = {"worker_id": worker, "reason": error_text}
                cursor.execute(
                    """
                    UPDATE suite_jobs SET
                        status = 'dead_letter', lease_owner = '', lease_token = NULL,
                        lease_expires_at = NULL, heartbeat_at = NULL,
                        last_error = %s, dead_lettered_at = %s,
                        dead_letter_reason = %s, completed_at = %s
                    WHERE job_id = %s
                    """,
                    (error_text, now, error_text, now, job_id),
                )
            cursor.execute(
                """
                UPDATE suite_job_attempts SET
                    status = %s, finished_at = %s, result = %s, error_text = %s
                WHERE job_id = %s AND attempt_number = %s
                  AND lease_token = %s AND status = 'running'
                """,
                (
                    attempt_state,
                    now,
                    _json(result_object if succeeded else {}),
                    error_text,
                    job_id,
                    attempt_number,
                    token,
                ),
            )
            if cursor.rowcount != 1:
                raise JobConflictError("active job attempt is missing")
            _append_event(
                cursor,
                job_id=job_id,
                event_type=event_type,
                attempt_number=attempt_number,
                payload=payload,
                topic=topic,
            )
            cursor.execute("SELECT * FROM suite_jobs WHERE job_id = %s", (job_id,))
            finished = _row(cursor, cursor.fetchone())
            if finished["status"] != job_state:
                raise JobConflictError("job finish state did not persist")
        connection.commit()
        return finished
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"finishing job failed: {exc}") from exc


def replay_dead_letter(
    connection: Any,
    *,
    job_id_value: UUID | str,
    replay_key: str,
    topic: str = DEFAULT_TOPIC,
) -> tuple[dict[str, Any], bool]:
    original_id = UUID(str(job_id_value))
    original = get_job(connection, original_id)
    if original["status"] != "dead_letter":
        raise JobConflictError("only dead-letter jobs may be replayed")
    replay_request = {
        "idempotency_key": replay_idempotency_key(original_id, replay_key),
        "job_type": original["job_type"],
        "lane": original["lane"],
        "lock_scope": original["lock_scope"],
        "payload": dict(original["payload"]),
        "priority": original["priority"],
        "max_attempts": original["max_attempts"],
        "base_backoff_ms": original["base_backoff_ms"],
        "max_backoff_ms": original["max_backoff_ms"],
        "timeout_seconds": original["timeout_seconds"],
        "replay_of_job_id": str(original_id),
    }
    replayed, created = submit_job(connection, replay_request, topic=topic)
    if created:
        _ensure_idle(connection)
        try:
            with connection.cursor() as cursor:
                cursor.execute("BEGIN")
                _append_event(
                    cursor,
                    job_id=original_id,
                    event_type="job.dead_letter_replayed",
                    payload={"replay_job_id": str(replayed["job_id"]), "replay_key": replay_key},
                    topic=topic,
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return replayed, created


def dispatch_outbox(
    connection: Any,
    publisher: OutboxPublisher,
    *,
    limit: int = 100,
    retry_base_ms: int = 1000,
) -> dict[str, Any]:
    """Deliver ordered outbox rows; failures remain durable for restart recovery."""

    limit = max(1, min(int(limit), 1000))
    retry_base_ms = max(10, min(int(retry_base_ms), 60_000))
    result = {"selected": 0, "delivered": 0, "retry_wait": 0, "dead_letter": 0, "errors": []}
    for _ in range(limit):
        _ensure_idle(connection)
        try:
            from psycopg2.extras import RealDictCursor

            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("BEGIN")
                cursor.execute(
                    """
                    SELECT * FROM suite_job_outbox
                    WHERE suite_job_outbox.state IN ('pending', 'retry_wait')
                      AND suite_job_outbox.available_at <= clock_timestamp()
                      AND NOT EXISTS (
                          SELECT 1 FROM suite_job_outbox AS prior
                          WHERE prior.job_id = suite_job_outbox.job_id
                            AND prior.sequence < suite_job_outbox.sequence
                            AND prior.state <> 'delivered'
                      )
                    ORDER BY job_id, sequence
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
                raw = cursor.fetchone()
                if raw is None:
                    connection.commit()
                    break
                row = _row(cursor, raw)
                result["selected"] += 1
                attempt = int(row["delivery_attempts"]) + 1
                try:
                    receipt = dict(
                        publisher.publish(
                            topic=row["topic"],
                            key=row["message_key"],
                            envelope=dict(row["envelope"]),
                        )
                    )
                    cursor.execute(
                        """
                        UPDATE suite_job_outbox SET
                            state = 'delivered', delivery_attempts = %s,
                            last_error = '', broker_partition = %s, broker_offset = %s,
                            delivered_at = clock_timestamp(), dead_lettered_at = NULL
                        WHERE outbox_id = %s
                        """,
                        (
                            attempt,
                            receipt.get("partition"),
                            receipt.get("offset"),
                            row["outbox_id"],
                        ),
                    )
                    result["delivered"] += 1
                except Exception as exc:
                    error = str(exc)[:2000]
                    if attempt >= int(row["max_delivery_attempts"]):
                        cursor.execute(
                            """
                            UPDATE suite_job_outbox SET
                                state = 'dead_letter', delivery_attempts = %s,
                                last_error = %s, delivered_at = NULL,
                                dead_lettered_at = clock_timestamp()
                            WHERE outbox_id = %s
                            """,
                            (attempt, error, row["outbox_id"]),
                        )
                        result["dead_letter"] += 1
                    else:
                        delay = min(60_000, retry_base_ms * (2 ** min(attempt - 1, 10)))
                        cursor.execute(
                            """
                            UPDATE suite_job_outbox SET
                                state = 'retry_wait', delivery_attempts = %s,
                                last_error = %s,
                                available_at = clock_timestamp() + (%s * interval '1 millisecond')
                            WHERE outbox_id = %s
                            """,
                            (attempt, error, delay, row["outbox_id"]),
                        )
                        result["retry_wait"] += 1
                    result["errors"].append({"outbox_id": str(row["outbox_id"]), "error": error})
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    result["errors"] = result["errors"][:100]
    return result


def replay_outbox(connection: Any, outbox_id_value: UUID | str) -> dict[str, Any]:
    outbox_id = UUID(str(outbox_id_value))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute(
                """
                UPDATE suite_job_outbox SET
                    state = 'pending', delivery_attempts = 0, last_error = '',
                    available_at = clock_timestamp(), delivered_at = NULL,
                    dead_lettered_at = NULL, broker_partition = NULL, broker_offset = NULL
                WHERE outbox_id = %s AND state IN ('retry_wait', 'dead_letter')
                RETURNING *
                """,
                (outbox_id,),
            )
            raw = cursor.fetchone()
            if raw is None:
                raise JobConflictError("outbox row is not replayable")
            replayed = _row(cursor, raw)
        connection.commit()
        return replayed
    except (JobConflictError, JobValidationError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"replaying outbox failed: {exc}") from exc


def accept_broker_message(
    connection: Any,
    *,
    envelope: Mapping[str, Any],
    topic: str,
    consumer_group: str,
    partition: int | None = None,
    offset: int | None = None,
) -> bool:
    """Record an at-least-once broker receipt once; duplicates are harmless."""

    if not isinstance(envelope, Mapping):
        raise JobValidationError("broker envelope must be an object")
    try:
        outbox_id = UUID(str(envelope["outbox_id"]))
        event_id = UUID(str(envelope["event_id"]))
        job_id = UUID(str(envelope["job_id"]))
    except (KeyError, ValueError) as exc:
        raise JobValidationError("broker envelope identity is invalid") from exc
    message_hash = sha256_payload(dict(envelope))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute(
                """
                SELECT event_id, job_id FROM suite_job_outbox
                WHERE outbox_id = %s
                """,
                (outbox_id,),
            )
            local = cursor.fetchone()
            if local is None or local["event_id"] != event_id or local["job_id"] != job_id:
                raise JobConflictError("broker envelope does not match the PostgreSQL outbox")
            cursor.execute(
                """
                INSERT INTO suite_job_inbox(
                    outbox_id, event_id, job_id, message_hash, topic,
                    consumer_group, broker_partition, broker_offset
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (outbox_id) DO NOTHING
                RETURNING outbox_id
                """,
                (
                    outbox_id,
                    event_id,
                    job_id,
                    message_hash,
                    topic,
                    consumer_group,
                    partition,
                    offset,
                ),
            )
            inserted = cursor.fetchone() is not None
            if not inserted:
                cursor.execute(
                    "SELECT message_hash FROM suite_job_inbox WHERE outbox_id = %s",
                    (outbox_id,),
                )
                if cursor.fetchone()["message_hash"] != message_hash:
                    raise JobConflictError("duplicate outbox_id arrived with different content")
        connection.commit()
        return inserted
    except (JobValidationError, JobConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise JobDatabaseError(f"accepting broker message failed: {exc}") from exc
