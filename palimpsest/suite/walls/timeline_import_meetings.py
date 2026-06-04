"""Convert meeting-library metadata into Palimpsest timeline rows."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls.timeline_records import build_meeting_timeline_row


DEFAULT_SWEEP_PATH = (
    Path(__file__).resolve().parents[3]
    / "sysdocs"
    / "documentation"
    / "2026-06-01-suite-v1-meeting-library-full-sweep.json"
)
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))
DATE_RE = re.compile(r"(20\d{2})[-_](\d{2})[-_](\d{2})")
TIME_RE = re.compile(r"\bat[-_\s]+(\d{1,2})[-_.:](\d{2})(?:[-_.:](\d{2}))?[-_\s]*(am|pm)?\b")
RAW_PAYLOAD_KEYS = frozenset({"raw_text", "content", "body", "transcript", "transcript_text", "messages", "message_text", "text", "media", "binary_media", "audio", "video", "image", "screenshot"})


def import_meeting_timeline_file(path: str | Path = DEFAULT_SWEEP_PATH, *, ingested_at: str | None = None) -> dict[str, Any]:
    """Load a meeting-library sweep JSON file and convert it to timeline rows."""
    payload = json.loads(Path(path).read_text())
    return build_meeting_timeline_import(payload, ingested_at=ingested_at)


def build_meeting_timeline_import(payload: Mapping[str, Any], *, ingested_at: str | None = None) -> dict[str, Any]:
    """Return rows plus rejects; never writes data or embeds raw artifacts."""
    generated_at = _text(payload.get("generated_at"))
    ingest_time = _text(ingested_at) or generated_at
    rows: list[dict[str, Any]] = []
    rejects: list[dict[str, str]] = []
    records = payload.get("records", ())
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise SourceRegistryError("records must be a sequence")

    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            rejects.append({"index": str(index), "meeting_id": "", "reason": "record_not_mapping"})
            continue
        try:
            rows.append(_build_row(record, generated_at=generated_at, ingested_at=ingest_time))
        except (SourceRegistryError, ValueError) as exc:
            rejects.append(
                {
                    "index": str(index),
                    "meeting_id": _text(record.get("meeting_id")),
                    "manifest_ref": _text(record.get("manifest_ref")),
                    "reason": str(exc) or "invalid_meeting_record",
                }
            )

    return {
        "schema_version": "palimpsest-meeting-timeline-import-v1",
        "source_ref": _text(payload.get("report")) or str(DEFAULT_SWEEP_PATH),
        "generated_at": generated_at,
        "ingested_at": ingest_time,
        "counts": {"source_records": len(records), "timeline_rows": len(rows), "rejects": len(rejects)},
        "rows": rows,
        "rejects": rejects,
    }


def _build_row(record: Mapping[str, Any], *, generated_at: str, ingested_at: str) -> dict[str, Any]:
    source_record = _mapping(record.get("source_record"), "source_record")
    raw_ref = _mapping(record.get("raw_source_ref"), "raw_source_ref")
    meeting_id = _required(record.get("meeting_id") or source_record.get("display_name"), "meeting_id")
    manifest_ref = _required(record.get("manifest_ref"), "manifest_ref")
    captured_at = _required(source_record.get("created_at") or raw_ref.get("created_at") or generated_at, "captured_at")
    if not ingested_at:
        raise SourceRegistryError("ingested_at is required")
    event_at, event_meta = _derive_event_at(record, source_record, raw_ref, captured_at)
    metadata = _row_metadata(record, source_record, raw_ref, event_meta)
    _reject_raw_payload(metadata)
    return build_meeting_timeline_row(
        meeting_id=meeting_id,
        source_ref=f"manifest:{manifest_ref}",
        event_at=event_at,
        captured_at=captured_at,
        ingested_at=ingested_at,
        lineage_refs=_lineage_refs(source_record, meeting_id, manifest_ref),
        privacy=_required(source_record.get("privacy") or raw_ref.get("privacy"), "privacy"),
        data_health=_data_health(source_record, record),
        metadata=metadata,
    )


def _derive_event_at(record: Mapping[str, Any], source_record: Mapping[str, Any], raw_ref: Mapping[str, Any], captured_at: str) -> tuple[str, dict[str, Any]]:
    tz = _tz_from(captured_at)
    metadata = _mapping(source_record.get("metadata"), "source_record.metadata", allow_empty=True)
    candidates = (
        ("meeting_id", record.get("meeting_id")), ("source_display_name", source_record.get("display_name")),
        ("source_metadata_meeting_id", metadata.get("meeting_id")), ("source_raw_storage_ref", source_record.get("raw_storage_ref")),
        ("raw_storage_ref", raw_ref.get("raw_storage_ref")), ("manifest_ref", record.get("manifest_ref")),
    )
    for source, value in candidates:
        parsed = _parse_event_text(_text(value), source, tz)
        if parsed:
            return parsed
    raise SourceRegistryError("event_at not safely derivable from meeting_id or source metadata")


def _parse_event_text(value: str, source: str, tz: timezone) -> tuple[str, dict[str, Any]] | None:
    normalized = value.replace("\u202f", " ").replace("\u00a0", " ").lower()
    date_match = DATE_RE.search(normalized)
    if not date_match:
        return None
    year, month, day = (int(part) for part in date_match.groups())
    time_match = TIME_RE.search(normalized)
    precision = "date"
    clock = time(0, 0, 0)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2))
        second = int(time_match.group(3) or 0)
        meridiem = time_match.group(4)
        if meridiem == "pm" and hour != 12: hour += 12
        if meridiem == "am" and hour == 12: hour = 0
        clock = time(hour, minute, second)
        precision = "second" if time_match.group(3) else "minute"
    event_at = datetime.combine(datetime(year, month, day), clock, tzinfo=tz).isoformat()
    return event_at, {"event_at_source": source, "event_at_precision": precision}


def _row_metadata(record: Mapping[str, Any], source_record: Mapping[str, Any], raw_ref: Mapping[str, Any], event_meta: Mapping[str, Any]) -> dict[str, Any]:
    source_meta = _mapping(source_record.get("metadata"), "source_record.metadata", allow_empty=True)
    artifact_summary = _mapping(record.get("artifact_summary"), "artifact_summary", allow_empty=True)
    artifact_keys = _strings(artifact_summary.get("artifact_keys") or source_meta.get("artifact_keys"))
    media_refs = _strings(artifact_summary.get("media_artifact_refs"))
    transcript_refs = _strings(artifact_summary.get("transcript_artifact_refs"))
    return {
        "manifest_ref": _text(record.get("manifest_ref")),
        "display_name": _text(source_record.get("display_name")),
        "source_record_id": _text(source_record.get("source_record_id")),
        "raw_source_ref_id": _text(raw_ref.get("raw_source_ref_id")),
        "uri": _text(source_record.get("uri")),
        "project_id": _text(source_record.get("project_id") or raw_ref.get("project_id")),
        "source_owner_id": _text(source_record.get("source_owner_id") or raw_ref.get("source_owner_id")),
        "source_type": _text(source_record.get("source_type") or raw_ref.get("source_type")),
        "raw_source_type": _text(raw_ref.get("source_type")),
        "source_status": _text(source_record.get("source_status") or source_meta.get("meeting_status") or record.get("status")),
        "sync_status": _text(source_record.get("sync_status")),
        "exposure": _text(source_record.get("exposure") or raw_ref.get("exposure")),
        "privacy": _text(source_record.get("privacy") or raw_ref.get("privacy")),
        "prompt_use_policy": _text(source_record.get("prompt_use_policy")),
        "raw_prompt_use_policy": _text(raw_ref.get("prompt_use_policy")),
        "summary_ref": _text(source_record.get("summary_ref") or raw_ref.get("summary_ref")),
        "raw_summary_ref": _text(raw_ref.get("summary_ref")),
        "review_status": _text(source_record.get("review_status") or raw_ref.get("summary_review_status")),
        "summary_review_status": _text(raw_ref.get("summary_review_status") or source_record.get("summary_review_status")),
        "manual_review_required": bool(source_record.get("manual_review_required")),
        "raw_manual_review_required": bool(raw_ref.get("manual_review_required")),
        "meeting_status": _text(record.get("status") or source_meta.get("meeting_status")),
        "duration_sec": _number(source_meta.get("duration_sec")),
        "source_size_bytes": _int(source_meta.get("source_size_bytes")),
        "source_preserved": bool(source_meta.get("source_preserved")),
        "content_embedded": bool(source_meta.get("content_embedded")),
        "raw_content_included": bool(artifact_summary.get("raw_content_included")),
        "media_omitted": bool(source_meta.get("media_omitted") or raw_ref.get("media_omitted")),
        "media_omitted_reason": _text(raw_ref.get("media_omitted_reason")),
        "artifact_count": _int(artifact_summary.get("artifact_count")) or len(artifact_keys),
        "artifact_keys": list(artifact_keys),
        "artifact_key_count": len(artifact_keys),
        "media_artifact_refs": list(media_refs),
        "media_artifact_count": len(media_refs),
        "transcript_artifact_refs": list(transcript_refs),
        "transcript_artifact_count": len(transcript_refs),
        **event_meta,
    }


def _lineage_refs(source_record: Mapping[str, Any], meeting_id: str, manifest_ref: str) -> tuple[str, ...]:
    refs = _strings(source_record.get("lineage_refs"))
    fallback = (f"meeting:{meeting_id}", f"manifest:{manifest_ref}")
    return tuple(dict.fromkeys(refs + fallback))


def _data_health(source_record: Mapping[str, Any], record: Mapping[str, Any]) -> str:
    value = _text(source_record.get("data_health") or source_record.get("sync_status"))
    if value:
        return value
    status = _text(record.get("status")).lower()
    if status in {"failed", "blocked"}:
        return "blocked"
    return "partial" if status else "unverified"


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and item not in (None, "", (), [], {}):
                raise SourceRegistryError(f"raw timeline payload field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _mapping(value: Any, name: str, *, allow_empty: bool = False) -> Mapping[str, Any]:
    if value is None and allow_empty: return {}
    if not isinstance(value, Mapping):
        raise SourceRegistryError(f"{name} must be a mapping")
    return value


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, Sequence):
        return ()
    return tuple(_text(item) for item in value if _text(item))


def _tz_from(value: str) -> timezone:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return LOCAL_TZ
    return parsed.tzinfo if isinstance(parsed.tzinfo, timezone) else LOCAL_TZ


def _required(value: Any, name: str) -> str:
    text = _text(value)
    if not text:
        raise SourceRegistryError(f"{name} is required")
    return text


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
