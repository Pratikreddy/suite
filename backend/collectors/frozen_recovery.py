"""Idempotent typed recovery from the frozen Claude-era PostgreSQL database."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from psycopg2.extras import RealDictCursor

from backend.collectors.contracts import NormalizedRecord
from backend.collectors.registry import LANES
from backend.collectors.service import _insert_child
from backend.db.ids import palimpsest_id, registry_id, stable_uuid
from backend.projection.contracts import ChildIdentity, FatherProjection, sha256_json
from backend.projection.service import project_child


SOURCE_DATABASE = "suite_old_backend_20260710"
RECOVERY_LANES = {
    "meetings": ("desktop_meetings",),
    "media": ("screenshots", "media_library", "pratikr_proof"),
    "communications": ("whis",),
    "finances": ("union_bank", "phonepe"),
    "youtube": ("youtube_takeout",),
    "switchboard": ("task_ledger",),
    "x": ("x_scraper",),
}


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(str(value or "{}"))
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _time(value: Any) -> tuple[datetime, str]:
    text = str(value or "").strip()
    precision = "date_only" if len(text) == 10 else "timestamp"
    if len(text) == 10:
        text += "T00:00:00+00:00"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=UTC), "unknown_date"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC), precision


def _sha(value: Any) -> str:
    text = str(value or "").lower()
    return text if len(text) == 64 and all(ch in "0123456789abcdef" for ch in text) else hashlib.sha256(text.encode()).hexdigest()


def _typed(table: str, row: dict[str, Any], event_at: datetime) -> dict[str, Any]:
    meta = _json(row.get("metadata_json"))
    source_id = str(row.get("source_record_id") or row.get(f"{table[:-1]}_id") or "")
    if table == "meetings":
        return {"source_meeting_id": source_id, "subject": str(row.get("title") or source_id), "transcript_text": str(row.get("transcript_text") or ""), "duration_seconds": int(meta.get("duration_seconds") or 0), "artifact_manifest": {}}
    if table == "media":
        return {"media_kind": str(row.get("media_type") or row.get("row_type") or "media").lower().replace(" ", "_"), "mime_type": str(row.get("mime_type") or ""), "original_sha256": _sha(row.get("image_sha256") or row.get("content_hash") or source_id), "size_bytes": int(row.get("original_size_bytes") or row.get("stored_size_bytes") or 0), "dimensions": {"width": int(row.get("image_width") or 0), "height": int(row.get("image_height") or 0)}}
    if table == "communications":
        return {"conversation_id": str(row.get("conversation_id") or row.get("room_id") or source_id), "event_id": str(row.get("event_id") or source_id), "sender": str(row.get("sender") or ""), "message_type": str(row.get("message_type") or "m.text"), "body_text": str(row.get("summary") or ""), "attachments": []}
    if table == "finances":
        return {"transaction_date": event_at.date().isoformat(), "description_text": str(row.get("description_text") or row.get("summary") or source_id), "amount_minor": int(row.get("amount_signed_paise") or 0), "currency": str(row.get("currency") or "INR"), "account_ref": str(row.get("account_id") or "")}
    if table == "youtube":
        return {"video_id": source_id, "channel_id": str(meta.get("channel_id") or ""), "title": str(row.get("title") or source_id), "watch_action": str(meta.get("watch_action") or "observed")}
    if table == "switchboard":
        return {"control_event_type": "task", "subject_key": source_id, "actor": str(meta.get("actor") or ""), "status_from": str(meta.get("status_from") or ""), "status_to": str(meta.get("status_to") or ""), "details": {"legacy_summary": str(row.get("summary") or "")}}
    if table == "x":
        return {"author_handle": str(meta.get("author_handle") or ""), "post_text": str(row.get("post_text") or row.get("summary") or ""), "conversation_id": str(meta.get("conversation_id") or ""), "metrics": {}}
    raise ValueError(f"unsupported recovery table: {table}")


def recover_frozen_children(source: Any, target: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for table, lanes in RECOVERY_LANES.items():
        inserted = unchanged = 0
        with source.cursor(cursor_factory=RealDictCursor) as cursor:
            where = "source_lane_id = ANY(%s)"
            params: list[Any] = [list(lanes)]
            if table == "x":
                where += " AND row_type = 'post'"
            cursor.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY source_lane_id, source_record_id", params)
            rows = [dict(row) for row in cursor.fetchall()]
        for row in rows:
            source_lane = str(row["source_lane_id"])
            base = LANES[table]
            spec = replace(base, source_lane_id=source_lane, source_lane_registry_id=registry_id("source_lane", table, source_lane))
            source_id = str(row.get("source_record_id") or "").strip()
            if not source_id:
                raise ValueError(f"{table} recovery row lacks source_record_id")
            father_id = palimpsest_id(spec.row_type_registry_id, spec.source_lane_registry_id, source_id)
            with target.cursor() as cursor:
                cursor.execute(f"SELECT 1 FROM {table} WHERE palimpsest_id = %s", (father_id,))
                if cursor.fetchone():
                    unchanged += 1
                    continue
            event_at, precision = _time(row.get("event_at") or row.get("happened_at"))
            captured_at, _ = _time(row.get("captured_at") or row.get("created_at") or event_at.isoformat())
            if captured_at < event_at:
                captured_at = event_at
            typed = _typed(table, row, event_at)
            original = {"frozen_database": SOURCE_DATABASE, "old_table": table, "old_primary_id": str(row.get(base.id_column) or ""), "old_palimpsest_id": str(row.get("palimpsest_id") or ""), "old_content_hash": str(row.get("content_hash") or ""), "old_row_type": str(row.get("row_type") or ""), "old_source_lane_id": source_lane, "event_at": str(row.get("event_at") or row.get("happened_at") or "")}
            record = NormalizedRecord(source_record_id=source_id, requested_version=1, event_at=event_at, observed_at=captured_at, privacy_level=spec.privacy_default, title=str(row.get("title") or f"{table} {source_id}"), summary=str(row.get("summary") or ""), body_text=str(row.get("transcript_text") or row.get("post_text") or row.get("description_text") or row.get("summary") or ""), original_payload=original, typed=typed)
            content_hash = sha256_json({"original_payload": original, "typed": typed, "is_tombstone": False})
            child_id = stable_uuid("collector.child", spec.lane, spec.row_type_registry_id, spec.source_lane_registry_id, source_id, 1)
            lineage = {"recovery_source": SOURCE_DATABASE, "old_table": table, "old_primary_id": original["old_primary_id"], "old_content_hash": original["old_content_hash"], "deletion_performed": False}
            _insert_child(target, spec, child_id=child_id, father_id=father_id, source_version=1, record=record, source_cursor=json.dumps({"frozen_database": SOURCE_DATABASE, "source_record_id": source_id}, sort_keys=True), content_hash=content_hash, lineage=lineage)
            identity = ChildIdentity(child_table=table, child_id=child_id, row_type_registry_id=spec.row_type_registry_id, source_lane_registry_id=spec.source_lane_registry_id, palimpsest_id=father_id, row_type=spec.row_type, source_lane_id=source_lane, type_stable_id=source_id, source_system=spec.source_system, source_record_id=source_id, source_version=1, privacy_level=spec.privacy_default, event_at=event_at, captured_at=captured_at, content_hash=content_hash, lineage=lineage)
            projection = FatherProjection(kind=f"collector.{table}", title=record.title, summary=record.summary, body_text=record.body_text, privacy_level=record.privacy_level, state="active", tags=("collector", table, spec.row_type, source_lane), metadata={"recovery_source": SOURCE_DATABASE, "source_event_at": event_at.isoformat(), "event_time_basis": "source_event" if precision != "unknown_date" else "unknown", "event_time_precision": precision, "old_palimpsest_id": original["old_palimpsest_id"]})
            project_child(target, identity, projection)
            inserted += 1
        target.commit()
        result[table] = {"selected": len(rows), "inserted": inserted, "unchanged": unchanged, "source_lanes": list(lanes)}
    source.rollback()
    return result
