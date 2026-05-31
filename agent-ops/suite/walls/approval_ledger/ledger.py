"""Reviewer gate primitives for Suite Phase 1."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


DECISIONS = frozenset({"approved", "rejected", "needs_changes", "blocked"})
GATES = frozenset({"G0", "G1", "G2", "G3", "G4", "G5", "G6", "G7"})
REVIEWER_ROLES = frozenset({"ceo", "manager", "reviewer", "canonical_editor", "other"})


class ApprovalLedgerError(ValueError):
    """Raised when reviewer gate records violate governance rules."""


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
    completion_event_id: str | None = None
    explicit_gate_ref: str | None = None
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "ApprovalEvent":
        metadata = data.get("metadata", {})
        return cls(
            approval_event_id=str(data.get("approval_event_id", "")),
            work_item_id=str(data.get("work_item_id", "")),
            project_id=str(data.get("project_id", "")),
            reviewer_id=str(data.get("reviewer_id", "")),
            reviewer_role=str(data.get("reviewer_role", "")),
            work_owner_id=str(data.get("work_owner_id", "")),
            completed_by=str(data.get("completed_by", "")),
            reviewed_at=str(data.get("reviewed_at", "")),
            decision=str(data.get("decision", "")),
            gate=str(data.get("gate", "")),
            ceo_gate=bool(data.get("ceo_gate", False)),
            approval_ref=str(data.get("approval_ref", "")),
            completion_event_id=_optional_str(data.get("completion_event_id")),
            explicit_gate_ref=_optional_str(data.get("explicit_gate_ref")),
            evidence_refs=tuple(str(item) for item in data.get("evidence_refs", ()) or ()),
            metadata=metadata if isinstance(metadata, Mapping) else {},
        )

    def as_completion_patch(self) -> dict[str, object]:
        """Fields a completion event can mirror after independent approval."""

        return {
            "approval_status": self.decision if self.decision in {"approved", "rejected"} else "pending_review",
            "approval_event_id": self.approval_event_id if self.decision == "approved" else None,
            "reviewer_id": self.reviewer_id if self.decision == "approved" else None,
            "approval_ref": self.approval_ref if self.decision == "approved" else None,
        }


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def same_actor(left: str, right: str) -> bool:
    return left.strip().casefold() == right.strip().casefold()


def validate_reviewer_independence(event: ApprovalEvent) -> None:
    reviewer = event.reviewer_id.strip()
    if not reviewer:
        raise ApprovalLedgerError("reviewer_id is required")
    if same_actor(reviewer, event.work_owner_id):
        raise ApprovalLedgerError("reviewer must be independent from work owner")
    if same_actor(reviewer, event.completed_by):
        raise ApprovalLedgerError("reviewer must be independent from builder")


def validate_approval_event(event: ApprovalEvent) -> None:
    required = {
        "approval_event_id": event.approval_event_id,
        "work_item_id": event.work_item_id,
        "project_id": event.project_id,
        "reviewer_id": event.reviewer_id,
        "reviewer_role": event.reviewer_role,
        "work_owner_id": event.work_owner_id,
        "completed_by": event.completed_by,
        "reviewed_at": event.reviewed_at,
        "decision": event.decision,
        "gate": event.gate,
        "approval_ref": event.approval_ref,
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        raise ApprovalLedgerError(f"approval event missing required fields: {', '.join(missing)}")
    if event.decision not in DECISIONS:
        raise ApprovalLedgerError(f"invalid decision: {event.decision}")
    if event.gate not in GATES:
        raise ApprovalLedgerError(f"invalid gate: {event.gate}")
    if event.reviewer_role not in REVIEWER_ROLES:
        raise ApprovalLedgerError(f"invalid reviewer_role: {event.reviewer_role}")
    validate_reviewer_independence(event)
    if event.ceo_gate and event.gate != "G5":
        raise ApprovalLedgerError("ceo_gate=true requires gate G5")
    if event.gate == "G5" and not event.ceo_gate:
        raise ApprovalLedgerError("G5 requires ceo_gate=true")
    if event.gate == "G5" and event.reviewer_role != "ceo":
        raise ApprovalLedgerError("G5 requires reviewer_role=ceo")
    if event.decision == "approved":
        if not event.completion_event_id:
            raise ApprovalLedgerError("approved decision requires completion_event_id")
        if not event.evidence_refs:
            raise ApprovalLedgerError("approved decision requires evidence_refs")


def completion_projection_allowed(event: ApprovalEvent) -> bool:
    validate_approval_event(event)
    return event.decision == "approved"


def index_approval_events(events: list[ApprovalEvent]) -> dict[str, ApprovalEvent]:
    indexed: dict[str, ApprovalEvent] = {}
    for event in events:
        validate_approval_event(event)
        if event.approval_event_id in indexed:
            raise ApprovalLedgerError(f"duplicate approval_event_id: {event.approval_event_id}")
        indexed[event.approval_event_id] = event
    return indexed
