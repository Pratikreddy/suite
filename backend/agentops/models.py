"""Typed Agent Ops rows and build contracts.

The types deliberately mirror the PostgreSQL ``agentops`` table instead of
legacy Markdown files.  JSONB proof and relationship values are validated at
the API boundary and again when a consumption build reads them.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import PurePosixPath
from urllib.parse import urlparse
from typing import Any, Mapping, Sequence
from uuid import UUID


SCHEMA_VERSION = "agentops-entry-v1"
GENERATOR_VERSION = "agentops-consumption-v1"

ENTRY_TYPES = frozenset(
    {
        "instruction",
        "decision",
        "task",
        "proof",
        "note",
        "incident",
        "policy",
        "question",
        "answer",
        "research",
        "mistake",
        "approval",
    }
)
ENTRY_STATUSES = frozenset(
    {"draft", "active", "completed", "superseded", "cancelled", "blocked"}
)
PRIVACY_LEVELS = frozenset({"public_safe", "internal", "private"})
OUTPUT_KINDS = frozenset({"markdown", "json", "context"})

_LOGICAL_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,239}$")
_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,159}$")
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$")


class AgentOpsValidationError(ValueError):
    """An Agent Ops row or requested output violates its durable contract."""


def canonical_json(value: Any, *, pretty: bool = False) -> str:
    """Return deterministic UTF-8 JSON with datetime/UUID support."""

    def default(item: Any) -> str:
        if isinstance(item, (datetime, date)):
            return item.isoformat()
        if isinstance(item, UUID):
            return str(item)
        raise TypeError(f"not JSON serializable: {type(item).__name__}")

    if pretty:
        return json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            default=default,
        ) + "\n"
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=default,
    )


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical_timestamp(value: Any, field_name: str) -> str:
    text = _nonempty(value, field_name, limit=80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AgentOpsValidationError(f"{field_name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise AgentOpsValidationError(f"{field_name} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _json_value(value: Any, *, field_name: str, expected: type) -> Any:
    if value is None:
        return expected()
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise AgentOpsValidationError(f"{field_name} is not valid JSON") from exc
    if not isinstance(value, expected):
        raise AgentOpsValidationError(
            f"{field_name} must be {expected.__name__}, got {type(value).__name__}"
        )
    return value


def _nonempty(value: Any, field_name: str, *, limit: int | None = None) -> str:
    text = str(value or "").strip()
    if not text:
        raise AgentOpsValidationError(f"{field_name} is required")
    if "\x00" in text:
        raise AgentOpsValidationError(f"{field_name} contains a NUL byte")
    if limit is not None and len(text) > limit:
        raise AgentOpsValidationError(f"{field_name} exceeds {limit} characters")
    return text


def _optional_text(value: Any, field_name: str, *, limit: int | None = None) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if "\x00" in text:
        raise AgentOpsValidationError(f"{field_name} contains a NUL byte")
    if limit is not None and len(text) > limit:
        raise AgentOpsValidationError(f"{field_name} exceeds {limit} characters")
    return text


def _uuid_text(value: Any, field_name: str, *, optional: bool = False) -> str:
    text = str(value or "").strip()
    if optional and not text:
        return ""
    try:
        return str(UUID(text))
    except (ValueError, AttributeError) as exc:
        raise AgentOpsValidationError(f"{field_name} must be a UUID") from exc


def validate_proofs(value: Any) -> tuple[dict[str, Any], ...]:
    rows = _json_value(value, field_name="proofs_json", expected=list)
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            raise AgentOpsValidationError(f"proofs_json[{index}] must be an object")
        proof_id = _nonempty(item.get("proof_id"), f"proofs_json[{index}].proof_id", limit=160)
        if proof_id in seen:
            raise AgentOpsValidationError(f"duplicate proof_id: {proof_id}")
        seen.add(proof_id)
        reference = _nonempty(item.get("reference"), f"proofs_json[{index}].reference", limit=1000)
        lowered = reference.lower()
        if reference.startswith(("/", "~")) or lowered.startswith("file:") or "\\" in reference:
            raise AgentOpsValidationError(
                f"proofs_json[{index}].reference must be an ID or URL, not a filesystem path"
            )
        parsed = urlparse(reference)
        if not parsed.scheme and "/" in reference:
            relative = PurePosixPath(reference)
            if any(part in {"", ".", ".."} for part in relative.parts):
                raise AgentOpsValidationError(
                    f"proofs_json[{index}].reference is not a safe relative artifact reference"
                )
        digest = _optional_text(item.get("sha256"), f"proofs_json[{index}].sha256", limit=64).lower()
        if digest and (len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest)):
            raise AgentOpsValidationError(f"proofs_json[{index}].sha256 must be 64 lowercase hex characters")
        metadata = _json_value(
            item.get("metadata", {}),
            field_name=f"proofs_json[{index}].metadata",
            expected=dict,
        )
        normalized.append(
            {
                "proof_id": proof_id,
                "proof_type": _nonempty(
                    item.get("proof_type") or "evidence",
                    f"proofs_json[{index}].proof_type",
                    limit=80,
                ),
                "label": _optional_text(item.get("label"), f"proofs_json[{index}].label", limit=240),
                "reference": reference,
                "sha256": digest,
                "captured_at": _optional_text(
                    item.get("captured_at"),
                    f"proofs_json[{index}].captured_at",
                    limit=80,
                ),
                "metadata": metadata,
            }
        )
    return tuple(normalized)


def validate_relationships(value: Any) -> tuple[dict[str, Any], ...]:
    rows = _json_value(value, field_name="relationships_json", expected=list)
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            raise AgentOpsValidationError(f"relationships_json[{index}] must be an object")
        relation_type = _nonempty(
            item.get("relation_type"),
            f"relationships_json[{index}].relation_type",
            limit=80,
        )
        target_type = _nonempty(
            item.get("target_type"),
            f"relationships_json[{index}].target_type",
            limit=80,
        )
        target_id = _nonempty(
            item.get("target_id"),
            f"relationships_json[{index}].target_id",
            limit=240,
        )
        key = (relation_type, target_type, target_id)
        if key in seen:
            raise AgentOpsValidationError(
                f"duplicate relationship: {relation_type}/{target_type}/{target_id}"
            )
        seen.add(key)
        metadata = _json_value(
            item.get("metadata", {}),
            field_name=f"relationships_json[{index}].metadata",
            expected=dict,
        )
        normalized.append(
            {
                "relation_type": relation_type,
                "target_type": target_type,
                "target_id": target_id,
                "label": _optional_text(
                    item.get("label"),
                    f"relationships_json[{index}].label",
                    limit=240,
                ),
                "metadata": metadata,
            }
        )
    return tuple(normalized)


def validate_tags(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise AgentOpsValidationError("tags must be an array")
    normalized: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        tag = _nonempty(item, f"tags[{index}]", limit=80)
        if tag in seen:
            raise AgentOpsValidationError(f"duplicate tag: {tag}")
        seen.add(tag)
        normalized.append(tag)
    if len(normalized) > 100:
        raise AgentOpsValidationError("tags exceeds 100 values")
    return tuple(normalized)


@dataclass(frozen=True)
class AgentOpsCreateRequest:
    """Validated append-only write request before IDs and version are assigned."""

    logical_key: str
    idempotency_key: str
    entry_type: str
    title: str
    content_markdown: str
    instructions_markdown: str
    decision_markdown: str
    decision_rationale_markdown: str
    status: str
    owner_id: str
    privacy_level: str
    effective_at: str
    proofs: tuple[dict[str, Any], ...]
    relationships: tuple[dict[str, Any], ...]
    tags: tuple[str, ...]
    metadata: dict[str, Any]
    expected_previous_agentops_id: str = ""

    @classmethod
    def from_mapping(cls, body: Mapping[str, Any]) -> "AgentOpsCreateRequest":
        if not isinstance(body, Mapping):
            raise AgentOpsValidationError("Agent Ops write body must be an object")
        logical_key = _nonempty(body.get("logical_key"), "logical_key", limit=240).lower()
        if not _LOGICAL_KEY_RE.fullmatch(logical_key):
            raise AgentOpsValidationError("logical_key must use 2-240 lowercase letters, digits, . _ : / or -")
        idempotency_key = _nonempty(
            body.get("idempotency_key"),
            "idempotency_key",
            limit=200,
        )
        if not _IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key):
            raise AgentOpsValidationError(
                "idempotency_key must use 8-200 letters, digits, . _ : / or -"
            )
        entry_type = _nonempty(body.get("entry_type"), "entry_type", limit=80).lower()
        if entry_type not in ENTRY_TYPES:
            raise AgentOpsValidationError(f"unsupported entry_type: {entry_type}")
        status = _nonempty(body.get("status") or "active", "status", limit=40).lower()
        if status not in ENTRY_STATUSES:
            raise AgentOpsValidationError(f"unsupported status: {status}")
        privacy = _nonempty(
            body.get("privacy_level") or "internal",
            "privacy_level",
            limit=40,
        ).lower()
        if privacy not in PRIVACY_LEVELS:
            raise AgentOpsValidationError(f"unsupported privacy_level: {privacy}")
        owner = _nonempty(body.get("owner_id"), "owner_id", limit=160)
        if not _OWNER_RE.fullmatch(owner):
            raise AgentOpsValidationError("owner_id contains unsupported characters")
        instructions = _optional_text(body.get("instructions_markdown"), "instructions_markdown")
        decision = _optional_text(body.get("decision_markdown"), "decision_markdown")
        rationale = _optional_text(
            body.get("decision_rationale_markdown"),
            "decision_rationale_markdown",
        )
        proofs = validate_proofs(body.get("proofs", body.get("proofs_json", [])))
        relationships = validate_relationships(
            body.get("relationships", body.get("relationships_json", []))
        )
        metadata = _json_value(
            body.get("metadata", body.get("metadata_json", {})),
            field_name="metadata",
            expected=dict,
        )
        try:
            canonical_json(metadata)
        except (TypeError, ValueError) as exc:
            raise AgentOpsValidationError("metadata must contain JSON values") from exc
        if entry_type == "instruction" and not instructions:
            raise AgentOpsValidationError("instruction rows require instructions_markdown")
        if entry_type == "decision" and not decision:
            raise AgentOpsValidationError("decision rows require decision_markdown")
        if entry_type == "decision" and not rationale:
            raise AgentOpsValidationError("decision rows require decision_rationale_markdown")
        if entry_type == "proof" and not proofs:
            raise AgentOpsValidationError("proof rows require at least one structured proof")
        return cls(
            logical_key=logical_key,
            idempotency_key=idempotency_key,
            entry_type=entry_type,
            title=_nonempty(body.get("title"), "title", limit=300),
            content_markdown=_nonempty(body.get("content_markdown"), "content_markdown"),
            instructions_markdown=instructions,
            decision_markdown=decision,
            decision_rationale_markdown=rationale,
            status=status,
            owner_id=owner,
            privacy_level=privacy,
            effective_at=canonical_timestamp(body.get("effective_at"), "effective_at"),
            proofs=proofs,
            relationships=relationships,
            tags=validate_tags(body.get("tags", [])),
            metadata=metadata,
            expected_previous_agentops_id=_uuid_text(
                body.get("expected_previous_agentops_id"),
                "expected_previous_agentops_id",
                optional=True,
            ),
        )

    def request_payload(self) -> dict[str, Any]:
        return {
            "schema_version": "agentops-write-request-v1",
            "logical_key": self.logical_key,
            "entry_type": self.entry_type,
            "title": self.title,
            "content_markdown": self.content_markdown,
            "instructions_markdown": self.instructions_markdown,
            "decision_markdown": self.decision_markdown,
            "decision_rationale_markdown": self.decision_rationale_markdown,
            "status": self.status,
            "owner_id": self.owner_id,
            "privacy_level": self.privacy_level,
            "effective_at": self.effective_at,
            "proofs": list(self.proofs),
            "relationships": list(self.relationships),
            "tags": list(self.tags),
            "metadata": self.metadata,
            "expected_previous_agentops_id": self.expected_previous_agentops_id or None,
        }

    def request_hash(self) -> str:
        return sha256_text(canonical_json(self.request_payload()))


@dataclass(frozen=True)
class AgentOpsEntry:
    agentops_id: str
    logical_key: str
    idempotency_key: str
    request_hash: str
    version: int
    registry_id: str
    source_lane_registry_id: str
    palimpsest_id: str
    entry_type: str
    title: str
    content_markdown: str
    instructions_markdown: str
    decision_markdown: str
    decision_rationale_markdown: str
    status: str
    owner_id: str
    privacy_level: str
    source_lane_id: str
    content_hash: str
    effective_at: str
    proofs: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    relationships: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    tags: tuple[str, ...] = field(default_factory=tuple)
    metadata: dict[str, Any] = field(default_factory=dict)
    supersedes_agentops_id: str = ""
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "AgentOpsEntry":
        try:
            version = int(row.get("version") or 0)
        except (TypeError, ValueError) as exc:
            raise AgentOpsValidationError("version must be an integer") from exc
        if version <= 0:
            raise AgentOpsValidationError("version must be greater than zero")

        entry_type = _nonempty(row.get("entry_type"), "entry_type", limit=80).lower()
        if entry_type not in ENTRY_TYPES:
            raise AgentOpsValidationError(f"unsupported entry_type: {entry_type}")
        status = _nonempty(row.get("status"), "status", limit=40).lower()
        if status not in ENTRY_STATUSES:
            raise AgentOpsValidationError(f"unsupported status: {status}")
        privacy = _nonempty(row.get("privacy_level"), "privacy_level", limit=40).lower()
        if privacy not in PRIVACY_LEVELS:
            raise AgentOpsValidationError(f"unsupported privacy_level: {privacy}")

        entry = cls(
            agentops_id=_uuid_text(row.get("agentops_id"), "agentops_id"),
            logical_key=_nonempty(row.get("logical_key"), "logical_key", limit=240),
            idempotency_key=_nonempty(row.get("idempotency_key"), "idempotency_key", limit=200),
            request_hash=_nonempty(row.get("request_hash"), "request_hash", limit=64).lower(),
            version=version,
            registry_id=_uuid_text(row.get("registry_id"), "registry_id"),
            source_lane_registry_id=_uuid_text(
                row.get("source_lane_registry_id"),
                "source_lane_registry_id",
            ),
            palimpsest_id=_uuid_text(row.get("palimpsest_id"), "palimpsest_id"),
            entry_type=entry_type,
            title=_nonempty(row.get("title"), "title", limit=300),
            content_markdown=_nonempty(row.get("content_markdown"), "content_markdown"),
            instructions_markdown=_optional_text(row.get("instructions_markdown"), "instructions_markdown"),
            decision_markdown=_optional_text(row.get("decision_markdown"), "decision_markdown"),
            decision_rationale_markdown=_optional_text(
                row.get("decision_rationale_markdown"),
                "decision_rationale_markdown",
            ),
            status=status,
            owner_id=_nonempty(row.get("owner_id"), "owner_id", limit=160),
            privacy_level=privacy,
            source_lane_id=_nonempty(row.get("source_lane_id"), "source_lane_id", limit=120),
            content_hash=_nonempty(row.get("content_hash"), "content_hash", limit=64).lower(),
            effective_at=canonical_timestamp(row.get("effective_at"), "effective_at"),
            proofs=validate_proofs(row.get("proofs_json", [])),
            relationships=validate_relationships(row.get("relationships_json", [])),
            tags=validate_tags(row.get("tags", [])),
            metadata=_json_value(row.get("metadata_json", {}), field_name="metadata_json", expected=dict),
            supersedes_agentops_id=_uuid_text(
                row.get("supersedes_agentops_id"),
                "supersedes_agentops_id",
                optional=True,
            ),
            created_at=_optional_text(row.get("created_at"), "created_at", limit=80),
            updated_at=_optional_text(row.get("updated_at"), "updated_at", limit=80),
        )
        if len(entry.request_hash) != 64 or any(ch not in "0123456789abcdef" for ch in entry.request_hash):
            raise AgentOpsValidationError("request_hash must be 64 lowercase hex characters")
        expected_request_hash = entry.compute_request_hash()
        if entry.request_hash != expected_request_hash:
            raise AgentOpsValidationError(
                f"request_hash mismatch for {entry.agentops_id}: "
                f"stored={entry.request_hash} expected={expected_request_hash}"
            )
        if len(entry.content_hash) != 64 or any(ch not in "0123456789abcdef" for ch in entry.content_hash):
            raise AgentOpsValidationError("content_hash must be 64 lowercase hex characters")
        expected = entry.compute_content_hash()
        if entry.content_hash != expected:
            raise AgentOpsValidationError(
                f"content_hash mismatch for {entry.agentops_id}: stored={entry.content_hash} expected={expected}"
            )
        if entry.entry_type == "instruction" and not entry.instructions_markdown:
            raise AgentOpsValidationError("instruction rows require instructions_markdown")
        if entry.entry_type == "decision" and not entry.decision_markdown:
            raise AgentOpsValidationError("decision rows require decision_markdown")
        if entry.entry_type == "decision" and not entry.decision_rationale_markdown:
            raise AgentOpsValidationError("decision rows require decision_rationale_markdown")
        if entry.entry_type == "proof" and not entry.proofs:
            raise AgentOpsValidationError("proof rows require at least one structured proof")
        return entry

    def content_payload(self) -> dict[str, Any]:
        """Fields whose change must create a new content hash/version."""

        return {
            "schema_version": SCHEMA_VERSION,
            "logical_key": self.logical_key,
            "version": self.version,
            "entry_type": self.entry_type,
            "title": self.title,
            "content_markdown": self.content_markdown,
            "instructions_markdown": self.instructions_markdown,
            "decision_markdown": self.decision_markdown,
            "decision_rationale_markdown": self.decision_rationale_markdown,
            "status": self.status,
            "owner_id": self.owner_id,
            "privacy_level": self.privacy_level,
            "source_lane_id": self.source_lane_id,
            "effective_at": self.effective_at,
            "proofs": list(self.proofs),
            "relationships": list(self.relationships),
            "tags": list(self.tags),
            "metadata": self.metadata,
            "supersedes_agentops_id": self.supersedes_agentops_id or None,
        }

    def write_request_payload(self) -> dict[str, Any]:
        """Reconstruct the normalized request whose digest guards idempotency."""

        return {
            "schema_version": "agentops-write-request-v1",
            "logical_key": self.logical_key,
            "entry_type": self.entry_type,
            "title": self.title,
            "content_markdown": self.content_markdown,
            "instructions_markdown": self.instructions_markdown,
            "decision_markdown": self.decision_markdown,
            "decision_rationale_markdown": self.decision_rationale_markdown,
            "status": self.status,
            "owner_id": self.owner_id,
            "privacy_level": self.privacy_level,
            "effective_at": self.effective_at,
            "proofs": list(self.proofs),
            "relationships": list(self.relationships),
            "tags": list(self.tags),
            "metadata": self.metadata,
            "expected_previous_agentops_id": self.supersedes_agentops_id or None,
        }

    def compute_request_hash(self) -> str:
        return sha256_text(canonical_json(self.write_request_payload()))

    def compute_content_hash(self) -> str:
        return sha256_text(canonical_json(self.content_payload()))

    def export_payload(self) -> dict[str, Any]:
        return {
            "agentops_id": self.agentops_id,
            "idempotency_key": self.idempotency_key,
            "request_hash": self.request_hash,
            "registry_id": self.registry_id,
            "source_lane_registry_id": self.source_lane_registry_id,
            "palimpsest_id": self.palimpsest_id,
            **self.content_payload(),
            "content_hash": self.content_hash,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class OutputSpec:
    kind: str
    relative_path: str

    def __post_init__(self) -> None:
        kind = self.kind.strip().lower()
        if kind not in OUTPUT_KINDS:
            raise AgentOpsValidationError(f"unsupported output kind: {kind}")
        if "\\" in self.relative_path or "\x00" in self.relative_path:
            raise AgentOpsValidationError("output path must use safe POSIX separators")
        path = PurePosixPath(self.relative_path)
        if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
            raise AgentOpsValidationError(f"output path escapes build root: {self.relative_path!r}")
        if kind == "json" and path.suffix.lower() != ".json":
            raise AgentOpsValidationError("JSON output must end in .json")
        if kind in {"markdown", "context"} and path.suffix.lower() != ".md":
            raise AgentOpsValidationError(f"{kind} output must end in .md")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "relative_path", path.as_posix())


@dataclass(frozen=True)
class BuildResult:
    release_id: str
    snapshot_hash: str
    row_count: int
    output_root: str
    release_path: str
    outputs: tuple[dict[str, Any], ...]
    dry_run: bool
    reused: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "agentops-build-result-v1",
            "release_id": self.release_id,
            "snapshot_hash": self.snapshot_hash,
            "row_count": self.row_count,
            "output_root": self.output_root,
            "release_path": self.release_path,
            "outputs": list(self.outputs),
            "dry_run": self.dry_run,
            "reused": self.reused,
        }


def snapshot_payload(
    entries: Sequence[AgentOpsEntry],
    *,
    statuses: Sequence[str],
    privacy_levels: Sequence[str],
) -> dict[str, Any]:
    return {
        "schema_version": "agentops-snapshot-v1",
        "generator_version": GENERATOR_VERSION,
        "filters": {
            "statuses": sorted(set(statuses)),
            "privacy_levels": sorted(set(privacy_levels)),
        },
        "entries": [entry.export_payload() for entry in entries],
    }


def snapshot_hash(
    entries: Sequence[AgentOpsEntry],
    *,
    statuses: Sequence[str],
    privacy_levels: Sequence[str],
) -> str:
    return sha256_text(
        canonical_json(
            snapshot_payload(
                entries,
                statuses=statuses,
                privacy_levels=privacy_levels,
            )
        )
    )
