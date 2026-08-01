"""Redis-first Meetings reads and Kafka-gated source actions."""

from __future__ import annotations

import mimetypes
from pathlib import Path
from uuid import UUID

from fastapi.responses import FileResponse

from backend.jobs.repository import submit_job
from backend.meetings.repository import MeetingWriteError, assign_speaker, list_people, register_person
from backend.meetings.service import list_meetings, meeting_asset, meeting_detail

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import MeetingPaidTranscriptRequest, MeetingPersonRequest, MeetingSourceActionRequest, MeetingSpeakerAssignmentRequest
from ..read_cache import cache_key, redis_first_read


def _id(context: RequestContext) -> UUID:
    try:
        return UUID(str(context.request.path_params.get("meeting_id") or ""))
    except ValueError:
        raise ApiError(400, "invalid_meeting_id", "meeting ID is invalid", audit=True)


def listing(context: RequestContext) -> dict[str, object]:
    if set(context.request.query_params.keys()) - {"limit"}:
        raise ApiError(400, "invalid_meeting_list", "Meeting list filters are invalid", audit=True)
    try:
        limit = int(context.request.query_params.get("limit") or 200)
    except ValueError:
        raise ApiError(400, "invalid_meeting_list", "Meeting list filters are invalid", audit=True)
    def load():
        connection = context.connection()
        try:
            return list_meetings(connection, limit=limit)
        finally:
            connection.close()
    return redis_first_read(context.config.extensions.get("redis_client"), key=cache_key("meetings.list", {"limit": limit}), loader=load)


def detail(context: RequestContext) -> dict[str, object]:
    meeting_id = _id(context)
    if context.request.query_params:
        raise ApiError(400, "invalid_meeting_detail", "Meeting detail takes no filters", audit=True)
    def load():
        connection = context.connection()
        try:
            result = meeting_detail(connection, meeting_id, Path(context.config.extensions["suite_root"]))
        finally:
            connection.close()
        if result is None:
            raise ApiError(404, "meeting_not_found", "meeting was not found")
        return result
    return redis_first_read(context.config.extensions.get("redis_client"), key=cache_key("meetings.detail", {"id": str(meeting_id)}), loader=load)


def asset(context: RequestContext):
    meeting_id = _id(context)
    asset_key = str(context.request.path_params.get("asset_key") or "")
    connection = context.connection()
    try:
        path = meeting_asset(connection, meeting_id, asset_key, Path(context.config.extensions["suite_root"]))
    finally:
        connection.close()
    if path is None:
        raise ApiError(404, "meeting_asset_not_found", "meeting asset is unavailable")
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=60"})


def source_action(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, MeetingSourceActionRequest)
    if body.action == "start_from_path" and not body.relative_path:
        raise ApiError(422, "meeting_path_required", "enter a Meeting file path", audit=True)
    payload = body.model_dump()
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "meeting.extract",
            "lane": "meetings",
            "lock_scope": "lane:meetings:extract",
            "payload": payload,
            "priority": 100,
            "timeout_seconds": 7200,
        })
    except (ValueError, RuntimeError):
        raise ApiError(409, "meeting_job_conflict", "Meeting job conflicts with current state", audit=True)
    finally:
        connection.close()
    return HandlerResult({"created": created, "job": job}, 201 if created else 200)


def people(context: RequestContext) -> dict[str, object]:
    if context.request.query_params:
        raise ApiError(400, "invalid_people_list", "People list takes no filters", audit=True)
    connection = context.connection()
    try:
        return list_people(connection)
    finally:
        connection.close()


def create_person(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, MeetingPersonRequest)
    connection = context.connection()
    try:
        result = register_person(connection, display_name=body.display_name, self_label=body.self_label, aliases=body.aliases)
    except MeetingWriteError:
        raise ApiError(422, "invalid_person", "person details are invalid", audit=True)
    finally:
        connection.close()
    return HandlerResult(result, 201)


def speaker_assignment(context: RequestContext) -> HandlerResult:
    meeting_id = _id(context)
    body = context.body
    assert isinstance(body, MeetingSpeakerAssignmentRequest)
    try:
        person_id = UUID(body.suite_person_id)
    except ValueError:
        raise ApiError(422, "invalid_person", "registered person is invalid", audit=True)
    connection = context.connection()
    try:
        result = assign_speaker(connection, meeting_id, speaker_label=body.speaker_label, suite_person_id=person_id)
    except MeetingWriteError:
        raise ApiError(422, "invalid_speaker_assignment", "speaker assignment is invalid", audit=True)
    finally:
        connection.close()
    return HandlerResult(result, 201)


def paid_transcript(context: RequestContext) -> HandlerResult:
    meeting_id = _id(context)
    body = context.body
    assert isinstance(body, MeetingPaidTranscriptRequest)
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "meeting.paid_transcription", "lane": "meetings",
            "lock_scope": f"lane:meetings:paid:{meeting_id}",
            "payload": {"meeting_id": str(meeting_id), "provider_model_id": body.provider_model_id},
            "priority": 100, "timeout_seconds": 1800,
        })
    except (ValueError, RuntimeError):
        raise ApiError(409, "meeting_paid_job_conflict", "paid transcription conflicts with current state", audit=True)
    finally:
        connection.close()
    return HandlerResult({"created": created, "job": job}, 201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec("meetings.list", "GET", "/v2/meetings", "meetings", listing, False, (), response_schema="suite-meetings-list-v1", auth_required=False, description="Redis-first Meeting Fathers with PostgreSQL fallback."))
    registry.register(RouteSpec("meetings.get", "GET", "/v2/meetings/{meeting_id}", "meetings", detail, False, (), response_schema="suite-meeting-detail-v1", auth_required=False, description="Redis-first selected Meeting Father projection."))
    registry.register(RouteSpec("meetings.asset.get", "GET", "/v2/meetings/{meeting_id}/assets/{asset_key}", "meetings", asset, False, (), response_schema="binary-meeting-asset", auth_required=False, description="ID-only confined Meeting artifact bytes."))
    registry.register(RouteSpec("meetings.source_action.create", "POST", "/v2/meetings/source-actions", "meetings", source_action, True, ("admin", "jobs.write"), request_model=MeetingSourceActionRequest, response_schema="job", idempotency_required=True, confirmation_required=True, description="Queue an approved Meeting desktop scan or confined path extraction.", allow_absolute_paths=True))
    registry.register(RouteSpec("meetings.people.list", "GET", "/v2/meeting-people", "meetings", people, False, (), response_schema="suite-people-v1", auth_required=False, description="Registered human labels from the people servant."))
    registry.register(RouteSpec("meetings.people.create", "POST", "/v2/meeting-people", "meetings", create_person, True, ("admin", "review"), request_model=MeetingPersonRequest, response_schema="suite-person-v1", idempotency_required=True, confirmation_required=True, description="Register a human label for confirmed Meeting speaker tagging."))
    registry.register(RouteSpec("meetings.speakers.assign", "POST", "/v2/meetings/{meeting_id}/speaker-assignments", "meetings", speaker_assignment, True, ("admin", "review"), request_model=MeetingSpeakerAssignmentRequest, response_schema="suite-meeting-speaker-assignment-v1", idempotency_required=True, confirmation_required=True, description="Append a human-confirmed speaker mapping to the Meeting Child version."))
    registry.register(RouteSpec("meetings.paid_transcription.create", "POST", "/v2/meetings/{meeting_id}/paid-transcriptions", "meetings", paid_transcript, True, ("admin", "jobs.write", "spend"), request_model=MeetingPaidTranscriptRequest, response_schema="job", idempotency_required=True, confirmation_required=True, description="Queue one Wallet-gated paid transcript for an existing Meeting."))
