"""Meeting Father reads with confined artifact delivery metadata."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg2.extras import RealDictCursor


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


def list_meetings(connection: Any, *, limit: int = 200) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit), 500))
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id,source_record_id,source_system,event_at,title,summary,
                   body_text,metadata
            FROM palimpsest
            WHERE state='active' AND kind IN ('meeting','collector.meetings')
            ORDER BY event_at DESC,palimpsest_id
            LIMIT %s
            """
            , (safe_limit,)
        )
        rows = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    return {
        "schema_version": "suite-meetings-list-v1",
        "source_label": "source: palimpsest father",
        "meeting_counts": {"palimpsest_father": len(rows), "meeting_index_only": 0},
        "meetings": [
            {
                "meeting_id": str(row["palimpsest_id"]),
                "palimpsest_id": str(row["palimpsest_id"]),
                "source_record_id": str(row["source_record_id"]),
                "source_lane_id": str(row["source_system"]),
                "date": _iso(row["event_at"]),
                "title": str(row["title"] or row["source_record_id"]),
                "detail": str(row["summary"] or ""),
                "source_scope": "father",
                "duration_seconds": int((row.get("metadata") or {}).get("duration_seconds") or 0),
                "transcript_chars": len(str(row["body_text"] or "")),
            }
            for row in rows
        ],
    }


def _safe_ref(root: Path, value: Any) -> Path | None:
    if not value:
        return None
    candidate = Path(str(value))
    candidate = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def _manifest_paths(root: Path, manifest: dict[str, Any]) -> dict[str, Path]:
    artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), dict) else {}
    result: dict[str, Path] = {}
    for key, value in artifacts.items():
        path = _safe_ref(root, value)
        if path is not None:
            result[str(key)] = path
    return result


def _meeting_row(connection: Any, meeting_id: UUID) -> dict[str, Any] | None:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id,source_record_id,source_system,event_at,title,summary,
                   body_text,metadata
            FROM palimpsest
            WHERE palimpsest_id=%s AND state='active'
              AND kind IN ('meeting','collector.meetings')
            """,
            (meeting_id,),
        )
        row = cursor.fetchone()
    connection.rollback()
    return dict(row) if row else None


def meeting_detail(connection: Any, meeting_id: UUID, suite_root: Path) -> dict[str, Any] | None:
    row = _meeting_row(connection, meeting_id)
    if row is None:
        return None
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    manifest = metadata.get("artifact_manifest") if isinstance(metadata.get("artifact_manifest"), dict) else {}
    paths = _manifest_paths(suite_root, manifest)
    raw_transcript = str(row.get("body_text") or "")
    assignments = dict(metadata.get("speaker_assignments") or manifest.get("speaker_assignments") or {})
    transcript = raw_transcript
    for label, person in assignments.items():
        if not isinstance(person, dict):
            continue
        name = str(person.get("display_name") or label)
        if person.get("self_label"):
            name += f" ({person['self_label']})"
        transcript = re.sub(rf"(?m)(^|\s){re.escape(str(label))}:", lambda match: f"{match.group(1)}{name}:", transcript)
    detected_labels = sorted(set(re.findall(r"(?m)\b(Speaker\s+\d+)\s*:", raw_transcript, re.IGNORECASE)))
    versions = list(metadata.get("transcript_versions") or [])
    breakdown = ""
    breakdown_path = paths.get("meeting_breakdown_json") or paths.get("meeting_breakdown_md")
    if breakdown_path and breakdown_path.is_file():
        breakdown = breakdown_path.read_text(encoding="utf-8", errors="replace")[:500_000]
    screenshots: list[dict[str, Any]] = []
    index_path = paths.get("screenshots_index")
    if index_path and index_path.is_file():
        try:
            payload = json.loads(index_path.read_text(encoding="utf-8"))
            items = payload.get("items") if isinstance(payload, dict) else payload
            if isinstance(items, list):
                for index, item in enumerate(items[:200]):
                    if isinstance(item, dict):
                        screenshots.append({
                            "asset_url": f"/v2/meetings/{meeting_id}/assets/screenshot-{index}",
                            "time": item.get("time") or item.get("timestamp") or "",
                            "start_sec": item.get("start_sec") or item.get("timestamp_sec") or 0,
                            "detail": item.get("detail") or item.get("ocr_excerpt") or "",
                            "importance_score": item.get("importance_score") or 0,
                            "size_bytes": item.get("size_bytes") or 0,
                        })
        except (OSError, json.JSONDecodeError):
            screenshots = []
    video = paths.get("compressed_proxy")
    return {
        "schema_version": "suite-meeting-detail-v1",
        "meeting_id": str(meeting_id),
        "palimpsest_id": str(row["palimpsest_id"]),
        "title": str(row.get("title") or row.get("subject") or "Meeting"),
        "transcript": transcript,
        "transcript_versions": [{
            "source_version": int(item["source_version"]),
            "source": str(item.get("source") or "local"),
            "provider_model_id": str(item.get("provider_model_id") or ""),
            "chars": int(item.get("chars") or 0),
            "created_at": _iso(item.get("created_at")),
            "current": bool(item.get("current")),
        } for item in versions],
        "speaker_assignments": assignments,
        "detected_speaker_labels": detected_labels,
        "breakdown": breakdown,
        "artifacts": {"compressed_proxy": f"/v2/meetings/{meeting_id}/assets/video" if video and video.is_file() else ""},
        "artifact_summary": {
            "duration_sec": int(metadata.get("duration_seconds") or 0),
            "compressed_proxy_size_bytes": video.stat().st_size if video and video.is_file() else 0,
            "selected_screenshots": len(screenshots),
            "transcript_chars": len(transcript),
        },
        "screenshots": {"available": bool(screenshots), "items": screenshots},
        "parallel_context": [],
        "output_targets": [],
        "source": "palimpsest father",
    }


def meeting_asset(connection: Any, meeting_id: UUID, asset_key: str, suite_root: Path) -> Path | None:
    row = _meeting_row(connection, meeting_id)
    if row is None:
        return None
    # Product reads load the Father row.  The current Meeting Child manifest is
    # projected into Father metadata, so read it from that projection here.
    # The old lookup used a field that is not selected by _meeting_row, making
    # valid compressed Meeting videos return 404.
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    manifest = metadata.get("artifact_manifest") if isinstance(metadata.get("artifact_manifest"), dict) else {}
    paths = _manifest_paths(suite_root, manifest)
    if asset_key == "video":
        path = paths.get("compressed_proxy")
        return path if path and path.is_file() else None
    if not asset_key.startswith("screenshot-"):
        return None
    try:
        index = int(asset_key.removeprefix("screenshot-"))
    except ValueError:
        return None
    index_path = paths.get("screenshots_index")
    if not index_path or not index_path.is_file():
        return None
    try:
        payload = json.loads(index_path.read_text(encoding="utf-8"))
        items = payload.get("items") if isinstance(payload, dict) else payload
        item = items[index] if isinstance(items, list) else None
    except (OSError, json.JSONDecodeError, IndexError):
        return None
    if not isinstance(item, dict):
        return None
    return next((path for key in ("path", "file", "image_path") if (path := _safe_ref(suite_root, item.get(key))) and path.is_file()), None)
