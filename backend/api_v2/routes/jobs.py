"""Durable job request/status/events/cancellation/dead-letter replay routes."""

from __future__ import annotations

from backend.jobs.repository import (
    cancel_job,
    get_job,
    list_job_events,
    replay_dead_letter,
    submit_job,
)
from psycopg2.extras import RealDictCursor

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import JobCancelRequest, JobPayload, JobReplayRequest
from ..pagination import decode_cursor, encode_cursor


_JOB_STATES = frozenset(
    {"queued", "running", "retry_wait", "cancel_requested", "succeeded", "cancelled", "dead_letter"}
)
_JOB_FILTER = __import__("re").compile(r"^[a-z][a-z0-9_.-]{1,119}$")
_JOB_QUERY = frozenset({"limit", "cursor", "status", "lane", "job_type"})


def _job_id(context: RequestContext) -> str:
    return str(context.request.path_params.get("job_id") or "")


def _job_limit(value: object) -> int:
    try:
        parsed = 25 if value in (None, "") else int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_job_list", "job list filters are invalid", audit=True)
    if not 1 <= parsed <= 100:
        raise ApiError(400, "invalid_job_list", "job list filters are invalid", audit=True)
    return parsed


def _job_values(values: list[str], *, states: bool = False) -> tuple[str, ...]:
    normalized = tuple(sorted({str(value).strip() for value in values if str(value).strip()}))
    if len(normalized) > 50:
        raise ApiError(400, "invalid_job_list", "job list filters are invalid", audit=True)
    if states:
        if set(normalized) - _JOB_STATES:
            raise ApiError(400, "invalid_job_list", "job list filters are invalid", audit=True)
    elif any(not _JOB_FILTER.fullmatch(value) for value in normalized):
        raise ApiError(400, "invalid_job_list", "job list filters are invalid", audit=True)
    return normalized


def _safe_terminal_summary(job_type: str, status: str, last_error: str, cancel_reason: str) -> str:
    """Return a useful terminal reason without exposing paths or raw logs."""

    if status == "cancelled":
        return "Cancelled before completion."
    if status != "dead_letter":
        return ""
    error = str(last_error or "").lower()
    if job_type == "meeting.extract":
        if "video was not found" in error:
            return "Selected video is no longer available in an approved local source."
        if "identity was not created" in error:
            return "Meeting processing did not create its required record."
        if "screenshots" in error:
            return "Meeting compression finished, but required screenshots were not created."
        return "Meeting extraction failed before completion."
    if job_type == "meeting.paid_transcription":
        return "Paid transcription failed before completion."
    return "Job failed before completion."


def list_jobs(context: RequestContext) -> dict[str, object]:
    query = context.request.query_params
    if set(query.keys()) - _JOB_QUERY:
        raise ApiError(400, "invalid_job_list", "job list filters are invalid", audit=True)
    limit = _job_limit(query.get("limit"))
    statuses = _job_values(query.getlist("status"), states=True)
    lanes = _job_values(query.getlist("lane"))
    job_types = _job_values(query.getlist("job_type"))
    clauses = ["TRUE"]
    parameters: list[object] = []
    if statuses:
        clauses.append("status::text = ANY(%s)")
        parameters.append(list(statuses))
    if lanes:
        clauses.append("lane = ANY(%s)")
        parameters.append(list(lanes))
    if job_types:
        clauses.append("job_type = ANY(%s)")
        parameters.append(list(job_types))
    where_sql = " AND ".join(f"({clause})" for clause in clauses)
    page_clauses = list(clauses)
    page_parameters = list(parameters)
    cursor_value = str(query.get("cursor") or "").strip()
    if cursor_value:
        try:
            cursor_time, cursor_id = decode_cursor(cursor_value, namespace="jobs-list")
        except ValueError:
            raise ApiError(400, "invalid_job_cursor", "job cursor is invalid", audit=True)
        page_clauses.append("(created_at, job_id) < (%s, %s)")
        page_parameters.extend((cursor_time, cursor_id))
    page_where_sql = " AND ".join(f"({clause})" for clause in page_clauses)

    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(f"SELECT count(*) AS total FROM suite_jobs WHERE {where_sql}", parameters)
            total = int(cursor.fetchone()["total"])
            facets = {}
            for name, column in (("statuses", "status::text"), ("lanes", "lane"), ("job_types", "job_type")):
                cursor.execute(
                    f"""
                    SELECT {column} AS value, count(*) AS count
                    FROM suite_jobs WHERE {where_sql}
                    GROUP BY {column} ORDER BY count(*) DESC, value LIMIT 100
                    """,
                    parameters,
                )
                facets[name] = [
                    {"value": str(row["value"]), "count": int(row["count"])}
                    for row in cursor.fetchall()
                ]
            cursor.execute(
                f"""
                SELECT job_id, job_type, lane, status::text AS status,
                       priority, attempt_count, max_attempts, next_attempt_at,
                       lease_expires_at, heartbeat_at, replay_of_job_id,
                       event_sequence, created_at, updated_at, completed_at,
                       last_error, cancel_reason
                FROM suite_jobs WHERE {page_where_sql}
                ORDER BY created_at DESC, job_id DESC LIMIT %s
                """,
                [*page_parameters, limit + 1],
            )
            raw_rows = []
            for raw in cursor.fetchall():
                row = dict(raw)
                row["error_summary"] = _safe_terminal_summary(
                    str(row.get("job_type") or ""),
                    str(row.get("status") or ""),
                    str(row.get("last_error") or ""),
                    str(row.get("cancel_reason") or ""),
                )
                row.pop("last_error", None)
                row.pop("cancel_reason", None)
                raw_rows.append(row)
        connection.rollback()
    finally:
        connection.close()
    has_more = len(raw_rows) > limit
    rows = raw_rows[:limit]
    next_cursor = ""
    if has_more and rows:
        next_cursor = encode_cursor("jobs-list", rows[-1]["created_at"], rows[-1]["job_id"])
    return {
        "schema_version": "suite-jobs-list-v1",
        "source_label": "source: PostgreSQL jobs control table",
        "total": total,
        "limit": limit,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "filters": {"status": list(statuses), "lane": list(lanes), "job_type": list(job_types)},
        "facets": facets,
        "rows": rows,
    }


def get(context: RequestContext) -> dict[str, object]:
    connection = context.connection()
    try:
        row = get_job(connection, _job_id(context))
        if str(row.get("job_type") or "") == "annotation.run":
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT count(*)::int AS calls,
                           count(*) FILTER (WHERE status='succeeded')::int AS succeeded_calls,
                           count(*) FILTER (WHERE status='failed')::int AS failed_calls,
                           coalesce(sum(input_tokens),0)::bigint AS input_tokens,
                           coalesce(sum(output_tokens),0)::bigint AS output_tokens,
                           coalesce(sum(total_tokens),0)::bigint AS total_tokens,
                           coalesce(sum(cost_amount),0)::float8 AS cost_usd,
                           coalesce(sum(
                               CASE WHEN coalesce(metadata->>'reasoning_tokens','') ~ '^[0-9]+$'
                                    THEN (metadata->>'reasoning_tokens')::bigint ELSE 0 END
                           ),0)::bigint AS reasoning_tokens
                    FROM model_call_receipts
                    WHERE metadata->>'job_id'=%s
                    """,
                    (str(row["job_id"]),),
                )
                row["receipt_totals"] = dict(cursor.fetchone())
            connection.rollback()
    except (ValueError, RuntimeError):
        raise ApiError(404, "job_not_found", "job was not found")
    finally:
        connection.close()
    return {"job": row}


def events(context: RequestContext) -> dict[str, object]:
    connection = context.connection()
    try:
        rows = list_job_events(connection, _job_id(context))
    except (ValueError, RuntimeError):
        raise ApiError(404, "job_not_found", "job was not found")
    finally:
        connection.close()
    return {"rows": rows}


def submit(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, JobPayload)
    header_key = context.request.headers.get("idempotency-key", "")
    if header_key != str(body.payload.get("idempotency_key") or ""):
        raise ApiError(409, "idempotency_mismatch", "Idempotency-Key must match job payload", audit=True)
    connection = context.connection()
    try:
        row, created = submit_job(connection, body.payload)
    except ValueError:
        raise ApiError(400, "invalid_job", "job request is invalid", audit=True)
    except RuntimeError:
        raise ApiError(409, "job_conflict", "job conflicts with current state", audit=True)
    finally:
        connection.close()
    return HandlerResult(data={"created": created, "job": row}, status_code=201 if created else 200)


def cancel(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, JobCancelRequest)
    connection = context.connection()
    try:
        row, changed = cancel_job(connection, job_id_value=_job_id(context), reason=body.reason)
    except (ValueError, RuntimeError):
        raise ApiError(409, "job_cancel_conflict", "job cannot be cancelled", audit=True)
    finally:
        connection.close()
    return HandlerResult(data={"changed": changed, "job": row})


def replay(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, JobReplayRequest)
    connection = context.connection()
    try:
        row, created = replay_dead_letter(
            connection, job_id_value=_job_id(context), replay_key=body.replay_key
        )
    except (ValueError, RuntimeError):
        raise ApiError(409, "job_replay_conflict", "dead-letter job cannot be replayed", audit=True)
    finally:
        connection.close()
    return HandlerResult(data={"created": created, "job": row}, status_code=201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="jobs.list", method="GET", path="/v2/jobs", module="jobs",
        handler=list_jobs, mutation=False, scopes=("read",),
        response_schema="suite-jobs-list-v1",
        description="Cursor-paged safe job summaries with real status, lane, and type facets.",
    ))
    registry.register(RouteSpec(
        route_id="jobs.get", method="GET", path="/v2/jobs/{job_id}", module="jobs",
        handler=get, mutation=False, scopes=("read",), response_schema="job",
        description="Read durable job status.",
    ))
    registry.register(RouteSpec(
        route_id="jobs.events.list", method="GET", path="/v2/jobs/{job_id}/events",
        module="jobs", handler=events, mutation=False, scopes=("read",),
        response_schema="job-events", description="Read ordered durable job events.",
    ))
    registry.register(RouteSpec(
        route_id="jobs.submit", method="POST", path="/v2/jobs", module="jobs",
        handler=submit, mutation=True, scopes=("admin", "jobs.write"),
        request_model=JobPayload, response_schema="job", idempotency_required=True,
        confirmation_required=True, description="Submit one idempotent durable job request.",
    ))
    registry.register(RouteSpec(
        route_id="jobs.cancel", method="POST", path="/v2/jobs/{job_id}/cancel",
        module="jobs", handler=cancel, mutation=True,
        scopes=("admin", "jobs.write", "destructive"), request_model=JobCancelRequest,
        response_schema="job", idempotency_required=True, confirmation_required=True,
        description="Request cancellation with destructive scope and explicit confirmation.",
    ))
    registry.register(RouteSpec(
        route_id="jobs.dead_letter.replay", method="POST",
        path="/v2/jobs/{job_id}/replay-dead-letter", module="jobs", handler=replay,
        mutation=True, scopes=("admin", "jobs.write"), request_model=JobReplayRequest,
        response_schema="job", idempotency_required=True, confirmation_required=True,
        description="Replay one reviewed dead-letter job with a new deterministic identity.",
    ))
