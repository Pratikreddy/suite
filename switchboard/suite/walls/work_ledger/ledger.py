"""Minimal work-ledger event contract used by Switchboard approval gates."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


class WorkLedgerError(ValueError):
    """Raised when work-ledger completion data is invalid."""


@dataclass(frozen=True)
class CompletionEvent:
    completion_event_id: str
    work_item_id: str
    project_id: str
    completed_by: str
    completed_at: str
    summary: str
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)
    approval_status: str = "pending"
    approval_event_id: str | None = None
    reviewer_id: str | None = None
    approval_ref: str | None = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "CompletionEvent":
        if not isinstance(value, Mapping):
            raise WorkLedgerError("completion event must be a mapping")
        data = dict(value)
        data["evidence_refs"] = _tuple_text(data.get("evidence_refs") or ())
        return cls(**{key: data.get(key) for key in cls.__dataclass_fields__})

    def to_mapping(self) -> dict[str, Any]:
        return {**self.__dict__, "evidence_refs": list(self.evidence_refs)}


def validate_completion_event(event: CompletionEvent | Mapping[str, Any]) -> None:
    row = event if isinstance(event, CompletionEvent) else CompletionEvent.from_mapping(event)
    required = {
        "completion_event_id": row.completion_event_id,
        "work_item_id": row.work_item_id,
        "project_id": row.project_id,
        "completed_by": row.completed_by,
        "completed_at": row.completed_at,
        "summary": row.summary,
    }
    missing = sorted(name for name, value in required.items() if not _text(value))
    if missing:
        raise WorkLedgerError(f"completion event missing required fields: {', '.join(missing)}")
    if not row.evidence_refs:
        raise WorkLedgerError("completion evidence_refs are required")
    if row.approval_status == "approved":
        for name, value in {
            "approval_event_id": row.approval_event_id,
            "reviewer_id": row.reviewer_id,
            "approval_ref": row.approval_ref,
        }.items():
            if not _text(value):
                raise WorkLedgerError(f"approved completion missing {name}")


def _tuple_text(values: Any) -> tuple[str, ...]:
    if isinstance(values, str):
        values = (values,)
    return tuple(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()
