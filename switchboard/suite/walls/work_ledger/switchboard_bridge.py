"""P4-B04 bridge from Switchboard task rows to Suite work ledger records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from suite.walls.approval_ledger.ledger import ApprovalEvent, ApprovalLedgerError, validate_approval_event
from suite.walls.work_ledger.ledger import CompletionEvent, WorkLedgerError, validate_completion_event


DONE_STATUSES = frozenset({"done", "completed", "approved_done"})


@dataclass(frozen=True)
class LegacyTaskRow:
    legacy_id: str
    project_id: str
    status: str
    summary: str
    source_ref: str
    work_item_id: str | None = None
    completion_event_id: str | None = None
    approval_event_id: str | None = None
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "LegacyTaskRow":
        evidence = data.get("evidence_refs", ()) or ()
        return cls(
            legacy_id=_required(data, "legacy_id"),
            project_id=_required(data, "project_id"),
            status=_required(data, "status"),
            summary=_required(data, "summary"),
            source_ref=_required(data, "source_ref"),
            work_item_id=_optional(data.get("work_item_id")),
            completion_event_id=_optional(data.get("completion_event_id")),
            approval_event_id=_optional(data.get("approval_event_id")),
            evidence_refs=tuple(str(ref) for ref in evidence if str(ref).strip()),
        )


def parse_tasks_completed_rows(text: str) -> list[LegacyTaskRow]:
    """Read the existing Switchboard ledger shape without treating it as truth."""

    rows: list[LegacyTaskRow] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("- ") or "|" not in stripped:
            continue
        parts = [part.strip() for part in stripped[2:].split("|")]
        if len(parts) < 6:
            continue
        attrs = _parse_attrs(parts[6:])
        rows.append(
            LegacyTaskRow(
                legacy_id=parts[0],
                project_id=attrs.get("project_id") or _project_from_wall(attrs.get("wall_id")) or "switchboard",
                status=parts[3],
                source_ref=parts[4],
                summary=parts[5],
                work_item_id=attrs.get("work_item_id") or parts[0],
                completion_event_id=attrs.get("completion_event_id"),
                approval_event_id=attrs.get("approval_event_id"),
                evidence_refs=tuple(ref for ref in (attrs.get("evidence_path"), attrs.get("evidence_ref")) if ref),
            )
        )
    return rows


def bridge_legacy_tasks(
    legacy_rows: Iterable[LegacyTaskRow | Mapping[str, Any]],
    completion_events: Iterable[CompletionEvent | Mapping[str, Any]],
    approval_events: Iterable[ApprovalEvent | Mapping[str, Any]],
    old_task_list_text: str | None = None,
) -> dict[str, object]:
    completions = _index_completions(completion_events)
    approvals = _index_approvals(approval_events)
    records: list[dict[str, object]] = []
    rejects: list[dict[str, str]] = []
    for row in sorted((_coerce_row(item) for item in legacy_rows), key=lambda item: item.legacy_id):
        if row.status in DONE_STATUSES:
            record, reason = _approved_record(row, completions, approvals)
            if reason:
                rejects.append({"legacy_id": row.legacy_id, "reason": reason})
            else:
                records.append(record)
            continue
        records.append(_open_record(row))
    return {
        "schema_version": "suite-switchboard-task-bridge-v1",
        "old_ledger_readable": True,
        "task_list_origin": "provided_read_only" if old_task_list_text is not None else "regenerated_from_bridge",
        "task_list_projection": _task_list_projection(records),
        "bridge_records": records,
        "rejects": rejects,
    }


def _approved_record(
    row: LegacyTaskRow,
    completions: Mapping[str, CompletionEvent],
    approvals: Mapping[str, ApprovalEvent],
) -> tuple[dict[str, object], str | None]:
    if not row.completion_event_id or not row.approval_event_id:
        return {}, "completed_row_requires_completion_and_approval_refs"
    completion = completions.get(row.completion_event_id)
    approval = approvals.get(row.approval_event_id)
    if completion is None or approval is None:
        return {}, "missing_completion_or_approval_event"
    try:
        validate_completion_event(completion)
        validate_approval_event(approval)
    except (WorkLedgerError, ApprovalLedgerError):
        return {}, "completed_row_requires_approved_approval_event"
    if completion.approval_status != "approved" or approval.decision != "approved":
        return {}, "completed_row_requires_approved_approval_event"
    if approval.approval_event_id != completion.approval_event_id:
        return {}, "approval_event_mismatch"
    if approval.completion_event_id != completion.completion_event_id:
        return {}, "completion_event_mismatch"
    if approval.work_item_id != completion.work_item_id or approval.project_id != completion.project_id:
        return {}, "work_or_project_mismatch"
    if completion.work_item_id != (row.work_item_id or completion.work_item_id):
        return {}, "work_item_mismatch"
    return (
        {
            "legacy_id": row.legacy_id,
            "work_item_id": completion.work_item_id,
            "completion_event_id": completion.completion_event_id,
            "approval_event_id": approval.approval_event_id,
            "project_id": completion.project_id,
            "migration_status": "approved_completion_projected",
            "evidence_refs": sorted(set(row.evidence_refs + completion.evidence_refs + approval.evidence_refs)),
        },
        None,
    )


def _open_record(row: LegacyTaskRow) -> dict[str, object]:
    return {
        "legacy_id": row.legacy_id,
        "work_item_id": row.work_item_id or row.legacy_id,
        "project_id": row.project_id,
        "status": row.status,
        "migration_status": "open_work_projection",
        "evidence_refs": sorted(set(row.evidence_refs + (row.source_ref,))),
    }


def _task_list_projection(records: Iterable[Mapping[str, object]]) -> str:
    rows = [
        f"- {item['work_item_id']} | {item['project_id']} | {item.get('status', 'approved_done')}"
        for item in records
        if item.get("migration_status") == "open_work_projection"
    ]
    return "\n".join(rows) + ("\n" if rows else "No open work items.\n")


def _coerce_row(item: LegacyTaskRow | Mapping[str, Any]) -> LegacyTaskRow:
    return item if isinstance(item, LegacyTaskRow) else LegacyTaskRow.from_mapping(item)


def _index_completions(items: Iterable[CompletionEvent | Mapping[str, Any]]) -> dict[str, CompletionEvent]:
    indexed: dict[str, CompletionEvent] = {}
    for item in items:
        event = item if isinstance(item, CompletionEvent) else CompletionEvent.from_mapping(item)
        validate_completion_event(event)
        if event.completion_event_id in indexed:
            raise WorkLedgerError(f"duplicate completion_event_id: {event.completion_event_id}")
        indexed[event.completion_event_id] = event
    return indexed


def _index_approvals(items: Iterable[ApprovalEvent | Mapping[str, Any]]) -> dict[str, ApprovalEvent]:
    indexed: dict[str, ApprovalEvent] = {}
    for item in items:
        event = item if isinstance(item, ApprovalEvent) else ApprovalEvent.from_mapping(item)
        if event.approval_event_id in indexed:
            raise ApprovalLedgerError(f"duplicate approval_event_id: {event.approval_event_id}")
        indexed[event.approval_event_id] = event
    return indexed


def _required(data: Mapping[str, Any], key: str) -> str:
    value = _optional(data.get(key))
    if not value:
        raise ValueError(f"legacy task row missing {key}")
    return value


def _optional(value: Any) -> str | None:
    text = "" if value is None else str(value).strip()
    return text or None


def _parse_attrs(parts: Iterable[str]) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for part in parts:
        if "=" in part:
            key, value = part.split("=", 1)
            attrs[key.strip()] = value.strip()
    return attrs


def _project_from_wall(wall_id: str | None) -> str | None:
    if not wall_id:
        return None
    for name in ("switchboard", "palimpsest", "agent-ops"):
        if name in wall_id:
            return name
    return None
