"""Git-safe meeting metadata backfill for Palimpsest."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.raw_preservation import build_raw_source_ref, validate_raw_source_ref
from suite.walls.source_registry.reconcile import build_source_reconciliation_report
from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError, validate_source_record

RAW_PAYLOAD_KEYS = frozenset({"raw_text", "content", "body", "transcript", "messages", "segments", "text", "raw_source_text", "binary_media"})
READY_STATUSES = frozenset({"done", "transcript_complete_whisper_fallback", "legacy_import_complete", "legacy_import_complete_raw_deleted"})
BLOCKED_STATUSES = frozenset({"failed", "blocked", "blocked_source_not_stable", "failed_before_run"})


def build_meeting_metadata_record(
    manifest: Mapping[str, Any],
    *,
    manifest_ref: str,
    source_owner_id: str = "palimpsest",
    created_at: str | None = None,
) -> dict[str, Any]:
    """Return source/raw refs for a meeting manifest without embedding artifacts."""
    _reject_raw_payload(manifest)
    meeting_id = _text(manifest.get("meeting_id"))
    if not meeting_id:
        raise SourceRegistryError("meeting manifest requires meeting_id")
    status = _text(manifest.get("status")) or "partial"
    source = _mapping(manifest.get("source"))
    metadata = _mapping(source.get("metadata"))
    artifact_summary = _artifact_summary(_mapping(manifest.get("artifacts")))
    raw_ref = build_raw_source_ref(
        project_id="palimpsest",
        source_owner_id=source_owner_id,
        source_type="other",
        privacy="private_default",
        external_ref=f"palimpsest-meeting-source:{_text(source.get('path')) or manifest_ref}",
        prompt_use_policy="private_no_prompt",
        summary_ref=f"meeting-summary:pending-review:{meeting_id}",
        lineage_refs=(f"meeting:{meeting_id}", f"manifest:{manifest_ref}"),
        media_omitted=True,
        media_omitted_reason="raw video, audio, frames, screenshots, and transcript artifacts stay local",
        created_at=created_at or _text(manifest.get("updated_at_local")) or _text(manifest.get("updated_at_utc")) or _text(manifest.get("created_at_utc")),
    )
    validate_raw_source_ref(raw_ref)
    record = SourceRecord(
        source_record_id=_record_id(meeting_id, manifest_ref),
        project_id="palimpsest",
        source_type="meeting",
        display_name=meeting_id,
        source_owner_id=source_owner_id,
        privacy="private_default",
        prompt_use_policy="private_no_prompt",
        sync_status=_sync_status(status),
        exposure="private_default",
        manual_review_required=True,
        created_at=raw_ref["created_at"],
        uri=f"palimpsest://meeting/{meeting_id}",
        raw_storage_ref=f"palimpsest-meeting-manifest:{manifest_ref}",
        summary_ref=raw_ref["summary_ref"],
        lineage_refs=(f"meeting:{meeting_id}", f"manifest:{manifest_ref}", raw_ref["raw_source_ref_id"]),
        metadata={
            "meeting_id": meeting_id,
            "meeting_status": status,
            "duration_sec": _number(metadata.get("duration_sec")),
            "source_size_bytes": _int(metadata.get("size_bytes")),
            "source_preserved": bool(source.get("preserved_original")),
            "artifact_keys": artifact_summary["artifact_keys"],
            "media_omitted": True,
            "content_embedded": False,
        },
    )
    validate_source_record(record)
    return {
        "meeting_id": meeting_id,
        "manifest_ref": manifest_ref,
        "status": status,
        "source_record": record.__dict__ | {"lineage_refs": list(record.lineage_refs), "metadata": dict(record.metadata)},
        "raw_source_ref": raw_ref,
        "artifact_summary": artifact_summary,
    }


def build_meeting_backfill_report(records: Sequence[Mapping[str, Any]], *, input_refs: Sequence[str] = ()) -> dict[str, Any]:
    """Return reconciliation plus meeting-specific counts for emitted records."""
    source_records = [row["source_record"] for row in records]
    reconciliation = build_source_reconciliation_report(source_records=source_records, input_refs=input_refs)
    statuses: dict[str, int] = {}
    for row in records:
        status = _text(row.get("status")) or "unknown"
        statuses[status] = statuses.get(status, 0) + 1
    report = {
        "schema_version": "meeting-metadata-backfill-v0",
        "reconciliation": reconciliation,
        "meeting_backfill": {
            "meeting_count": len(records),
            "status_counts": dict(sorted(statuses.items())),
            "media_omitted_count": sum(1 for row in records if row.get("raw_source_ref", {}).get("media_omitted") is True),
        },
    }
    report["input_hash"] = _hash(report)
    return report


def _artifact_summary(artifacts: Mapping[str, Any]) -> dict[str, Any]:
    keys = sorted(str(key) for key in artifacts)
    return {
        "artifact_keys": keys,
        "artifact_count": len(keys),
        "transcript_artifact_refs": sorted(key for key in keys if key.startswith("transcript")),
        "media_artifact_refs": sorted(key for key in keys if key in {"audio_wav", "compressed_proxy", "frames_10s", "screenshots_mlx", "smoke_proxy"}),
        "raw_content_included": False,
    }


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and _text(item):
                raise SourceRegistryError(f"raw meeting payload field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _record_id(meeting_id: str, manifest_ref: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", meeting_id).strip("-._").lower()[:44] or "meeting"
    digest = hashlib.sha256(f"{meeting_id}|{manifest_ref}".encode()).hexdigest()[:8]
    return f"source_meeting_{slug}_{digest}"


def _sync_status(status: str) -> str:
    key = status.strip().lower()
    if key in READY_STATUSES:
        return "ready"
    if key in BLOCKED_STATUSES:
        return "blocked"
    return "partial"


def _mapping(value: Any) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise SourceRegistryError("meeting manifest field must be a mapping")
    return value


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


def _hash(report: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in report.items() if key != "input_hash"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"
