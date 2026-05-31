"""Build git-safe refs for private raw source words."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError


RAW_PAYLOAD_KEYS = frozenset({"raw_text", "content", "body", "transcript", "raw_source_text", "binary_media"})
PRIVATE_PRIVACY = frozenset({"private", "private_default", "restricted", "blocked"})
PROMPT_POLICIES = frozenset({"manual_review", "private_no_prompt", "blocked"})
SOURCE_TYPES = frozenset({"notes", "manual_export", "other"})


def build_raw_source_ref(
    *,
    project_id: str,
    source_owner_id: str,
    source_type: str = "notes",
    privacy: str = "private_default",
    raw_storage_ref: str | None = None,
    supplied_text: str | None = None,
    external_ref: str | None = None,
    prompt_use_policy: str | None = None,
    summary_ref: str = "summary:pending-review",
    summary_review_status: str = "pending",
    lineage_refs: Sequence[str] = (),
    media_omitted: bool = True,
    media_omitted_reason: str = "inline image and binary media import is out of scope",
    created_at: str | None = None,
) -> dict[str, Any]:
    """Return metadata for supplied raw words or an already-approved external ref."""
    if not project_id.strip() or not source_owner_id.strip():
        raise SourceRegistryError("project_id and source_owner_id are required")
    source_type = _normalize_source_type(source_type)
    privacy = _normalize_privacy(privacy)
    policy = _normalize_prompt_policy(prompt_use_policy, privacy)
    storage_ref = _storage_ref(raw_storage_ref, external_ref, supplied_text)

    row: dict[str, Any] = {
        "raw_source_ref_id": _raw_source_ref_id(project_id, source_owner_id, source_type, storage_ref, supplied_text),
        "project_id": project_id.strip(),
        "source_owner_id": source_owner_id.strip(),
        "source_type": source_type,
        "privacy": privacy,
        "prompt_use_policy": policy,
        "manual_review_required": True,
        "raw_storage_ref": storage_ref,
        "summary_ref": summary_ref,
        "summary_review_status": _summary_review_status(summary_review_status),
        "lineage_refs": _lineage_refs(lineage_refs, storage_ref, supplied_text),
        "media_omitted": bool(media_omitted),
        "media_omitted_reason": media_omitted_reason.strip() if media_omitted else "",
        "created_at": created_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    if supplied_text is not None:
        row |= _text_fingerprint(supplied_text)
    validate_raw_source_ref(row)
    return row


def validate_raw_source_ref(row: Mapping[str, Any], *, for_builder_context: bool = False) -> None:
    """Validate a raw ref and deny direct builder-context use unless reviewed."""
    _reject_embedded_raw_payload(row)
    required = {
        "raw_source_ref_id": row.get("raw_source_ref_id"),
        "project_id": row.get("project_id"),
        "source_owner_id": row.get("source_owner_id"),
        "source_type": row.get("source_type"),
        "privacy": row.get("privacy"),
        "prompt_use_policy": row.get("prompt_use_policy"),
        "raw_storage_ref": row.get("raw_storage_ref"),
        "summary_ref": row.get("summary_ref"),
        "summary_review_status": row.get("summary_review_status"),
        "media_omitted": row.get("media_omitted"),
        "media_omitted_reason": row.get("media_omitted_reason"),
        "created_at": row.get("created_at"),
    }
    missing = sorted(name for name, value in required.items() if not str(value or "").strip())
    if missing:
        raise SourceRegistryError(f"raw source ref missing required fields: {', '.join(missing)}")
    if row["source_type"] not in SOURCE_TYPES:
        raise SourceRegistryError(f"invalid source_type: {row['source_type']}")
    if row["privacy"] not in PRIVATE_PRIVACY:
        raise SourceRegistryError(f"invalid raw source privacy: {row['privacy']}")
    if row["prompt_use_policy"] not in PROMPT_POLICIES:
        raise SourceRegistryError(f"invalid prompt_use_policy: {row['prompt_use_policy']}")
    if row.get("manual_review_required") is not True:
        raise SourceRegistryError("raw source refs require manual review")
    if not isinstance(row.get("lineage_refs"), list):
        raise SourceRegistryError("lineage_refs must be a list")
    if for_builder_context:
        if row.get("summary_review_status") != "approved":
            raise SourceRegistryError("manual review approval is required before builder context")
        if str(row.get("summary_ref")) == "summary:pending-review":
            raise SourceRegistryError("approved builder context requires a reviewed summary_ref")


def _reject_embedded_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and str(item or "").strip():
                raise SourceRegistryError(f"raw payload field is not allowed in emitted mapping: {key}")
            _reject_embedded_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_embedded_raw_payload(item)


def _normalize_source_type(value: str) -> str:
    source_type = value.strip().lower().replace("-", "_") or "notes"
    if source_type not in SOURCE_TYPES:
        raise SourceRegistryError(f"invalid source_type: {value}")
    return source_type


def _normalize_privacy(value: str) -> str:
    privacy = value.strip().lower().replace("-", "_") or "private_default"
    if privacy not in PRIVATE_PRIVACY:
        raise SourceRegistryError(f"raw sources must use private privacy: {value}")
    return privacy


def _normalize_prompt_policy(value: str | None, privacy: str) -> str:
    if privacy == "blocked":
        return "blocked"
    policy = (value or "private_no_prompt").strip().lower().replace("-", "_")
    if policy not in PROMPT_POLICIES:
        raise SourceRegistryError(f"invalid prompt_use_policy: {value}")
    return policy


def _storage_ref(raw_storage_ref: str | None, external_ref: str | None, supplied_text: str | None) -> str:
    refs = [ref.strip() for ref in (raw_storage_ref, external_ref) if ref and ref.strip()]
    if refs:
        return refs[0]
    if supplied_text is not None:
        return f"supplied-text:{_text_fingerprint(supplied_text)['content_hash']}"
    raise SourceRegistryError("raw_storage_ref, external_ref, or supplied_text is required")


def _text_fingerprint(text: str) -> dict[str, Any]:
    return {
        "content_hash": f"sha256:{hashlib.sha256(text.encode()).hexdigest()}",
        "line_count": 0 if text == "" else text.count("\n") + 1,
        "char_count": len(text),
    }


def _lineage_refs(refs: Sequence[str], storage_ref: str, supplied_text: str | None) -> list[str]:
    lineage = [f"raw-storage:{storage_ref}"]
    if supplied_text is not None:
        lineage.append(_text_fingerprint(supplied_text)["content_hash"])
    lineage.extend(str(ref).strip() for ref in refs if str(ref).strip())
    return list(dict.fromkeys(lineage))


def _summary_review_status(value: str) -> str:
    status = value.strip().lower().replace("-", "_")
    if status not in {"pending", "approved", "rejected"}:
        raise SourceRegistryError(f"invalid summary_review_status: {value}")
    return status


def _raw_source_ref_id(project_id: str, owner_id: str, source_type: str, storage_ref: str, text: str | None) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{project_id}-{source_type}".strip()).strip("-._").lower()[:36] or "ref"
    digest_input = "|".join([project_id, owner_id, source_type, storage_ref, _text_fingerprint(text)["content_hash"] if text is not None else ""])
    return f"raw_{slug}_{hashlib.sha256(digest_input.encode()).hexdigest()[:10]}"
