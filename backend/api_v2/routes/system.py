"""Machine manifest and safe public-media metadata."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from fastapi.responses import FileResponse
from psycopg2.extras import RealDictCursor

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec


def manifest(context: RequestContext) -> dict[str, object]:
    document = context.config.extensions.get("route_manifest")
    if not callable(document):
        raise ApiError(503, "manifest_unavailable", "route manifest unavailable")
    return dict(document())


def public_media(context: RequestContext) -> dict[str, object]:
    public_id = str(context.request.path_params.get("media_public_id") or "")
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT allowlist.media_public_id, allowlist.palimpsest_id,
                       allowlist.media_kind, allowlist.content_type,
                       allowlist.byte_size, allowlist.content_hash::text,
                       allowlist.privacy_level::text, allowlist.expires_at,
                       allowlist.metadata
                FROM api_public_media_allowlist AS allowlist
                LEFT JOIN api_public_media_revocations AS revoked
                  USING(media_public_id)
                WHERE allowlist.media_public_id = %s
                  AND revoked.media_public_id IS NULL
                  AND (allowlist.expires_at IS NULL OR allowlist.expires_at > clock_timestamp())
                """,
                (public_id,),
            )
            row = cursor.fetchone()
        connection.rollback()
    finally:
        connection.close()
    if row is None:
        raise ApiError(404, "media_not_found", "media is not available")
    data = dict(row)
    data["palimpsest_id"] = str(data["palimpsest_id"])
    # storage_ref is intentionally not selected; only relative public IDs cross HTTP.
    return data


def media_content(context: RequestContext):
    try:
        father_id = UUID(str(context.request.path_params.get("palimpsest_id") or ""))
    except ValueError:
        raise ApiError(400, "invalid_media_id", "media identity is invalid", audit=True)
    connection = context.connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT asset.storage_ref,
                       CASE WHEN child.mime_type ~ '^[a-z0-9.+-]+/[A-Za-z0-9.+-]+$'
                            THEN child.mime_type ELSE asset.content_type END,
                       asset.content_hash::text
                FROM media child
                JOIN suite_media_assets_current asset USING(media_id)
                WHERE child.palimpsest_id = %s AND child.state = 'active'
                """,
                (father_id,),
            )
            row = cursor.fetchone()
        connection.rollback()
    finally:
        connection.close()
    if row is None:
        raise ApiError(404, "media_content_not_found", "media content is unavailable")
    root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
    path = (root / str(row[0])).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ApiError(404, "media_content_not_found", "media content is unavailable")
    if not path.is_file():
        raise ApiError(404, "media_content_not_found", "media content is unavailable")
    return FileResponse(path, media_type=str(row[1]), headers={"ETag": f'"{row[2]}"'})


def register(registry: RouteRegistry) -> None:
    registry.register(
        RouteSpec(
            route_id="media.content.get",
            method="GET",
            path="/v2/media-content/{palimpsest_id}",
            module="system",
            handler=media_content,
            mutation=False,
            scopes=(),
            auth_required=False,
            response_schema="binary-media-content",
            description="ID-only local Media bytes; filesystem locations never cross HTTP.",
        )
    )
    registry.register(
        RouteSpec(
            route_id="system.manifest",
            method="GET",
            path="/v2/manifest",
            module="system",
            handler=manifest,
            mutation=False,
            scopes=("read",),
            response_schema="route-manifest-v1",
            description="Machine-readable registry for every reachable API route.",
        )
    )
    registry.register(
        RouteSpec(
            route_id="media.metadata.get",
            method="GET",
            path="/v2/media/{media_public_id}",
            module="system",
            handler=public_media,
            mutation=False,
            scopes=("read",),
            response_schema="safe-media-metadata",
            description="Allowlisted media metadata without storage paths or stored secrets.",
        )
    )
