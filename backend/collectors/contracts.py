"""Strict values shared by all PostgreSQL collectors."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Mapping, Protocol, Sequence


CollectorStatus = Literal[
    "unconfigured", "configured", "running", "empty", "success", "failure"
]
PrivacyLevel = Literal["private", "internal", "public_safe"]
_PROVIDER_RE = re.compile(r"^[a-z][a-z0-9_.-]*$")
_CONFIG_RE = re.compile(r"^[a-z0-9][a-z0-9._:-]{1,159}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class CollectorContractError(ValueError):
    """Input or state violates the durable collector contract."""


class ProviderError(RuntimeError):
    """A configured provider failed before returning a valid bounded batch."""


@dataclass(frozen=True)
class CollectorBatch:
    records: tuple[Mapping[str, Any], ...]
    next_cursor: Mapping[str, Any]
    provider_metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.records, tuple):
            raise CollectorContractError("batch records must be a tuple")
        if any(not isinstance(row, Mapping) for row in self.records):
            raise CollectorContractError("every provider record must be an object")
        if not isinstance(self.next_cursor, Mapping):
            raise CollectorContractError("next_cursor must be an object")
        if not isinstance(self.provider_metadata, Mapping):
            raise CollectorContractError("provider_metadata must be an object")


class CollectorProvider(Protocol):
    provider_name: str
    configuration_key: str
    configuration_fingerprint: str
    configured: bool

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch: ...


@dataclass(frozen=True)
class NormalizedRecord:
    source_record_id: str
    requested_version: int | None
    event_at: datetime
    observed_at: datetime
    privacy_level: PrivacyLevel
    title: str
    summary: str
    body_text: str
    original_payload: Mapping[str, Any]
    typed: Mapping[str, Any]
    is_tombstone: bool = False

    def __post_init__(self) -> None:
        if not self.source_record_id.strip():
            raise CollectorContractError("source_record_id is required")
        if self.requested_version is not None and (
            not isinstance(self.requested_version, int)
            or isinstance(self.requested_version, bool)
            or self.requested_version < 1
        ):
            raise CollectorContractError("source_version must be a positive integer")
        for name in ("event_at", "observed_at"):
            value = getattr(self, name)
            if value.tzinfo is None or value.utcoffset() is None:
                raise CollectorContractError(f"{name} must be timezone-aware")
        if self.observed_at < self.event_at:
            raise CollectorContractError("observed_at cannot be earlier than source event_at")
        if self.privacy_level not in {"private", "internal", "public_safe"}:
            raise CollectorContractError("invalid privacy_level")
        if not self.title.strip():
            raise CollectorContractError("title is required")
        if not isinstance(self.original_payload, Mapping) or not self.original_payload:
            raise CollectorContractError("original_payload must be a non-empty object")
        if not isinstance(self.typed, Mapping):
            raise CollectorContractError("typed fields must be an object")


@dataclass(frozen=True)
class CollectorResult:
    status: CollectorStatus
    lane: str
    collector_source_id: str
    collector_run_id: str
    idempotency_key: str
    cursor_before: Mapping[str, Any]
    cursor_after: Mapping[str, Any]
    records_seen: int
    records_inserted: int
    records_unchanged: int
    records_tombstoned: int
    father_ids: tuple[str, ...] = ()
    error_code: str = ""
    error_detail: str = ""
    replayed: bool = False


def validate_provider_identity(provider: CollectorProvider) -> None:
    if not _PROVIDER_RE.fullmatch(provider.provider_name):
        raise CollectorContractError(f"invalid provider_name: {provider.provider_name!r}")
    if not _CONFIG_RE.fullmatch(provider.configuration_key):
        raise CollectorContractError(
            f"invalid configuration_key: {provider.configuration_key!r}"
        )
    if not _SHA_RE.fullmatch(provider.configuration_fingerprint):
        raise CollectorContractError("configuration_fingerprint must be SHA-256")


def bounded_limit(limit: int) -> int:
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
        raise CollectorContractError("limit must be between 1 and 1000")
    return limit


def records_tuple(records: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, Any], ...]:
    return tuple(records)
