"""One-time, idempotent recovery of preserved Meeting artifacts into Child + Father."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from psycopg2.extras import Json, RealDictCursor

from backend.collectors.contracts import NormalizedRecord
from backend.collectors.registry import LANES
from backend.collectors.service import _insert_child
from backend.db.connection import connect
from backend.db.ids import palimpsest_id, stable_uuid
from backend.projection.contracts import ChildIdentity, FatherProjection, sha256_json
from backend.projection.service import project_child


_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2}).*?-at-(\d{1,2})-(\d{2})-(\d{2})-(am|pm)$")
_CLEANED_MEETING = re.compile(r"^\d{4}-\d{2}-\d{2}-amaatra-pes-cleaned-extract\.md$")
_USER_APPROVED_LEGACY_VIDEOS = {
    "2026-05-04_meeting-1-screen-recording-2026-05-04-compressed",
    "2026-05-04_meeting-2-output",
    "2026-05-25_screen-recording-2026-05-25-at-11-03-30-am",
    "2026-05-25_screen-recording-2026-05-25-at-3-07-06-pm",
}


def _event_at(source_record_id: str, fallback: datetime) -> datetime:
    match = _STAMP.search(source_record_id)
    if not match:
        return fallback
    day, hour, minute, second, period = match.groups()
    hour_value = int(hour) % 12 + (12 if period == "pm" else 0)
    return datetime.fromisoformat(f"{day}T{hour_value:02d}:{minute}:{second}").replace(tzinfo=ZoneInfo("Asia/Kolkata"))


def _relative_manifest(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    def sanitize(value: Any) -> Any:
        if isinstance(value, dict):
            return {str(key): sanitize(item) for key, item in value.items() if str(key) not in {"service_root", "source_path", "original_path", "archive_path"}}
        if isinstance(value, list):
            return [sanitize(item) for item in value]
        if isinstance(value, str):
            value = value.replace(str(root) + "/", "")
            if Path(value).is_absolute():
                path = Path(value).resolve()
                try:
                    return str(path.relative_to(root))
                except ValueError:
                    return "[external-path-redacted]"
            value = re.sub(r"/(?:Users|private|tmp|var|home)/[^\s\"']+", "[local-path-redacted]", value)
            return value
        return value

    cleaned = sanitize({key: value for key, value in manifest.items() if key not in {"service_root", "source"}})
    artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), dict) else {}
    safe: dict[str, Any] = {}
    for key, value in artifacts.items():
        if not isinstance(value, str):
            safe[key] = value
            continue
        path = Path(value).resolve() if Path(value).is_absolute() else (root / value).resolve()
        try:
            safe[key] = str(path.relative_to(root))
        except ValueError:
            continue
    cleaned["artifacts"] = safe
    return cleaned


def recover(connection: Any, root: Path) -> dict[str, int]:
    library = root / "data" / "children" / "meetings" / "library"
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (type_stable_id) * FROM meetings
            WHERE state = 'active' AND is_tombstone = false
            ORDER BY type_stable_id, source_version DESC
            """
        )
        rows = [dict(row) for row in cursor.fetchall()]
    inserted = fathers = unchanged = 0
    for row in rows:
        manifest_path = library / str(row["source_record_id"]) / "manifest.json"
        if not manifest_path.is_file():
            unchanged += 1
            continue
        manifest_raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = _relative_manifest(root, manifest_raw)
        artifacts = manifest.get("artifacts", {})
        transcript_path = (root / str(artifacts.get("transcript_text", ""))).resolve()
        transcript = transcript_path.read_text(encoding="utf-8", errors="replace") if transcript_path.is_file() else ""
        duration = max(0, int(float(artifacts.get("transcript_duration_sec") or 0)))
        event_at = _event_at(str(row["source_record_id"]), row["event_at"])
        payload = {
            "source_record_id": row["source_record_id"], "subject": row["subject"],
            "transcript_text": transcript, "duration_seconds": duration,
            "artifact_manifest": manifest, "event_at": event_at.isoformat(),
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
        if str(row["content_hash"]) == digest:
            unchanged += 1
        else:
            version = int(row["source_version"]) + 1
            child_id = stable_uuid("collector.child", "meetings", row["row_type_registry_id"], row["source_lane_registry_id"], row["source_record_id"], version)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO meetings(
                      meeting_id,row_type_registry_id,source_lane_registry_id,palimpsest_id,row_type,
                      source_lane_id,type_stable_id,source_system,source_record_id,source_version,
                      privacy_level,state,is_tombstone,event_at,observed_at,captured_at,tombstoned_at,
                      source_cursor,content_hash,lineage,original_payload,source_meeting_id,subject,
                      transcript_text,duration_seconds,artifact_manifest
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'active',false,%s,%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (child_id,row["row_type_registry_id"],row["source_lane_registry_id"],row["palimpsest_id"],row["row_type"],
                     row["source_lane_id"],row["type_stable_id"],row["source_system"],row["source_record_id"],version,
                     row["privacy_level"],event_at,row["observed_at"],row["captured_at"],f"artifact-recovery:{digest[:16]}",digest,
                     Json({"recovered_from_child_id":str(row["meeting_id"]),"artifact_manifest":"workspace-preserved"}),Json({"recovery":"workspace-preserved-artifacts","source_record_id":row["source_record_id"],"content_hash":digest}),
                     row["source_meeting_id"],row["subject"],transcript,duration,Json(manifest))
                )
            inserted += 1
        summary = f"transcript {len(transcript):,} chars · {int(artifacts.get('selected_screenshots') or 0)} screenshots · {int(artifacts.get('bucket_count') or 0)} frames"
        father_meta = {"meeting_id":str(row["source_record_id"]),"duration_seconds":duration,"transcript_chars":len(transcript)}
        father_hash = hashlib.sha256(json.dumps({"title":row["subject"],"summary":summary,"body":transcript,"event_at":event_at.isoformat(),"metadata":father_meta},sort_keys=True).encode()).hexdigest()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO palimpsest(palimpsest_id,row_type_registry_id,source_lane_registry_id,type_stable_id,kind,title,summary,body_text,state,source_system,source_record_id,event_at,captured_at,privacy_level,content_hash,tags,links,metadata)
                VALUES (%s,%s,%s,%s,'meeting',%s,%s,%s,'active',%s,%s,%s,%s,%s,%s,%s,'[]'::jsonb,%s)
                ON CONFLICT (palimpsest_id) DO UPDATE SET title=EXCLUDED.title,summary=EXCLUDED.summary,body_text=EXCLUDED.body_text,state='active',event_at=EXCLUDED.event_at,captured_at=EXCLUDED.captured_at,content_hash=EXCLUDED.content_hash,tags=EXCLUDED.tags,metadata=EXCLUDED.metadata,updated_at=clock_timestamp()
                """,
                (row["palimpsest_id"],row["row_type_registry_id"],row["source_lane_registry_id"],row["type_stable_id"],row["subject"],summary,transcript,row["source_system"],row["source_record_id"],event_at,max(row["captured_at"],event_at),row["privacy_level"],father_hash,["meeting",str(row["source_lane_id"])],Json(father_meta))
            )
        fathers += 1
        from backend.meetings.repository import refresh_father_projection
        refresh_father_projection(connection, row["palimpsest_id"])
    connection.commit()
    return {"children_appended": inserted, "fathers_upserted": fathers, "unchanged": unchanged}


def recover_processed_meeting(connection: Any, root: Path, source_id: str) -> dict[str, Any]:
    """Register one newly processed Meeting directory as Child + Father.

    This is intentionally scoped to the exact source requested by the current
    job.  It does not promote unrelated preserved/legacy directories.
    """

    library = (root / "data" / "children" / "meetings" / "library").resolve()
    directory = (library / source_id).resolve()
    if directory.parent != library or directory.name != source_id:
        raise RuntimeError("processed Meeting identity is invalid")
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("processed Meeting manifest is missing")

    spec = LANES["meetings"]
    father_id = palimpsest_id(spec.row_type_registry_id, spec.source_lane_registry_id, source_id)
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT meeting_id,palimpsest_id FROM meetings WHERE source_record_id=%s AND state='active' AND is_tombstone=false ORDER BY source_version DESC LIMIT 1",
            (source_id,),
        )
        existing = cursor.fetchone()
    connection.rollback()
    if existing:
        return {
            "inserted": False,
            "meeting_id": str(existing["meeting_id"]),
            "palimpsest_id": str(existing["palimpsest_id"]),
        }

    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest = _relative_manifest(root, raw_manifest)
    artifacts = dict(manifest.get("artifacts") or {})
    proxy = (root / str(artifacts.get("compressed_proxy") or "")).resolve()
    audio = (root / str(artifacts.get("audio_wav") or "")).resolve()
    if not proxy.is_file() or not audio.is_file():
        raise RuntimeError("processed Meeting compression or audio is missing")

    transcript = ""
    transcript_value = str(artifacts.get("transcript_text") or "")
    if transcript_value:
        transcript_path = (root / transcript_value).resolve()
        if transcript_path.is_file():
            transcript = transcript_path.read_text(encoding="utf-8", errors="replace")
    source_meta = raw_manifest.get("source") if isinstance(raw_manifest.get("source"), dict) else {}
    media_meta = source_meta.get("metadata") if isinstance(source_meta.get("metadata"), dict) else {}
    duration = max(0, int(float(media_meta.get("duration_sec") or artifacts.get("transcript_duration_sec") or 0)))
    frame_dir = (root / str(artifacts.get("frames_10s") or "")).resolve()
    frame_count = len(list(frame_dir.glob("*.jpg"))) if frame_dir.is_dir() else 0
    event_at = _event_at(source_id, datetime.fromtimestamp(proxy.stat().st_mtime, tz=ZoneInfo("UTC")))
    captured_at = max(event_at, datetime.fromtimestamp(manifest_path.stat().st_mtime, tz=ZoneInfo("UTC")))
    manifest.update({
        "transcript_source": "local" if transcript else "pending_paid",
        "recovery_basis": "current_user_requested_meeting_job",
    })
    title = source_id.replace("-", " ")
    summary = f"transcript {len(transcript):,} chars · {int(artifacts.get('selected_screenshots') or 0)} screenshots · {frame_count} frames"
    original = {"recovery": "current-processed-meeting", "source_record_id": source_id}
    typed = {
        "source_meeting_id": source_id,
        "subject": title,
        "transcript_text": transcript,
        "duration_seconds": duration,
        "artifact_manifest": manifest,
    }
    content_hash = sha256_json({"original_payload": original, "typed": typed, "is_tombstone": False})
    record = NormalizedRecord(
        source_record_id=source_id,
        requested_version=1,
        event_at=event_at,
        observed_at=captured_at,
        privacy_level=spec.privacy_default,
        title=title,
        summary=summary,
        body_text=transcript,
        original_payload=original,
        typed=typed,
    )
    child_id = stable_uuid(
        "collector.child", spec.lane, spec.row_type_registry_id,
        spec.source_lane_registry_id, source_id, 1,
    )
    lineage = {"recovery_source": "current-processed-meeting", "deletion_performed": False}
    _insert_child(
        connection, spec, child_id=child_id, father_id=father_id,
        source_version=1, record=record, source_cursor=json.dumps(original, sort_keys=True),
        content_hash=content_hash, lineage=lineage,
    )
    identity = ChildIdentity(
        child_table="meetings", child_id=child_id,
        row_type_registry_id=spec.row_type_registry_id,
        source_lane_registry_id=spec.source_lane_registry_id,
        palimpsest_id=father_id, row_type=spec.row_type,
        source_lane_id=spec.source_lane_id, type_stable_id=source_id,
        source_system=spec.source_system, source_record_id=source_id,
        source_version=1, privacy_level=spec.privacy_default,
        event_at=event_at, captured_at=captured_at, content_hash=content_hash,
        lineage=lineage,
    )
    projection = FatherProjection(
        kind="collector.meetings", title=title, summary=summary,
        body_text=transcript, privacy_level=spec.privacy_default,
        state="active", tags=("collector", "meetings", "meeting", "desktop_meetings"),
        metadata={
            "duration_seconds": duration,
            "transcript_chars": len(transcript),
            "artifact_detail": "postgresql.meetings child",
            "transcript_source": manifest["transcript_source"],
        },
    )
    project_child(connection, identity, projection)
    # A Meeting product page is Father-only.  Finish the initial projection
    # with the current Child manifest so video, screenshots and version data
    # are immediately available without a later paid-transcript write.
    from backend.meetings.repository import refresh_father_projection
    refresh_father_projection(connection, father_id)
    connection.commit()
    return {"inserted": True, "meeting_id": str(child_id), "palimpsest_id": str(father_id)}


def recover_missing_cleaned_meetings(connection: Any, root: Path) -> dict[str, Any]:
    """Recover only legacy directories carrying the approved cleaned-meeting marker.

    Older processing experiments remain preserved on disk but are not silently
    promoted to product Meetings.
    """

    library = root / "data" / "children" / "meetings" / "library"
    spec = LANES["meetings"]
    inserted: list[str] = []
    unchanged: list[str] = []
    for directory in sorted(path for path in library.iterdir() if path.is_dir()):
        cleaned = next((path for path in directory.rglob("*.md") if _CLEANED_MEETING.fullmatch(path.name)), None)
        explicitly_approved = directory.name in _USER_APPROVED_LEGACY_VIDEOS
        if cleaned is None and not explicitly_approved:
            continue
        source_id = directory.name
        father_id = palimpsest_id(spec.row_type_registry_id, spec.source_lane_registry_id, source_id)
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM meetings WHERE palimpsest_id=%s LIMIT 1", (father_id,))
            if cursor.fetchone():
                unchanged.append(source_id)
                continue
        proxy = next(directory.glob("compressed/*.proxy.mp4"), None)
        audio = next(directory.glob("audio/*.wav"), None)
        transcript_json = next(directory.glob("transcripts_whisper/*.audio.json"), None)
        if proxy is None or audio is None or transcript_json is None:
            raise RuntimeError(f"cleaned Meeting evidence is incomplete: {source_id}")
        payload = json.loads(transcript_json.read_text(encoding="utf-8"))
        transcript = str(payload.get("text") or "").strip()
        segments = payload.get("segments") if isinstance(payload.get("segments"), list) else []
        duration = max(0, int(float((segments[-1] if segments else {}).get("end") or 0)))
        frames = list(directory.glob("frames_10s/*.jpg"))
        screenshot_index = directory / "screenshots_index_mlx.json"
        artifacts = {
            "compressed_proxy": str(proxy.relative_to(root)),
            "audio_wav": str(audio.relative_to(root)),
            "transcript_json": str(transcript_json.relative_to(root)),
            "frames_10s": str((directory / "frames_10s").relative_to(root)),
            "bucket_count": len(frames),
            "selected_screenshots": 0,
            "transcript_duration_sec": duration,
        }
        if cleaned is not None:
            artifacts["cleaned_extract"] = str(cleaned.relative_to(root))
        if screenshot_index.is_file():
            artifacts["screenshots_index"] = str(screenshot_index.relative_to(root))
            try:
                shot_payload = json.loads(screenshot_index.read_text(encoding="utf-8"))
                shot_items = shot_payload.get("items") if isinstance(shot_payload, dict) else shot_payload
                artifacts["selected_screenshots"] = len(shot_items) if isinstance(shot_items, list) else 0
            except (OSError, json.JSONDecodeError):
                pass
        event_at = _event_at(source_id, datetime.fromtimestamp(proxy.stat().st_mtime, tz=ZoneInfo("UTC")))
        captured_at = max(event_at, datetime.fromtimestamp(proxy.stat().st_mtime, tz=ZoneInfo("UTC")))
        manifest = {
            "schema": "meetings.recovered-cleaned.v1",
            "status": "legacy_cleaned_meeting_recovered",
            "artifacts": artifacts,
            "transcript_source": "local",
            "transcript_model": "whisper",
            "recovery_basis": "user-approved-preserved-video" if explicitly_approved else "amaatra-pes-cleaned-extract",
        }
        title = source_id.replace("-", " ")
        summary = f"transcript {len(transcript):,} chars · {artifacts['selected_screenshots']} screenshots · {len(frames)} frames"
        original = {"recovery": "workspace-preserved-cleaned-meeting", "source_record_id": source_id}
        typed = {"source_meeting_id": source_id, "subject": title, "transcript_text": transcript, "duration_seconds": duration, "artifact_manifest": manifest}
        content_hash = sha256_json({"original_payload": original, "typed": typed, "is_tombstone": False})
        record = NormalizedRecord(source_record_id=source_id, requested_version=1, event_at=event_at, observed_at=captured_at, privacy_level=spec.privacy_default, title=title, summary=summary, body_text=transcript, original_payload=original, typed=typed)
        child_id = stable_uuid("collector.child", spec.lane, spec.row_type_registry_id, spec.source_lane_registry_id, source_id, 1)
        lineage = {"recovery_source": "workspace-preserved-cleaned-meeting", "deletion_performed": False}
        _insert_child(connection, spec, child_id=child_id, father_id=father_id, source_version=1, record=record, source_cursor=json.dumps(original, sort_keys=True), content_hash=content_hash, lineage=lineage)
        identity = ChildIdentity(child_table="meetings", child_id=child_id, row_type_registry_id=spec.row_type_registry_id, source_lane_registry_id=spec.source_lane_registry_id, palimpsest_id=father_id, row_type=spec.row_type, source_lane_id=spec.source_lane_id, type_stable_id=source_id, source_system=spec.source_system, source_record_id=source_id, source_version=1, privacy_level=spec.privacy_default, event_at=event_at, captured_at=captured_at, content_hash=content_hash, lineage=lineage)
        projection = FatherProjection(kind="collector.meetings", title=title, summary=summary, body_text=transcript, privacy_level=spec.privacy_default, state="active", tags=("collector", "meetings", "meeting", "desktop_meetings"), metadata={"duration_seconds": duration, "transcript_chars": len(transcript), "artifact_detail": "postgresql.meetings child", "recovery_basis": manifest["recovery_basis"]})
        project_child(connection, identity, projection)
        inserted.append(source_id)
    connection.commit()
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(DISTINCT palimpsest_id) FROM meetings WHERE state='active' AND is_tombstone=false")
        visible_total = int(cursor.fetchone()[0])
    connection.rollback()
    return {"inserted": inserted, "unchanged": unchanged, "visible_total": visible_total}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    connection = connect(args.dsn)
    try:
        print(json.dumps(recover(connection, args.root.resolve()), sort_keys=True))
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
