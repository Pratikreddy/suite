"""Redis-first Whis communication Fathers."""

from __future__ import annotations

from psycopg2.extras import RealDictCursor
from fastapi.responses import FileResponse
from pathlib import Path
import re
from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..models import PratikrEventPullRequest
from ..manifest import RouteRegistry, RouteSpec
from ..read_cache import cache_key, redis_first_read


_MEDIA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,239}$")


def _safe_attachments(raw: object) -> list[dict[str, object]]:
    """Return attachment metadata with an ID-only same-origin media URL."""
    if not isinstance(raw, list):
        return []
    result: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        safe = {
            key: value for key, value in item.items()
            if key not in {"path", "stored_path", "original_path", "local_path", "storage_path"}
        }
        candidate = str(
            item.get("path") or item.get("stored_path") or item.get("original_path") or ""
        )
        filename = Path(candidate).name
        if filename and _MEDIA_NAME.fullmatch(filename):
            safe["content_url"] = f"/v2/communications/media/{filename}"
        result.append(safe)
    return result


def overview(context: RequestContext) -> dict[str, object]:
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    WITH latest AS (
                      SELECT DISTINCT ON (source_lane_registry_id,source_system,source_record_id) *
                      FROM communications
                      ORDER BY source_lane_registry_id,source_system,source_record_id,source_version DESC
                    )
                    SELECT c.communication_id,c.palimpsest_id,c.source_record_id,c.conversation_id,
                           c.event_id,c.sender,c.message_type,c.body_text,c.attachments,p.event_at,p.captured_at
                    FROM latest c JOIN palimpsest p USING(palimpsest_id)
                    WHERE NOT c.is_tombstone AND p.state='active'
                    ORDER BY p.event_at,p.palimpsest_id
                    LIMIT 500
                """)
                rows = [dict(row) for row in cursor.fetchall()]
                for row in rows:
                    attachments = _safe_attachments(row.get("attachments"))
                    row["attachments"] = attachments
                    row["media_count"] = len(attachments)
                    row["transcription_status"] = "complete" if any(str(item.get("transcription_status") or "") == "complete" for item in attachments if isinstance(item, dict)) else "not_applicable"
                    row["voice_note_status"] = row["transcription_status"]
            connection.rollback()
        finally:
            connection.close()
        return {"schema_version":"suite-communications-overview-v1","source_label":"source: palimpsest father; detail: child table/internal","row_count":len(rows),"rows":rows}
    return redis_first_read(context.config.extensions.get("redis_client"), key=cache_key("communications.overview", {"limit":500}), loader=load)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec("communications.overview","GET","/v2/communications/overview","communications",overview,False,(),auth_required=False,response_schema="suite-communications-overview-v1"))
    registry.register(RouteSpec("communications.sync","POST","/v2/communications/syncs","communications",sync,True,("admin","jobs.write"),request_model=PratikrEventPullRequest,response_schema="job",idempotency_required=True,confirmation_required=True))
    registry.register(RouteSpec("communications.media","GET","/v2/communications/media/{filename}","communications",media,False,(),auth_required=False,response_schema="binary-whis-media"))


def sync(context: RequestContext) -> HandlerResult:
    body=context.body
    assert isinstance(body,PratikrEventPullRequest)
    connection=context.connection()
    try:
        job,created=submit_job(connection,{"idempotency_key":context.request.headers.get("idempotency-key",""),"job_type":"communications.sync","lane":"whis","lock_scope":"lane:whis:sync","payload":body.model_dump(),"priority":100,"timeout_seconds":1200})
    finally: connection.close()
    return HandlerResult({"created":created,"job":job},201 if created else 200)


def media(context: RequestContext):
    filename=str(context.request.path_params.get("filename") or "")
    if not _MEDIA_NAME.fullmatch(filename):
        raise ApiError(404,"whis_media_not_found","Whis media is unavailable")
    root=Path(str(context.config.extensions.get("suite_root") or "")).resolve()/"data/children/communications/runtime/media"
    path=(root/filename).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ApiError(404,"whis_media_not_found","Whis media is unavailable")
    return FileResponse(path,headers={"Cache-Control":"private, max-age=300"})
