"""Typed contracts for deterministic Suite projection.

These values deliberately contain only durable identity, privacy, time, and
lineage fields.  A caller cannot project an unregistered blob into Father or
create an evidence-free relationship.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal, Mapping, Sequence


PrivacyLevel = Literal["private", "internal", "public_safe"]
RecordState = Literal["active", "superseded", "deleted"]
RelationshipDirection = Literal["directed", "undirected"]
RelationshipTrust = Literal["asserted", "verified", "disputed", "rejected"]

PRIVACY_RANK: dict[str, int] = {
    "private": 0,
    "internal": 1,
    "public_safe": 2,
}
_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]*$")
_TABLE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ProjectionContractError(RuntimeError):
    """A row does not satisfy the Mother/Child/Father contract."""


class DeterminismError(ProjectionContractError):
    """The same source version produced different durable output."""


class StaleVersionError(ProjectionContractError):
    """A caller tried to replace a newer projection with older source truth."""


class PrivacyBoundaryError(ProjectionContractError):
    """A projection or relationship would expose data too broadly."""


def _require_text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip()


def _require_name(value: str, name: str) -> str:
    value = _require_text(value, name)
    if not _NAME_RE.fullmatch(value):
        raise ValueError(f"invalid {name}: {value!r}")
    return value


def _require_table(value: str) -> str:
    value = _require_text(value, "child_table")
    if not _TABLE_RE.fullmatch(value):
        raise ValueError(f"invalid child_table: {value!r}")
    return value


def _require_aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def _require_mapping(value: Mapping[str, Any], name: str, *, nonempty: bool = False) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    if nonempty and not value:
        raise ValueError(f"{name} must not be empty")
    return value


def _canonical(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        _require_aware(value, "datetime")
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return _canonical(value.value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _canonical(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_canonical(item) for item in value]
    raise TypeError(f"unsupported canonical value: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        _canonical(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def ensure_not_broader(requested: str, ceiling: str, context: str) -> None:
    try:
        too_broad = PRIVACY_RANK[requested] > PRIVACY_RANK[ceiling]
    except KeyError as exc:
        raise ValueError(f"invalid privacy level: {exc.args[0]!r}") from exc
    if too_broad:
        raise PrivacyBoundaryError(
            f"{context} privacy {requested!r} is broader than {ceiling!r}"
        )


@dataclass(frozen=True)
class ChildIdentity:
    """Identity shared by every typed, versioned source/detail Child row."""

    child_table: str
    child_id: uuid.UUID
    row_type_registry_id: uuid.UUID
    source_lane_registry_id: uuid.UUID
    palimpsest_id: uuid.UUID
    row_type: str
    source_lane_id: str
    type_stable_id: str
    source_system: str
    source_record_id: str
    source_version: int
    privacy_level: PrivacyLevel
    event_at: datetime
    captured_at: datetime
    content_hash: str
    lineage: Mapping[str, Any]

    def __post_init__(self) -> None:
        _require_table(self.child_table)
        for name in (
            "child_id",
            "row_type_registry_id",
            "source_lane_registry_id",
            "palimpsest_id",
        ):
            value = getattr(self, name)
            if not isinstance(value, uuid.UUID) or value.int == 0:
                raise ValueError(f"{name} must be a non-zero UUID")
        _require_name(self.row_type, "row_type")
        _require_name(self.source_lane_id, "source_lane_id")
        _require_text(self.type_stable_id, "type_stable_id")
        _require_name(self.source_system, "source_system")
        _require_text(self.source_record_id, "source_record_id")
        if not isinstance(self.source_version, int) or isinstance(self.source_version, bool) or self.source_version < 1:
            raise ValueError("source_version must be a positive integer")
        if self.privacy_level not in PRIVACY_RANK:
            raise ValueError(f"invalid privacy_level: {self.privacy_level!r}")
        _require_aware(self.event_at, "event_at")
        _require_aware(self.captured_at, "captured_at")
        if self.captured_at < self.event_at:
            raise ValueError("captured_at must not be earlier than event_at")
        if not _SHA256_RE.fullmatch(self.content_hash):
            raise ValueError("content_hash must be lowercase SHA-256")
        _require_mapping(self.lineage, "lineage", nonempty=True)


@dataclass(frozen=True)
class FatherProjection:
    """Product-facing representation derived from one exact Child version."""

    kind: str
    title: str
    privacy_level: PrivacyLevel
    summary: str = ""
    body_text: str = ""
    state: RecordState = "active"
    source_uri: str | None = None
    tags: tuple[str, ...] = ()
    links: tuple[Mapping[str, Any], ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)
    annotation: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_name(self.kind, "kind")
        _require_text(self.title, "title")
        if self.privacy_level not in PRIVACY_RANK:
            raise ValueError(f"invalid privacy_level: {self.privacy_level!r}")
        if self.state not in {"active", "superseded", "deleted"}:
            raise ValueError(f"invalid state: {self.state!r}")
        if self.source_uri is not None:
            _require_text(self.source_uri, "source_uri")
        if any(not isinstance(tag, str) or not tag.strip() for tag in self.tags):
            raise ValueError("tags must contain non-empty strings")
        if any(not isinstance(link, Mapping) for link in self.links):
            raise ValueError("links must contain objects")
        _require_mapping(self.metadata, "metadata")
        _require_mapping(self.annotation, "annotation")
        if "_suite_projection" in self.metadata:
            raise ValueError("metadata key '_suite_projection' is reserved")

    def durable_payload(self, child: ChildIdentity) -> dict[str, Any]:
        """Return exactly the business fields hashed for deterministic retries."""

        return {
            "contract_version": 1,
            "row_type_registry_id": child.row_type_registry_id,
            "source_lane_registry_id": child.source_lane_registry_id,
            "row_type": child.row_type,
            "source_lane_id": child.source_lane_id,
            "type_stable_id": child.type_stable_id,
            "source_system": child.source_system,
            "source_record_id": child.source_record_id,
            "kind": self.kind,
            "title": self.title,
            "summary": self.summary,
            "body_text": self.body_text,
            "state": self.state,
            "source_uri": self.source_uri,
            "event_at": child.event_at,
            "captured_at": child.captured_at,
            "privacy_level": self.privacy_level,
            "tags": self.tags,
            "links": self.links,
            "metadata": self.metadata,
            "annotation": self.annotation,
        }


@dataclass(frozen=True)
class ProjectResult:
    palimpsest_id: uuid.UUID
    status: Literal["inserted", "updated", "unchanged"]
    source_version: int
    projection_hash: str


@dataclass(frozen=True)
class AdminReadContext:
    actor: str
    reason: str
    purpose: Literal["source_detail", "debug", "repair"] = "source_detail"

    def __post_init__(self) -> None:
        _require_text(self.actor, "actor")
        _require_text(self.reason, "reason")
        if self.purpose not in {"source_detail", "debug", "repair"}:
            raise ValueError(f"invalid admin purpose: {self.purpose!r}")


@dataclass(frozen=True)
class AdminChildRead:
    source_label: Literal["source: child table/internal"]
    child_table: str
    context: AdminReadContext
    rows: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class RelationshipCandidate:
    """One immutable version of a cross-entity Father relationship."""

    relationship_lane_registry_id: uuid.UUID
    relationship_type: str
    direction: RelationshipDirection
    from_palimpsest_id: uuid.UUID
    to_palimpsest_id: uuid.UUID
    version: int
    evidence_palimpsest_id: uuid.UUID
    evidence_row_type_registry_id: uuid.UUID
    evidence_source_lane_registry_id: uuid.UUID
    evidence_child_id: uuid.UUID
    evidence_child_table: str
    evidence_type_stable_id: str
    evidence_source_system: str
    evidence_source_record_id: str
    evidence_source_version: int
    evidence_privacy_level: PrivacyLevel
    evidence_event_at: datetime
    evidence_captured_at: datetime
    evidence_content_hash: str
    evidence_lineage: Mapping[str, Any]
    evidence: Mapping[str, Any]
    trust_state: RelationshipTrust
    privacy_level: PrivacyLevel
    valid_from: datetime
    asserted_at: datetime
    captured_at: datetime
    state: RecordState = "active"
    valid_to: datetime | None = None
    lineage: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "relationship_lane_registry_id",
            "from_palimpsest_id",
            "to_palimpsest_id",
            "evidence_palimpsest_id",
            "evidence_row_type_registry_id",
            "evidence_source_lane_registry_id",
            "evidence_child_id",
        ):
            value = getattr(self, name)
            if not isinstance(value, uuid.UUID) or value.int == 0:
                raise ValueError(f"{name} must be a non-zero UUID")
        _require_name(self.relationship_type, "relationship_type")
        if self.direction not in {"directed", "undirected"}:
            raise ValueError(f"invalid direction: {self.direction!r}")
        if self.from_palimpsest_id == self.to_palimpsest_id:
            raise ValueError("relationship endpoints must be different")
        if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
            raise ValueError("version must be a positive integer")
        _require_table(self.evidence_child_table)
        _require_text(self.evidence_type_stable_id, "evidence_type_stable_id")
        _require_name(self.evidence_source_system, "evidence_source_system")
        _require_text(self.evidence_source_record_id, "evidence_source_record_id")
        if (
            not isinstance(self.evidence_source_version, int)
            or isinstance(self.evidence_source_version, bool)
            or self.evidence_source_version < 1
        ):
            raise ValueError("evidence_source_version must be a positive integer")
        if not _SHA256_RE.fullmatch(self.evidence_content_hash):
            raise ValueError("evidence_content_hash must be lowercase SHA-256")
        if self.evidence_privacy_level not in PRIVACY_RANK:
            raise ValueError(
                f"invalid evidence_privacy_level: {self.evidence_privacy_level!r}"
            )
        _require_aware(self.evidence_event_at, "evidence_event_at")
        _require_aware(self.evidence_captured_at, "evidence_captured_at")
        if self.evidence_captured_at < self.evidence_event_at:
            raise ValueError("evidence_captured_at must not be earlier than evidence_event_at")
        _require_mapping(self.evidence_lineage, "evidence_lineage", nonempty=True)
        _require_mapping(self.evidence, "evidence", nonempty=True)
        if self.trust_state not in {"asserted", "verified", "disputed", "rejected"}:
            raise ValueError(f"invalid trust_state: {self.trust_state!r}")
        if self.privacy_level not in PRIVACY_RANK:
            raise ValueError(f"invalid privacy_level: {self.privacy_level!r}")
        if self.state not in {"active", "superseded", "deleted"}:
            raise ValueError(f"invalid state: {self.state!r}")
        _require_aware(self.valid_from, "valid_from")
        _require_aware(self.asserted_at, "asserted_at")
        _require_aware(self.captured_at, "captured_at")
        if self.valid_to is not None:
            _require_aware(self.valid_to, "valid_to")
            if self.valid_to <= self.valid_from:
                raise ValueError("valid_to must be later than valid_from")
        _require_mapping(self.lineage, "lineage", nonempty=True)
        _require_mapping(self.metadata, "metadata")


@dataclass(frozen=True)
class RelationshipResult:
    relationship_edge_id: uuid.UUID
    relationship_stable_id: uuid.UUID
    status: Literal["inserted", "unchanged"]
    version: int
    relationship_hash: str
