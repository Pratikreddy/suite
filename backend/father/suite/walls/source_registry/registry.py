"""Shared source-record contract used by Palimpsest and Switchboard walls."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


class SourceRegistryError(ValueError):
    """Raised when a source-registry row violates the metadata contract."""


RAW_PAYLOAD_KEYS = frozenset(
    {"raw_text", "content", "body", "transcript", "raw_source_text", "messages", "binary_media"}
)
PRIVACY_VALUES = frozenset({"public", "internal", "private", "private_default", "restricted", "blocked"})
PROMPT_POLICIES = frozenset({"default_context", "summary_only", "private_no_prompt", "manual_review", "blocked"})
SYNC_STATUSES = frozenset({"ready", "ready_to_normalize", "manual", "partial", "blocked", "archived"})
EXPOSURES = frozenset({"public_allowed", "internal_only", "private_default", "blocked_public"})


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
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "SourceRecord":
        if not isinstance(value, Mapping):
            raise SourceRegistryError("source record must be a mapping")
        data = dict(value)
        data["lineage_refs"] = _tuple_text(data.get("lineage_refs") or ())
        data["metadata"] = data.get("metadata") or {}
        return cls(**{key: data.get(key) for key in cls.__dataclass_fields__})

    def to_mapping(self) -> dict[str, Any]:
        return {
            **self.__dict__,
            "lineage_refs": list(self.lineage_refs),
            "metadata": dict(self.metadata),
        }


def validate_source_record(record: SourceRecord | Mapping[str, Any]) -> None:
    row = record if isinstance(record, SourceRecord) else SourceRecord.from_mapping(record)
    required = {
        "source_record_id": row.source_record_id,
        "project_id": row.project_id,
        "source_type": row.source_type,
        "display_name": row.display_name,
        "source_owner_id": row.source_owner_id,
        "privacy": row.privacy,
        "prompt_use_policy": row.prompt_use_policy,
        "sync_status": row.sync_status,
        "exposure": row.exposure,
        "created_at": row.created_at,
    }
    missing = sorted(name for name, value in required.items() if not _text(value))
    if missing:
        raise SourceRegistryError(f"source record missing required fields: {', '.join(missing)}")
    if not _text(row.source_record_id).startswith("source_"):
        raise SourceRegistryError(f"invalid source_record_id: {row.source_record_id}")
    if row.privacy not in PRIVACY_VALUES:
        raise SourceRegistryError(f"invalid privacy: {row.privacy}")
    if row.prompt_use_policy not in PROMPT_POLICIES:
        raise SourceRegistryError(f"invalid prompt_use_policy: {row.prompt_use_policy}")
    if row.sync_status not in SYNC_STATUSES:
        raise SourceRegistryError(f"invalid sync_status: {row.sync_status}")
    if row.exposure not in EXPOSURES:
        raise SourceRegistryError(f"invalid exposure: {row.exposure}")
    if not isinstance(row.manual_review_required, bool):
        raise SourceRegistryError("manual_review_required must be boolean")
    if not isinstance(row.lineage_refs, tuple):
        raise SourceRegistryError("lineage_refs must be a tuple")
    _reject_raw_payload(row.metadata)


def default_context_sources(records: list[SourceRecord] | tuple[SourceRecord, ...]) -> list[SourceRecord]:
    return [record for record in records if _is_default_context_source(record)]


def excluded_default_context_sources(records: list[SourceRecord] | tuple[SourceRecord, ...]) -> list[SourceRecord]:
    return [record for record in records if not _is_default_context_source(record)]


def _is_default_context_source(record: SourceRecord) -> bool:
    validate_source_record(record)
    return (
        record.privacy in {"public", "internal"}
        and record.prompt_use_policy in {"default_context", "summary_only"}
        and record.sync_status == "ready"
        and record.exposure in {"public_allowed", "internal_only"}
        and not record.manual_review_required
    )


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and _has_payload(item):
                raise SourceRegistryError(f"raw content field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _has_payload(value: Any) -> bool:
    return value not in (None, "", (), [], {})


def _tuple_text(values: Any) -> tuple[str, ...]:
    if isinstance(values, str):
        values = (values,)
    return tuple(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()
