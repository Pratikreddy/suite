"""Redis-first X reads, safe post media, and Kafka-gated source actions."""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi.responses import FileResponse
from psycopg2.extras import RealDictCursor

from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import XSourceActionRequest
from ..read_cache import cache_key, redis_first_read


_MEDIA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,239}$")


def _media_index(root: Path) -> dict[str, list[dict[str, str]]]:
    result: dict[str, list[dict[str, str]]] = {}
    roots = (
        (root / "data/children/x/runtime/media").resolve(),
        (root / "data/children/x/runtime/screenshots").resolve(),
    )
    seen: set[tuple[str, str]] = set()
    for media_root in roots:
        if not media_root.is_dir():
            continue
        for path in sorted(media_root.iterdir()):
            name = path.name
            if not path.is_file() or not _MEDIA_NAME.fullmatch(name):
                continue
            match = re.match(r"^(?:thread_)?(\d+)[._-]", name)
            if not match:
                continue
            source_id = match.group(1)
            if (source_id, name) in seen:
                continue
            seen.add((source_id, name))
            kind = "video" if path.suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"} else "image"
            result.setdefault(source_id, []).append({"path": f"/v2/x/posts/{source_id}/media/{name}", "kind": kind, "storage": f"downloaded_{kind}"})
    return result


def _media_refs(root: Path, source_id: str) -> list[dict[str, str]]:
    if not source_id.isdigit():
        return []
    return _media_index(root).get(source_id, [])


def posts(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    if set(params.keys()) - {"limit"}:
        raise ApiError(400, "invalid_x_list", "X list filters are invalid", audit=True)
    try:
        limit = max(1, min(int(params.get("limit") or 100), 100))
    except ValueError:
        raise ApiError(400, "invalid_x_list", "X list filters are invalid", audit=True)

    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT count(*) AS total FROM (
                        SELECT DISTINCT ON (source_lane_registry_id, source_system, source_record_id) x_id
                        FROM x
                        ORDER BY source_lane_registry_id, source_system, source_record_id, source_version DESC
                    ) latest
                    """
                )
                total = int(cursor.fetchone()["total"])
                cursor.execute(
                    """
                    SELECT job_id, created_at, completed_at, result
                    FROM suite_jobs
                    WHERE lane='x_scraper' AND job_type='x.collect_fresh' AND status='succeeded'
                    ORDER BY created_at DESC, job_id DESC LIMIT 1
                    """
                )
                pull = cursor.fetchone()
                pull_ids: list[str] = []
                if pull is not None:
                    cursor.execute(
                        """
                        SELECT DISTINCT source_record_id
                        FROM x
                        WHERE source_version=1 AND created_at >= %s AND created_at <= %s
                        ORDER BY source_record_id
                        """,
                        (pull["created_at"], pull["completed_at"]),
                    )
                    pull_ids = [str(row["source_record_id"]) for row in cursor.fetchall()]
                scope_clause = "AND x.source_record_id = ANY(%s)" if pull is not None else ""
                scope_params: list[object] = [pull_ids] if pull is not None else []
                cursor.execute(
                    f"""
                    WITH latest_x AS (
                        SELECT DISTINCT ON (source_lane_registry_id, source_system, source_record_id) *
                        FROM x
                        ORDER BY source_lane_registry_id, source_system, source_record_id, source_version DESC
                    )
                    SELECT p.palimpsest_id, p.title, p.summary, p.body_text, p.event_at,
                           p.captured_at, p.source_record_id, p.links, x.author_handle,
                           x.metrics
                    FROM palimpsest p
                    JOIN latest_x x USING(palimpsest_id)
                    WHERE p.state='active' AND NOT x.is_tombstone
                    {scope_clause}
                    ORDER BY p.event_at DESC, p.palimpsest_id DESC
                    LIMIT %s
                    """,
                    (*scope_params, limit),
                )
                rows = [dict(row) for row in cursor.fetchall()]
            connection.rollback()
        finally:
            connection.close()
        root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
        media_by_post = _media_index(root)
        for row in rows:
            source_id = str(row.get("source_record_id") or "")
            row["summary"] = str(row.get("summary") or row.get("body_text") or "")[:400]
            row.pop("body_text", None)
            metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
            post_url = str(metrics.get("post_url") or "")
            if post_url and not row.get("links"):
                row["links"] = [{"url": post_url, "label": "Open on X"}]
            row["media_refs"] = media_by_post.get(source_id, [])
        return {
            "schema_version": "suite-x-posts-v1",
            "source_label": "source: palimpsest father; detail: child table/internal",
            "total": total,
            "latest_posts_total": len(pull_ids) if pull is not None else total,
            "latest_posts_basis": "latest_action_new_posts" if pull is not None else "father_latest",
            "last_pull_new": len(pull_ids),
            "last_pull_date": pull["completed_at"] if pull is not None else None,
            "rows": rows,
        }

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("x.posts", {"limit": limit}),
        loader=load,
    )


def media(context: RequestContext):
    source_id = str(context.request.path_params.get("source_id") or "")
    filename = str(context.request.path_params.get("filename") or "")
    if not source_id.isdigit() or not _MEDIA_NAME.fullmatch(filename):
        raise ApiError(404, "x_media_not_found", "X media is unavailable")
    allowed = {item["path"].rsplit("/", 1)[-1] for item in _media_refs(Path(str(context.config.extensions.get("suite_root") or "")).resolve(), source_id)}
    if filename not in allowed:
        raise ApiError(404, "x_media_not_found", "X media is unavailable")
    root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
    candidates = [
        (root / "data/children/x/runtime/media" / filename).resolve(),
        (root / "data/children/x/runtime/screenshots" / filename).resolve(),
    ]
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        raise ApiError(404, "x_media_not_found", "X media is unavailable")
    return FileResponse(path, media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream", headers={"Cache-Control": "private, max-age=300"})


def pull_status(context: RequestContext) -> dict[str, object]:
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT job_id, job_type, lane, status::text AS status, created_at, updated_at,
                       completed_at, heartbeat_at,
                       CASE WHEN status IN ('dead_letter','retry_wait') THEN left(last_error,240) ELSE '' END AS error,
                       CASE WHEN status='succeeded' THEN result ELSE '{}'::jsonb END AS result
                FROM suite_jobs WHERE lane='x_scraper' AND job_type='x.collect_fresh'
                ORDER BY created_at DESC, job_id DESC LIMIT 20
                """
            )
            rows = []
            for raw in cursor.fetchall():
                row = dict(raw)
                result = row.pop("result", {}) if isinstance(row.get("result"), dict) else {}
                row["counts"] = result.get("counts", {}) if row["status"] == "succeeded" else {}
                rows.append(row)
        connection.rollback()
    finally:
        connection.close()
    return {"schema_version": "suite-x-pull-status-v1", "rows": rows}


def source_action(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, XSourceActionRequest)
    connection = context.connection()
    try:
        job_type = "x.media_backfill" if body.action == "backfill_latest_media" else "x.collect_fresh"
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": job_type, "lane": "x_scraper", "lock_scope": "lane:x_scraper:collect",
            "payload": body.model_dump(), "priority": 100, "timeout_seconds": 3600,
        })
    except (ValueError, RuntimeError):
        raise ApiError(409, "x_job_conflict", "X pull conflicts with current state", audit=True)
    finally:
        connection.close()
    return HandlerResult({"created": created, "job": job}, 201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        "x.posts.list", "GET", "/v2/x/posts", "x", posts, False, (),
        auth_required=False, response_schema="suite-x-posts-v1",
        description="Redis-first X post Fathers with safe ID-only local media references.",
    ))
    registry.register(RouteSpec(
        "x.media.get", "GET", "/v2/x/posts/{source_id}/media/{filename}", "x", media, False, (),
        auth_required=False, response_schema="binary-x-media",
        description="Serve allowlisted X post media by post identity; storage paths never cross HTTP.",
    ))
    registry.register(RouteSpec(
        "x.pulls.status", "GET", "/v2/x/pull-status", "x", pull_status, False, (),
        auth_required=False, response_schema="suite-x-pull-status-v1",
        description="Small sanitized X pull history in the shared action-card format.",
    ))
    registry.register(RouteSpec(
        "x.source_action.create", "POST", "/v2/x/source-actions", "x", source_action,
        True, ("admin", "jobs.write"), request_model=XSourceActionRequest,
        response_schema="job", idempotency_required=True, confirmation_required=True,
        description="Queue the approved X pull; Twit writes source detail before typed Child/Father sync.",
    ))
