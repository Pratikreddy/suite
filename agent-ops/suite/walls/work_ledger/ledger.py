"""Canonical work ledger primitives for Suite Phase 1.

The work ledger owns intended work. Human-readable task files are projections
and must not be treated as source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from suite.walls.approval_ledger.ledger import ApprovalEvent, validate_approval_event


WORK_STATUSES = frozenset(
    {
        "proposed",
        "approved",
        "active",
        "blocked",
        "review_ready",
        "approved_done",
        "rejected",
        "superseded",
    }
)

OPEN_STATUSES = frozenset({"proposed", "approved", "active", "blocked", "review_ready"})
TERMINAL_STATUSES = frozenset({"approved_done", "rejected", "superseded"})
PROJECTION_ONLY_FILES = ("task-list.md", "tasks-completed.md")


class WorkLedgerError(ValueError):
    """Raised when work ledger records violate governance rules."""


@dataclass(frozen=True)
class CompletionEvent:
    completion_event_id: str
    work_item_id: str
    project_id: str
    completed_by: str
    completed_at: str
    summary: str
    evidence_refs: tuple[str, ...]
    approval_status: str = "pending_review"
    approval_event_id: str | None = None
    reviewer_id: str | None = None
    approval_ref: str | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "CompletionEvent":
        return cls(
            completion_event_id=str(data.get("completion_event_id", "")),
            work_item_id=str(data.get("work_item_id", "")),
            project_id=str(data.get("project_id", "")),
            completed_by=str(data.get("completed_by", "")),
            completed_at=str(data.get("completed_at", "")),
            summary=str(data.get("summary", "")),
            evidence_refs=tuple(str(item) for item in data.get("evidence_refs", ()) or ()),
            approval_status=str(data.get("approval_status", "pending_review")),
            approval_event_id=_optional_str(data.get("approval_event_id")),
            reviewer_id=_optional_str(data.get("reviewer_id")),
            approval_ref=_optional_str(data.get("approval_ref")),
        )


@dataclass(frozen=True)
class WorkItem:
    work_item_id: str
    project_id: str
    owner: str
    source_record_id: str
    intent: str
    status: str
    approval_gate: str
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)
    bric_id: str | None = None
    completion_event_id: str | None = None
    superseded_by: str | None = None
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "WorkItem":
        return cls(
            work_item_id=str(data.get("work_item_id", "")),
            project_id=str(data.get("project_id", "")),
            owner=str(data.get("owner", "")),
            source_record_id=str(data.get("source_record_id", "")),
            intent=str(data.get("intent", "")),
            status=str(data.get("status", "")),
            approval_gate=str(data.get("approval_gate", "")),
            evidence_refs=tuple(str(item) for item in data.get("evidence_refs", ()) or ()),
            bric_id=_optional_str(data.get("bric_id")),
            completion_event_id=_optional_str(data.get("completion_event_id")),
            superseded_by=_optional_str(data.get("superseded_by")),
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
        )


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def validate_completion_event(event: CompletionEvent) -> None:
    required = {
        "completion_event_id": event.completion_event_id,
        "work_item_id": event.work_item_id,
        "project_id": event.project_id,
        "completed_by": event.completed_by,
        "completed_at": event.completed_at,
        "summary": event.summary,
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        raise WorkLedgerError(f"completion event missing required fields: {', '.join(missing)}")
    if not event.evidence_refs:
        raise WorkLedgerError("completion event requires evidence_refs")
    if event.approval_status not in {"pending_review", "approved", "rejected"}:
        raise WorkLedgerError(f"invalid completion approval_status: {event.approval_status}")
    if event.approval_status == "approved":
        if not event.approval_event_id or not event.reviewer_id or not event.approval_ref:
            raise WorkLedgerError("approved completion requires approval_event_id, reviewer_id, and approval_ref")


def validate_work_item(
    item: WorkItem,
    completion_events: Mapping[str, CompletionEvent] | None = None,
    approval_events: Mapping[str, ApprovalEvent] | None = None,
) -> None:
    required = {
        "work_item_id": item.work_item_id,
        "project_id": item.project_id,
        "owner": item.owner,
        "source_record_id": item.source_record_id,
        "intent": item.intent,
        "status": item.status,
        "approval_gate": item.approval_gate,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        raise WorkLedgerError(f"work item missing required fields: {', '.join(missing)}")
    if item.status not in WORK_STATUSES:
        raise WorkLedgerError(f"invalid work status: {item.status}")
    if item.status == "approved_done":
        if not item.completion_event_id:
            raise WorkLedgerError("approved_done requires completion_event_id")
        completions = completion_events or {}
        event = completions.get(item.completion_event_id)
        if event is None:
            raise WorkLedgerError("approved_done requires matching completion evidence")
        validate_completion_event(event)
        if event.work_item_id != item.work_item_id:
            raise WorkLedgerError("completion event is for a different work item")
        if event.project_id != item.project_id:
            raise WorkLedgerError("completion event is for a different project")
        if event.approval_status != "approved":
            raise WorkLedgerError("approved_done requires approved completion evidence")
        approvals = approval_events or {}
        if not event.approval_event_id:
            raise WorkLedgerError("approved_done requires approval_event_id")
        approval = approvals.get(event.approval_event_id)
        if approval is None:
            raise WorkLedgerError("approved_done requires matching approval event")
        validate_approval_event(approval)
        if approval.work_item_id != item.work_item_id:
            raise WorkLedgerError("approval event is for a different work item")
        if approval.completion_event_id != event.completion_event_id:
            raise WorkLedgerError("approval event is for a different completion")
        if approval.project_id != item.project_id:
            raise WorkLedgerError("approval event is for a different project")
        if approval.decision != "approved":
            raise WorkLedgerError("approved_done requires approved approval event")
        if approval.reviewer_id != event.reviewer_id or approval.approval_ref != event.approval_ref:
            raise WorkLedgerError("completion event approval mirror does not match approval event")
    if item.status == "superseded" and not item.superseded_by:
        raise WorkLedgerError("superseded work requires superseded_by")


def index_completion_events(events: list[CompletionEvent]) -> dict[str, CompletionEvent]:
    indexed: dict[str, CompletionEvent] = {}
    for event in events:
        validate_completion_event(event)
        if event.completion_event_id in indexed:
            raise WorkLedgerError(f"duplicate completion_event_id: {event.completion_event_id}")
        indexed[event.completion_event_id] = event
    return indexed


def validate_ledger(
    items: list[WorkItem],
    events: list[CompletionEvent],
    approvals: list[ApprovalEvent] | None = None,
) -> None:
    completions = index_completion_events(events)
    approval_index = {approval.approval_event_id: approval for approval in approvals or []}
    seen: set[str] = set()
    for item in items:
        if item.work_item_id in seen:
            raise WorkLedgerError(f"duplicate work_item_id: {item.work_item_id}")
        seen.add(item.work_item_id)
        validate_work_item(item, completions, approval_index)


def open_work_items(items: list[WorkItem]) -> list[WorkItem]:
    return sorted(
        (item for item in items if item.status in OPEN_STATUSES),
        key=lambda item: (item.project_id, item.work_item_id),
    )


def approved_completion_events(events: list[CompletionEvent]) -> list[CompletionEvent]:
    return sorted(
        (event for event in events if event.approval_status == "approved"),
        key=lambda event: (event.completed_at, event.work_item_id, event.completion_event_id),
    )
