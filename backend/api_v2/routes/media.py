"""Explicit local Desktop-image intake into the canonical media collector."""

from __future__ import annotations

import hashlib
from pathlib import Path

from backend.children.media.media_ingest import IMAGE_SUFFIXES, ingest
from backend.collectors.providers import FixtureProvider
from backend.collectors.service import run_collector
from backend.collectors.media_asset_recovery import record_media_asset
from backend.path_policy import DESKTOP_ROOT

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import DesktopMediaIngestRequest


def _desktop_images(*, screenshots_only: bool = False) -> list[Path]:
    return sorted(
        (
            path for path in DESKTOP_ROOT.iterdir()
            if path.is_file()
            and path.suffix.lower() in IMAGE_SUFFIXES
            and (
                not screenshots_only
                or path.name.startswith(("Screenshot ", "Screen Shot ", "Touch Bar Shot "))
            )
        ),
        key=lambda path: (path.stat().st_mtime, path.name),
    )


def ingest_desktop(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, DesktopMediaIngestRequest)
    if body.clear_source:
        raise ApiError(
            409,
            "desktop_media_source_clear_not_approved",
            "Desktop media intake never clears source files; clearing requires a separate approved action",
            audit=True,
        )
    root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
    media_root = root / "data" / "children" / "media" / "runtime"
    entries: list[dict[str, object]] = []
    failures: list[str] = []
    selected_paths = _desktop_images(
        screenshots_only=body.selection == "screenshots"
    )[body.offset : body.offset + body.limit]
    for path in selected_paths:
        try:
            entry = ingest(
                path,
                media_root,
                tags=["desktop", "image"],
                row_type="desktop_image",
                source_lane_id="local_media",
                source_provider="desktop_media_api",
                lossless=True,
                clear_source=body.clear_source,
            )
            entries.append(entry)
        except Exception:
            failures.append(path.name)
    if failures:
        raise ApiError(422, "desktop_media_ingest_failed", "one or more Desktop images could not be ingested", audit=True)

    records = []
    for entry in entries:
        records.append({
            "id": str(entry["id"]),
            "title": str(entry["title"]),
            "summary": str(entry["mime_type"]),
            "media_kind": "image",
            "mime_type": str(entry["mime_type"]),
            "original_sha256": str(entry["image_sha256"]),
            "size_bytes": int(entry["original_size_bytes"]),
            "dimensions": {"width": int(entry["image_width"]), "height": int(entry["image_height"])},
            "event_at": str(entry["happened_at"]),
            "observed_at": str(entry["captured_at"]),
            "privacy_level": "private",
            "payload": {
                "asset_id": str(entry["id"]),
                "compression_mode": str(entry["compression_mode"]),
                "compression_quality": int(entry["compression_quality"]),
                "source_cleared": bool(entry["source_cleared"]),
            },
        })
    digest = hashlib.sha256(
        "\n".join(sorted(str(entry["image_sha256"]) for entry in entries)).encode()
    ).hexdigest()[:24]
    provider = FixtureProvider(
        records,
        provider_name="media_intake",
        configuration_key=f"desktop-images-api-v1:{digest}",
    )
    connection = context.connection()
    try:
        result = run_collector(
            connection,
            "media",
            provider,
            idempotency_key=f"media:desktop:{digest}",
            limit=max(1, len(records)),
        )
        asset_receipts = 0
        with connection.cursor() as cursor:
            for entry in entries:
                cursor.execute(
                    "SELECT media_id FROM media WHERE original_sha256=%s AND state='active' "
                    "ORDER BY source_version DESC LIMIT 1",
                    (str(entry["image_sha256"]),),
                )
                row = cursor.fetchone()
                if row is not None:
                    asset_receipts += int(record_media_asset(
                        connection,
                        root,
                        row[0],
                        Path(str(entry["stored_path"])),
                        {"source": "media.desktop.ingest", "path_exposed_over_http": False},
                    ))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return HandlerResult({
        "status": "ok",
        "found": len(entries),
        "offset": body.offset,
        "next_offset": body.offset + len(entries),
        "selection": body.selection,
        "collector": {
            "inserted": result.records_inserted,
            "unchanged": result.records_unchanged,
            "father_ids": list(result.father_ids),
            "asset_receipts": asset_receipts,
        },
        "clear_source": body.clear_source,
    }, 201 if not result.replayed else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="media.desktop.ingest", method="POST", path="/v2/media/desktop-ingests",
        module="media", handler=ingest_desktop, mutation=True, scopes=("admin", "collectors.write"),
        request_model=DesktopMediaIngestRequest, response_schema="media-desktop-ingest-v1",
        idempotency_required=True, confirmation_required=True,
        description="Explicit local-only Desktop image intake through the canonical media collector.",
    ))
