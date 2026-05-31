"""Bridge supplied Palimpsest source refs into Suite source records."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError, validate_source_record


RAW_TEXT_KEYS = frozenset({"raw_text", "content", "body", "transcript", "raw_source_text"})
CREATED_DEFAULT = "2026-05-31T00:00:00+05:30"


def build_palimpsest_source_map(
    sources: Sequence[Mapping[str, Any]],
    *,
    project_id: str = "palimpsest",
    source_owner_id: str = "palimpsest",
    created_at: str = CREATED_DEFAULT,
) -> list[dict[str, Any]]:
    """Return git-safe source-map rows for already-supplied Palimpsest records."""
    rows = [
        _map_one(source, project_id=project_id, source_owner_id=source_owner_id, created_at=created_at)
        for source in sources
    ]
    seen: set[str] = set()
    for row in rows:
        record_id = row["source_record"]["source_record_id"]
        if record_id in seen:
            raise SourceRegistryError(f"duplicate source_record_id: {record_id}")
        seen.add(record_id)
    return sorted(rows, key=lambda row: row["source_record"]["source_record_id"])


def source_records_from_palimpsest_map(rows: Sequence[Mapping[str, Any]]) -> list[SourceRecord]:
    records = [SourceRecord.from_mapping(row["source_record"]) for row in rows]
    for record in records:
        validate_source_record(record)
    return sorted(records, key=lambda record: record.source_record_id)


def _map_one(source: Mapping[str, Any], *, project_id: str, source_owner_id: str, created_at: str) -> dict[str, Any]:
    _reject_raw_text(source)
    palimpsest_source_id = _first_text(source, "palimpsest_source_id", "source_id", "id")
    path_ref = _first_text(source, "path_ref", "path", "source_path", "manifest_ref")
    if not palimpsest_source_id and not path_ref:
        raise SourceRegistryError("palimpsest source missing id or path ref")

    privacy = _normalize_privacy(_first_text(source, "privacy", "privacy_class", "classification"))
    sync_status = _normalize_sync_status(_first_text(source, "sync_status", "status", "lane"))
    exposure = _normalize_exposure(_first_text(source, "exposure", "exposure_policy"), privacy, sync_status)
    manual_review = _manual_review_required(source, privacy, sync_status, exposure)
    prompt_use_policy = _prompt_use_policy(source, privacy, sync_status, exposure, manual_review)

    record = SourceRecord(
        source_record_id=_source_record_id(palimpsest_source_id or path_ref, path_ref),
        project_id=str(source.get("project_id") or project_id),
        source_type="palimpsest_source",
        display_name=_first_text(source, "display_name", "name", "title") or palimpsest_source_id or path_ref,
        source_owner_id=str(source.get("source_owner_id") or source_owner_id),
        privacy=privacy,
        prompt_use_policy=prompt_use_policy,
        sync_status=sync_status,
        exposure=exposure,
        manual_review_required=manual_review,
        created_at=str(source.get("created_at") or created_at),
        uri=f"palimpsest://source/{palimpsest_source_id}" if palimpsest_source_id else None,
        raw_storage_ref=f"palimpsest-ref:{path_ref}" if path_ref else None,
        summary_ref=_optional_text(source.get("summary_ref")),
        lineage_refs=_lineage_refs(source, palimpsest_source_id, path_ref),
        metadata={
            "palimpsest_source_id": palimpsest_source_id,
            "palimpsest_path_ref": path_ref,
            "bridge": "p3-b01",
        },
    )
    validate_source_record(record)
    return {
        "source_record_id": record.source_record_id,
        "palimpsest_source_id": palimpsest_source_id,
        "palimpsest_path_ref": path_ref,
        "source_record": record.__dict__ | {"lineage_refs": list(record.lineage_refs), "metadata": dict(record.metadata)},
    }


def _reject_raw_text(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_TEXT_KEYS and _optional_text(item):
                raise SourceRegistryError(f"raw text field is not allowed in source map: {key}")
            _reject_raw_text(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_text(item)


def _first_text(source: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        text = _optional_text(source.get(key))
        if text:
            return text
    return ""


def _optional_text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _normalize_privacy(value: str) -> str:
    key = value.strip().lower().replace("-", "_")
    aliases = {"personal": "private_default", "private": "private", "internal": "internal", "public": "public"}
    return aliases.get(key, key if key in {"private_default", "restricted", "blocked"} else "private_default")


def _normalize_sync_status(value: str) -> str:
    key = value.strip().lower().replace("-", "_")
    aliases = {"ready_to_normalise": "ready_to_normalize", "normalized": "ready", "review": "manual"}
    key = aliases.get(key, key)
    return key if key in {"ready", "ready_to_normalize", "manual", "partial", "blocked", "archived"} else "manual"


def _normalize_exposure(value: str, privacy: str, sync_status: str) -> str:
    key = value.strip().lower().replace("-", "_")
    if key in {"public_allowed", "internal_only", "private_default", "blocked_public"}:
        return key
    if sync_status == "blocked" or privacy == "blocked":
        return "blocked_public"
    if privacy == "public":
        return "public_allowed"
    if privacy == "internal":
        return "internal_only"
    return "private_default"


def _manual_review_required(source: Mapping[str, Any], privacy: str, sync_status: str, exposure: str) -> bool:
    if isinstance(source.get("manual_review_required"), bool):
        return bool(source["manual_review_required"])
    return privacy not in {"public", "internal"} or sync_status != "ready" or exposure in {"private_default", "blocked_public"}


def _prompt_use_policy(
    source: Mapping[str, Any], privacy: str, sync_status: str, exposure: str, manual_review: bool
) -> str:
    supplied = _first_text(source, "prompt_use_policy", "prompt_policy").lower()
    if sync_status == "blocked" or privacy == "blocked" or exposure == "blocked_public":
        return "blocked"
    if privacy in {"private", "private_default", "restricted"}:
        return "private_no_prompt"
    if manual_review or sync_status in {"manual", "partial", "ready_to_normalize"}:
        return "manual_review"
    return supplied if supplied in {"default_context", "summary_only"} else "summary_only"


def _lineage_refs(source: Mapping[str, Any], palimpsest_source_id: str, path_ref: str) -> tuple[str, ...]:
    refs = [f"palimpsest-source:{palimpsest_source_id}" if palimpsest_source_id else ""]
    refs.append(f"palimpsest-path:{path_ref}" if path_ref else "")
    supplied = source.get("lineage_refs") or source.get("lineage") or ()
    refs.extend(str(item).strip() for item in supplied if str(item).strip())
    return tuple(dict.fromkeys(ref for ref in refs if ref))


def _source_record_id(source_key: str, path_ref: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", source_key.strip()).strip("-._").lower()[:40] or "ref"
    digest = hashlib.sha256(f"{source_key}|{path_ref}".encode()).hexdigest()[:8]
    return f"source_palimpsest_{slug}_{digest}"
