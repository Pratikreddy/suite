"""Pure in-memory Suite bric v2 registry."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Iterable, Mapping


STATUSES = frozenset({"new", "active", "blocked", "done", "superseded"})
SEMANTIC_FIELDS = (
    "id",
    "owner",
    "wall_id",
    "project_id",
    "intent",
    "inputs",
    "outputs",
    "allowed_paths",
    "forbidden_paths",
    "tests",
    "evidence_refs",
    "approval_gate",
    "rollback_plan",
    "drift_budget",
    "status",
)
COMPUTED_FIELDS = frozenset({"fingerprint", "lineage", "computed_at"})


class BricRegistryError(ValueError): pass

@dataclass(frozen=True)
class BricRecord:
    id: str
    owner: str
    wall_id: str
    project_id: str
    intent: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    allowed_paths: tuple[str, ...]
    forbidden_paths: tuple[str, ...]
    tests: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    approval_gate: str
    rollback_plan: str
    drift_budget: Mapping[str, Any]
    status: str
    lineage: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_semantic(cls, data: Mapping[str, Any], *, lineage: Iterable[str] = ()) -> "BricRecord":
        unknown = sorted(set(data) - set(SEMANTIC_FIELDS))
        computed = sorted(set(data) & COMPUTED_FIELDS)
        if computed:
            raise BricRegistryError(f"computed fields are adapter-owned: {', '.join(computed)}")
        if unknown:
            raise BricRegistryError(f"unknown bric fields: {', '.join(unknown)}")
        record = cls(
            id=_required(data, "id"),
            owner=_required(data, "owner"),
            wall_id=_required(data, "wall_id"),
            project_id=_required(data, "project_id"),
            intent=_required(data, "intent"),
            inputs=_strings(data.get("inputs")),
            outputs=_strings(data.get("outputs")),
            allowed_paths=_strings(data.get("allowed_paths")),
            forbidden_paths=_strings(data.get("forbidden_paths")),
            tests=_strings(data.get("tests")),
            evidence_refs=_strings(data.get("evidence_refs")),
            approval_gate=_required(data, "approval_gate"),
            rollback_plan=_required(data, "rollback_plan"),
            drift_budget=_mapping(data.get("drift_budget")),
            status=_required(data, "status"),
            lineage=_strings(lineage),
        )
        validate_bric_record(record)
        return record

    @property
    def fingerprint(self) -> str:
        return fingerprint_semantic(self.semantic_mapping())

    def semantic_mapping(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "owner": self.owner,
            "wall_id": self.wall_id,
            "project_id": self.project_id,
            "intent": self.intent,
            "inputs": list(self.inputs),
            "outputs": list(self.outputs),
            "allowed_paths": list(self.allowed_paths),
            "forbidden_paths": list(self.forbidden_paths),
            "tests": list(self.tests),
            "evidence_refs": list(self.evidence_refs),
            "approval_gate": self.approval_gate,
            "rollback_plan": self.rollback_plan,
            "drift_budget": dict(self.drift_budget),
            "status": self.status,
        }

    def to_mapping(self) -> dict[str, Any]:
        data = self.semantic_mapping()
        if self.lineage:
            data["lineage"] = list(self.lineage)
        data["fingerprint"] = self.fingerprint
        return data


def fingerprint_semantic(data: Mapping[str, Any]) -> str:
    payload = json.dumps(_canonical(data), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def validate_bric_record(record: BricRecord) -> None:
    required = {name: getattr(record, name) for name in ("id", "owner", "wall_id", "project_id", "intent", "approval_gate", "rollback_plan", "status")}
    missing = sorted(name for name, value in required.items() if not str(value).strip())
    if missing:
        raise BricRegistryError(f"bric record missing required fields: {', '.join(missing)}")
    if record.status not in STATUSES:
        raise BricRegistryError(f"invalid bric status: {record.status}")
    if not record.tests:
        raise BricRegistryError("bric registration requires tests")
    if not record.rollback_plan.strip():
        raise BricRegistryError("bric registration requires rollback_plan")


def build_registry(records: Iterable[BricRecord]) -> dict[str, Any]:
    brics = sorted(records, key=lambda row: row.id)
    seen: set[str] = set()
    for record in brics:
        validate_bric_record(record)
        if record.id in seen:
            raise BricRegistryError(f"duplicate bric id: {record.id}")
        seen.add(record.id)
    return {"schema_version": "suite-bric-registry-v2", "brics": [record.to_mapping() for record in brics]}


def _required(data: Mapping[str, Any], key: str) -> str:
    value = str(data.get(key) or "").strip()
    if not value:
        raise BricRegistryError(f"bric record requires {key}")
    return value


def _strings(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    items = (value,) if isinstance(value, str) else tuple(value)
    return tuple(dict.fromkeys(str(item).strip() for item in items if str(item).strip()))


def _mapping(value: Any) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise BricRegistryError("drift_budget must be a mapping")
    return dict(value)


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value
