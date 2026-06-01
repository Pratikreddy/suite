"""Approval gate decisions for Switchboard actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from suite.walls.approval_ledger.ledger import ApprovalEvent, ApprovalLedgerError, same_actor, validate_approval_event
from suite.walls.work_ledger.ledger import CompletionEvent, WorkLedgerError, validate_completion_event

GATES = tuple(f"G{index}" for index in range(8))
ACTION_FIELDS = frozenset({"action_id", "id", "action_type", "operation", "actor_id", "project_id", "work_item_id", "completion_event_id", "required_gate", "approval_ref", "evidence_refs", "target_ref"})
COMPLETION_ACTIONS = frozenset({"completion", "expose_completion", "mark_done", "approved_done"})
GIT_WRITE_ACTIONS = frozenset({"git_write", "git_commit", "git_push", "git_archive", "commit", "push", "archive"})
SOURCE_EXPANSION_ACTIONS = frozenset({"source_expansion", "expand_source", "broad_source_crawl", "raw_review", "migration"})
DESTRUCTIVE_ACTIONS = frozenset({"destructive", "delete", "repo_delete", "remote_cleanup", "permanent_delete"})
DEFAULT_GATES = {"completion": "G4", "git_write": "G4", "source_expansion": "G5", "destructive": "G5"}
BLOCKING_POLICY_VALUES = frozenset({"blocked", "denied", "rejected", "failed", "unsafe"})

class ActionGateError(ValueError):
    pass


@dataclass(frozen=True)
class ActionGateDecision:
    allowed: bool
    blocked: bool
    reason: str
    required_gate: str
    approval_ref: str | None = None
    reviewer_id: str | None = None
    evidence_refs: tuple[str, ...] = ()

    def to_mapping(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "blocked": self.blocked,
            "reason": self.reason,
            "required_gate": self.required_gate,
            "approval_ref": self.approval_ref,
            "reviewer_id": self.reviewer_id,
            "evidence_refs": list(self.evidence_refs),
        }

def decide_action_gate(
    *,
    action_request: Mapping[str, Any],
    work_item: Mapping[str, Any] | Any,
    completion_event: CompletionEvent | Mapping[str, Any],
    approval_event: ApprovalEvent | Mapping[str, Any] | None,
    gate_requirement_map: Mapping[str, str] | None = None,
    git_policy_decisions: Iterable[Mapping[str, Any]] | Mapping[str, Any] = (),
    source_policy_decisions: Iterable[Mapping[str, Any]] | Mapping[str, Any] = (),
) -> ActionGateDecision:
    try:
        action = _action(action_request)
        kind = _action_kind(action)
        if not kind:
            return _block("unknown", "unsupported Switchboard action")
        work = _work(work_item)
        required_gate = _required_gate(action, kind, work, gate_requirement_map or {})
        evidence = _refs(action["evidence_refs"], work["evidence_refs"])
        if required_gate not in GATES:
            return _block(required_gate or "unknown", "required_gate is invalid", evidence_refs=evidence)
        completion = _completion(completion_event)
        evidence = _refs(evidence, completion.evidence_refs, _policy_evidence(git_policy_decisions), _policy_evidence(source_policy_decisions))
        match_error = _matching_error(action, work, completion)
        if match_error:
            return _block(required_gate, match_error, evidence_refs=evidence)
        policy_error = _policy_error(kind, git_policy_decisions, source_policy_decisions)
        if policy_error:
            return _block(required_gate, policy_error, evidence_refs=evidence)
        try:
            approval = _approval(approval_event)
        except (ApprovalLedgerError, ValueError, TypeError) as exc:
            return _block(required_gate, str(exc), evidence_refs=evidence)
        if approval is None:
            return _block(required_gate, "approval_event is required", evidence_refs=evidence)
        evidence = _refs(evidence, approval.approval_ref, approval.evidence_refs)
        approval_error = _approval_error(approval, work, completion, required_gate)
        if approval_error:
            return _block(required_gate, approval_error, evidence_refs=evidence)
        return ActionGateDecision(True, False, "approval gate satisfied", required_gate, approval.approval_ref, approval.reviewer_id, evidence)
    except (ActionGateError, ApprovalLedgerError, WorkLedgerError, TypeError, ValueError) as exc:
        return _block("unknown", str(exc))

def _action(value: Mapping[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(value) - ACTION_FIELDS)
    if unknown:
        raise ActionGateError(f"action request has unknown fields: {', '.join(unknown)}")
    keys = ("action_type", "operation", "project_id", "work_item_id", "completion_event_id", "required_gate")
    action = {key: _text(value.get(key)) for key in keys}
    action["action_id"] = _text(value.get("action_id") or value.get("id"))
    action["evidence_refs"] = _refs(value.get("evidence_refs"))
    return action


def _action_kind(action: Mapping[str, Any]) -> str:
    tokens = {action["action_type"], action["operation"]}
    if tokens & DESTRUCTIVE_ACTIONS:
        return "destructive"
    if tokens & SOURCE_EXPANSION_ACTIONS:
        return "source_expansion"
    if tokens & GIT_WRITE_ACTIONS:
        return "git_write"
    if tokens & COMPLETION_ACTIONS:
        return "completion"
    return ""


def _required_gate(action: Mapping[str, Any], kind: str, work: Mapping[str, Any], gate_map: Mapping[str, str]) -> str:
    floor = DEFAULT_GATES[kind]
    for key in (action["action_id"], f"{action['action_type']}:{action['operation']}", action["action_type"], action["operation"], kind):
        gate = _text(gate_map.get(key))
        if gate:
            return _higher_gate(gate, floor)
    if action["required_gate"]:
        return _higher_gate(action["required_gate"], floor)
    if kind == "completion" and work["approval_gate"]:
        return _higher_gate(work["approval_gate"], floor)
    return floor


def _work(value: Mapping[str, Any] | Any) -> dict[str, Any]:
    if value is None:
        raise ActionGateError("work_item is required")
    return {"work_item_id": _field(value, "work_item_id", "id"), "project_id": _field(value, "project_id"), "owner": _field(value, "owner", "work_owner_id"), "approval_gate": _field(value, "approval_gate", "gate"), "completion_event_id": _optional(_raw(value, "completion_event_id")), "evidence_refs": _refs(_raw(value, "evidence_refs"))}


def _completion(value: CompletionEvent | Mapping[str, Any]) -> CompletionEvent:
    if value is None:
        raise ActionGateError("completion_event is required")
    event = value if isinstance(value, CompletionEvent) else CompletionEvent.from_mapping(value)
    validate_completion_event(event)
    return event


def _approval(value: ApprovalEvent | Mapping[str, Any] | None) -> ApprovalEvent | None:
    if value is None:
        return None
    event = value if isinstance(value, ApprovalEvent) else ApprovalEvent.from_mapping(value)
    validate_approval_event(event)
    return event


def _matching_error(action: Mapping[str, Any], work: Mapping[str, Any], completion: CompletionEvent) -> str:
    if action["project_id"] and action["project_id"] != work["project_id"]: return "action project_id does not match work item"
    if action["work_item_id"] and action["work_item_id"] != work["work_item_id"]: return "action work_item_id does not match work item"
    if action["completion_event_id"] and action["completion_event_id"] != completion.completion_event_id: return "action completion_event_id does not match completion event"
    if completion.work_item_id != work["work_item_id"] or completion.project_id != work["project_id"]: return "completion event does not match work item"
    if work["completion_event_id"] and work["completion_event_id"] != completion.completion_event_id: return "work item completion_event_id does not match completion event"
    return ""


def _approval_error(approval: ApprovalEvent, work: Mapping[str, Any], completion: CompletionEvent, required_gate: str) -> str:
    if approval.decision != "approved": return "approval decision is not approved"
    if approval.work_item_id != work["work_item_id"] or approval.project_id != work["project_id"]: return "approval event does not match work item"
    if approval.completion_event_id != completion.completion_event_id: return "approval event does not match completion event"
    if approval.completed_by != completion.completed_by: return "approval completed_by does not match completion event"
    if work["owner"] and not same_actor(approval.work_owner_id, work["owner"]): return "approval work owner does not match work item"
    if not _gate_satisfies(approval.gate, required_gate): return "approval gate does not satisfy required_gate"
    if completion.approval_status == "approved":
        if completion.approval_event_id != approval.approval_event_id or completion.reviewer_id != approval.reviewer_id or completion.approval_ref != approval.approval_ref:
            return "completion approval mirror does not match approval event"
    return ""


def _gate_satisfies(actual: str, required: str) -> bool:
    if required == "G5":
        return actual == "G5"
    return actual in GATES and required in GATES and GATES.index(actual) >= GATES.index(required)


def _higher_gate(left: str, right: str) -> str:
    if left not in GATES or right not in GATES:
        return left
    return left if GATES.index(left) >= GATES.index(right) else right


def _policy_error(kind: str, git_decisions: Any, source_decisions: Any) -> str:
    if kind == "git_write" and _policy_blocks(git_decisions): return "git policy blocks action"
    if kind == "source_expansion" and _policy_blocks(source_decisions): return "source policy blocks action"
    return ""


def _policy_blocks(decisions: Any) -> bool:
    for row in _rows(decisions):
        values = {_text(row.get(key)) for key in ("status", "decision", "preflight_status", "exposure_status", "exposure")}
        if values & BLOCKING_POLICY_VALUES or row.get("allowed") is False:
            return True
    return False


def _policy_evidence(decisions: Any) -> tuple[str, ...]:
    refs = []
    for row in _rows(decisions):
        refs.extend(_refs(row.get("evidence_refs"), row.get("policy_ref"), row.get("decision_ref"), row.get("approval_ref")))
    return tuple(refs)


def _rows(value: Any) -> tuple[Mapping[str, Any], ...]:
    if not value:
        return ()
    if isinstance(value, Mapping):
        return (value,)
    return tuple(row for row in value if isinstance(row, Mapping))


def _block(required_gate: str, reason: str, *, evidence_refs: Iterable[str] = ()) -> ActionGateDecision:
    return ActionGateDecision(False, True, reason, required_gate, None, None, _refs(evidence_refs))


def _field(value: Mapping[str, Any] | Any, key: str, *aliases: str) -> str:
    return _text(_raw(value, key, *aliases))


def _raw(value: Mapping[str, Any] | Any, key: str, *aliases: str) -> Any:
    for name in (key, *aliases):
        if isinstance(value, Mapping):
            if name in value: return value.get(name)
        elif hasattr(value, name):
            return getattr(value, name)
    return None


def _optional(value: Any) -> str | None:
    text = _text(value)
    return text or None


def _text(value: Any) -> str:
    return str(value or "").strip()


def _refs(*groups: Any) -> tuple[str, ...]:
    refs: list[str] = []
    for group in groups:
        if group is None:
            continue
        items = (group,) if isinstance(group, str) else tuple(group)
        for item in items:
            text = _text(item)
            if text and text not in refs:
                refs.append(text)
    return tuple(refs)
