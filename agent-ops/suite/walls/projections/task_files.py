"""Deterministic task-list.md and tasks-completed.md projections."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, is_dataclass
from typing import Any, Iterable, Mapping

from suite.walls.approval_ledger.ledger import ApprovalEvent
from suite.walls.work_ledger.ledger import (
    CompletionEvent,
    WorkItem,
    approved_completion_events,
    open_work_items,
    validate_completion_event,
    validate_work_item,
)

GENERATOR = "suite.walls.projections.task_files.v1"


class ProjectionError(ValueError):
    """Raised when projected files drift from generated content."""


def _plain(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return value


def _stable_json(data: Any) -> str:
    return json.dumps(_plain(data), indent=2, sort_keys=True) + "\n"


def _input_hash(
    items: Iterable[WorkItem],
    events: Iterable[CompletionEvent],
    approvals: Iterable[ApprovalEvent] = (),
) -> str:
    payload = {
        "approval_events": [_plain(event) for event in approvals],
        "completion_events": [_plain(event) for event in events],
        "work_items": [_plain(item) for item in items],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def projection_metadata(
    items: list[WorkItem],
    events: list[CompletionEvent],
    approvals: list[ApprovalEvent] | None = None,
) -> dict[str, Any]:
    approvals = approvals or []
    return {
        "generator": GENERATOR,
        "input_hash": _input_hash(items, events, approvals),
        "work_item_count": len(items),
        "completion_event_count": len(events),
        "approval_event_count": len(approvals),
    }


def render_task_list(items: list[WorkItem], events: list[CompletionEvent]) -> str:
    metadata = projection_metadata(items, events)
    lines = [
        "# Task List",
        "",
        "Generated projection. Do not edit by hand.",
        "",
        f"generator: {metadata['generator']}",
        f"input_hash: {metadata['input_hash']}",
        "",
    ]
    open_items = open_work_items(items)
    if not open_items:
        lines.append("No open work items.")
    for item in open_items:
        lines.append(f"- [{item.status}] {item.work_item_id}: {item.intent}")
        lines.append(f"  - project: {item.project_id}")
        lines.append(f"  - owner: {item.owner}")
        lines.append(f"  - gate: {item.approval_gate}")
        if item.bric_id:
            lines.append(f"  - bric: {item.bric_id}")
    return "\n".join(lines).rstrip() + "\n"


def render_tasks_completed(
    items: list[WorkItem],
    events: list[CompletionEvent],
    approvals: list[ApprovalEvent] | None = None,
) -> str:
    metadata = projection_metadata(items, events, approvals)
    lines = [
        "# Tasks Completed",
        "",
        "Generated projection of approved completion events. Do not edit by hand.",
        "",
        f"generator: {metadata['generator']}",
        f"input_hash: {metadata['input_hash']}",
        "",
    ]
    completed = projectable_completion_events(items, events, approvals)
    if not completed:
        lines.append("No approved completion events.")
    for event in completed:
        lines.append(f"- {event.completed_at} {event.work_item_id}: {event.summary}")
        lines.append(f"  - completion_event_id: {event.completion_event_id}")
        lines.append(f"  - reviewer_id: {event.reviewer_id}")
        lines.append(f"  - approval_ref: {event.approval_ref}")
        lines.append(f"  - evidence_refs: {', '.join(event.evidence_refs)}")
    return "\n".join(lines).rstrip() + "\n"


def projectable_completion_events(
    items: list[WorkItem],
    events: list[CompletionEvent],
    approvals: list[ApprovalEvent] | None = None,
) -> list[CompletionEvent]:
    item_by_id = {item.work_item_id: item for item in items}
    approval_by_id = {approval.approval_event_id: approval for approval in approvals or []}
    rows: list[CompletionEvent] = []
    for event in approved_completion_events(events):
        validate_completion_event(event)
        item = item_by_id.get(event.work_item_id)
        if item is None:
            continue
        if item.status != "approved_done":
            continue
        if item.completion_event_id != event.completion_event_id:
            continue
        if not event.approval_event_id or event.approval_event_id not in approval_by_id:
            continue
        validate_work_item(item, {event.completion_event_id: event}, approval_by_id)
        rows.append(event)
    return rows


def render_json_companion(
    items: list[WorkItem],
    events: list[CompletionEvent],
    approvals: list[ApprovalEvent] | None = None,
) -> str:
    payload = {
        "metadata": projection_metadata(items, events, approvals),
        "task_list": [_plain(item) for item in open_work_items(items)],
        "tasks_completed": [_plain(event) for event in projectable_completion_events(items, events, approvals)],
    }
    return _stable_json(payload)


def build_projection_files(
    items: list[WorkItem],
    events: list[CompletionEvent],
    approvals: list[ApprovalEvent] | None = None,
) -> dict[str, str]:
    return {
        "task-list.md": render_task_list(items, events),
        "task-list.json": render_json_companion(items, events),
        "tasks-completed.md": render_tasks_completed(items, events, approvals),
        "tasks-completed.json": render_json_companion(items, events, approvals),
    }


def check_drift(expected: Mapping[str, str], actual: Mapping[str, str]) -> None:
    drifted = sorted(path for path, text in expected.items() if actual.get(path) != text)
    if drifted:
        raise ProjectionError(f"projection drift detected: {', '.join(drifted)}")
