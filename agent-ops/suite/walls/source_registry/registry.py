"""Source Registry stub for Suite Phase 1."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


SOURCE_TYPES = frozenset(
    {
        "ai_conversation",
        "chatgpt_export",
        "claude_export",
        "codex_session",
        "notes",
        "meeting",
        "code_repo",
        "manual_export",
        "switchboard_projection",
        "palimpsest_source",
        "other",
    }
)
AI_SOURCE_TYPES = frozenset({"ai_conversation", "chatgpt_export", "claude_export", "codex_session"})
PRIVACY_VALUES = frozenset({"public", "internal", "private", "private_default", "restricted", "blocked"})
PROMPT_USE_POLICIES = frozenset({"default_context", "summary_only", "manual_review", "private_no_prompt", "blocked"})
SYNC_STATUSES = frozenset({"ready", "ready_to_normalize", "manual", "partial", "blocked", "archived"})
EXPOSURE_VALUES = frozenset({"public_allowed", "internal_only", "private_default", "blocked_public"})
DEFAULT_CONTEXT_PRIVACY = frozenset({"public", "internal"})
DEFAULT_CONTEXT_PROMPT_USE = frozenset({"default_context", "summary_only"})


class SourceRegistryError(ValueError):
    """Raised when source records violate the Phase 1 source contract."""


@dataclass(frozen=True)
class SourceRecord:
    source_record_id: str
    project_id: str
    source_type: str
    display_name: str
    source_owner_id: str
    privacy: str
    prompt_use_policy: str
    sync_status: str
    exposure: str
    manual_review_required: bool
    created_at: str
    uri: str | None = None
    raw_storage_ref: str | None = None
    summary_ref: str | None = None
    lineage_refs: tuple[str, ...] = field(default_factory=tuple)
    ai_provider: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "SourceRecord":
        metadata = data.get("metadata", {})
        return cls(
            source_record_id=str(data.get("source_record_id", "")),
            project_id=str(data.get("project_id", "")),
            source_type=str(data.get("source_type", "")),
            display_name=str(data.get("display_name", "")),
            source_owner_id=str(data.get("source_owner_id", "")),
            privacy=str(data.get("privacy", "")),
            prompt_use_policy=str(data.get("prompt_use_policy", "")),
            sync_status=str(data.get("sync_status", "")),
            exposure=str(data.get("exposure", "")),
            manual_review_required=bool(data.get("manual_review_required", False)),
            created_at=str(data.get("created_at", "")),
            uri=_optional_str(data.get("uri")),
            raw_storage_ref=_optional_str(data.get("raw_storage_ref")),
            summary_ref=_optional_str(data.get("summary_ref")),
            lineage_refs=tuple(str(item) for item in data.get("lineage_refs", ()) or ()),
            ai_provider=_optional_str(data.get("ai_provider")),
            metadata=metadata if isinstance(metadata, Mapping) else {},
        )


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def validate_source_record(record: SourceRecord) -> None:
    required = {
        "source_record_id": record.source_record_id,
        "project_id": record.project_id,
        "source_type": record.source_type,
        "display_name": record.display_name,
        "source_owner_id": record.source_owner_id,
        "privacy": record.privacy,
        "prompt_use_policy": record.prompt_use_policy,
        "sync_status": record.sync_status,
        "exposure": record.exposure,
        "created_at": record.created_at,
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        raise SourceRegistryError(f"source record missing required fields: {', '.join(missing)}")
    if record.source_type not in SOURCE_TYPES:
        raise SourceRegistryError(f"invalid source_type: {record.source_type}")
    if record.privacy not in PRIVACY_VALUES:
        raise SourceRegistryError(f"invalid privacy policy: {record.privacy}")
    if record.prompt_use_policy not in PROMPT_USE_POLICIES:
        raise SourceRegistryError(f"invalid prompt_use_policy: {record.prompt_use_policy}")
    if record.sync_status not in SYNC_STATUSES:
        raise SourceRegistryError(f"invalid sync_status: {record.sync_status}")
    if record.exposure not in EXPOSURE_VALUES:
        raise SourceRegistryError(f"invalid exposure: {record.exposure}")


def is_ai_source(record: SourceRecord) -> bool:
    return record.source_type in AI_SOURCE_TYPES


def allowed_in_default_context(record: SourceRecord) -> bool:
    validate_source_record(record)
    if record.manual_review_required:
        return False
    if record.sync_status == "blocked":
        return False
    if record.exposure == "blocked_public":
        return False
    if record.privacy not in DEFAULT_CONTEXT_PRIVACY:
        return False
    if record.prompt_use_policy not in DEFAULT_CONTEXT_PROMPT_USE:
        return False
    return True


def default_context_sources(records: list[SourceRecord]) -> list[SourceRecord]:
    return sorted(
        (record for record in records if allowed_in_default_context(record)),
        key=lambda record: (record.project_id, record.source_record_id),
    )


def excluded_default_context_sources(records: list[SourceRecord]) -> list[SourceRecord]:
    return sorted(
        (record for record in records if not allowed_in_default_context(record)),
        key=lambda record: (record.project_id, record.source_record_id),
    )


def index_source_records(records: list[SourceRecord]) -> dict[str, SourceRecord]:
    indexed: dict[str, SourceRecord] = {}
    for record in records:
        validate_source_record(record)
        if record.source_record_id in indexed:
            raise SourceRegistryError(f"duplicate source_record_id: {record.source_record_id}")
        indexed[record.source_record_id] = record
    return indexed
