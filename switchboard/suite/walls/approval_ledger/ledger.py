"""Approval-event contract shared by Switchboard backend walls."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


class ApprovalLedgerError(ValueError):
    """Raised when an approval event is malformed or unsafe."""


GATES = tuple(f"G{index}" for index in range(8))
DECISIONS = frozenset({"approved", "rejected", "denied", "needs_changes"})


@dataclass(frozen=True)
class ApprovalEvent:
    approval_event_id: str
    work_item_id: str
    project_id: str
    reviewer_id: str
    reviewer_role: str
    work_owner_id: str
    completed_by: str
    reviewed_at: str
    decision: str
    gate: str
    ceo_gate: bool
    approval_ref: str
    completion_event_id: str
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ApprovalEvent":
        if not isinstance(value, Mapping):
            raise ApprovalLedgerError("approval event must be a mapping")
        data = dict(value)
        data["evidence_refs"] = _tuple_text(data.get("evidence_refs") or ())
        return cls(**{key: data.get(key) for key in cls.__dataclass_fields__})

    def to_mapping(self) -> dict[str, Any]:
        return {**self.__dict__, "evidence_refs": list(self.evidence_refs)}


def validate_approval_event(event: ApprovalEvent | Mapping[str, Any]) -> None:
    row = event if isinstance(event, ApprovalEvent) else ApprovalEvent.from_mapping(event)
    required = {
        "approval_event_id": row.approval_event_id,
        "work_item_id": row.work_item_id,
        "project_id": row.project_id,
        "reviewer_id": row.reviewer_id,
        "reviewer_role": row.reviewer_role,
        "work_owner_id": row.work_owner_id,
        "completed_by": row.completed_by,
        "reviewed_at": row.reviewed_at,
        "decision": row.decision,
        "gate": row.gate,
        "approval_ref": row.approval_ref,
        "completion_event_id": row.completion_event_id,
    }
    missing = sorted(name for name, value in required.items() if not _text(value))
    if missing:
        raise ApprovalLedgerError(f"approval event missing required fields: {', '.join(missing)}")
    if row.decision not in DECISIONS:
        raise ApprovalLedgerError(f"invalid approval decision: {row.decision}")
    if row.gate not in GATES:
        raise ApprovalLedgerError(f"invalid approval gate: {row.gate}")
    if not isinstance(row.ceo_gate, bool):
        raise ApprovalLedgerError("ceo_gate must be boolean")
    if not row.evidence_refs:
        raise ApprovalLedgerError("approval evidence_refs are required")
    if row.gate == "G5" and (not row.ceo_gate or row.reviewer_role != "ceo"):
        raise ApprovalLedgerError("G5 approval requires reviewer_role=ceo and ceo_gate=true")
    if same_actor(row.reviewer_id, row.completed_by) or same_actor(row.reviewer_id, row.work_owner_id):
        raise ApprovalLedgerError("approval reviewer must be independent")


def same_actor(left: str | None, right: str | None) -> bool:
    return _actor(left) == _actor(right) and bool(_actor(left))


def _actor(value: str | None) -> str:
    return str(value or "").strip().lower().removeprefix("reviewer:").removeprefix("builder:")


def _tuple_text(values: Any) -> tuple[str, ...]:
    if isinstance(values, str):
        values = (values,)
    return tuple(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()
