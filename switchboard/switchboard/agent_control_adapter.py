"""Evidence-only agent control state for Switchboard."""

from __future__ import annotations

import hashlib
from typing import Any, Iterable, Mapping


ROLES = frozenset({"manager", "builder", "reviewer", "tester", "observer"})
BASE_BLOCKED = (
    ("spawn_agent", "state_is_not_command_authority"),
    ("run_browser", "state_is_not_browser_harness"),
    ("run_chrome", "state_is_not_browser_harness"),
    ("schedule_background_work", "state_is_not_scheduler"),
    ("run_background_daemon", "state_is_not_scheduler"),
    ("self_promote_scope", "assigned_role_is_fixed_by_manager"),
    ("reuse_polluted_agent", "fresh_agent_required_for_new_work"),
)
ROLE_ACTIONS = {
    "manager": ("assign", "record_status", "request_review"),
    "builder": ("edit_assigned_files", "run_local_tests"),
    "reviewer": ("inspect_diff", "approve_or_block"),
    "tester": ("run_tests", "report_evidence"),
    "observer": ("read_state",),
}


def build_agent_control_state(
    *,
    work_item: Mapping[str, Any],
    bric_record: Mapping[str, Any],
    approval_state: Mapping[str, Any],
    assigned_role: str,
    context_packet_ref: str,
    ledger_refs: Iterable[str],
    last_evidence_ref: str,
    human_gate_state: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    role = str(assigned_role or "").strip()
    if role not in ROLES:
        role = "observer"
    blocked = list(BASE_BLOCKED)
    if approval_state.get("allowed") is not True:
        blocked.append(("write_or_complete", "approval_gate_not_satisfied"))
    if (human_gate_state or {}).get("required") is True and (human_gate_state or {}).get("satisfied") is not True:
        blocked.append(("human_gated_action", "human_gate_required"))
    state = {
        "schema_version": "suite-agent-control-state-v1",
        "project_id": _field(work_item, "project_id") or _field(bric_record, "project_id"),
        "work_item_id": _field(work_item, "work_item_id", "id"),
        "bric_id": _field(bric_record, "id", "brick_id"),
        "assigned_role": role,
        "allowed_actions": list(ROLE_ACTIONS[role]),
        "blocked_actions": [{"action": action, "reason": reason} for action, reason in blocked],
        "requires_human_gate": any(reason == "human_gate_required" for _, reason in blocked),
        "context_packet_ref": _text(context_packet_ref),
        "ledger_refs": _unique(ledger_refs),
        "last_evidence_ref": _text(last_evidence_ref),
        "execution_enabled": False,
    }
    state["state_ref"] = "agent-control:" + _fingerprint(state)
    _validate_state(state)
    return state


def _validate_state(state: Mapping[str, Any]) -> None:
    required = ("project_id", "work_item_id", "bric_id", "context_packet_ref", "last_evidence_ref")
    missing = [key for key in required if not _text(state.get(key))]
    if missing:
        raise ValueError(f"agent control state missing: {', '.join(missing)}")
    if state.get("execution_enabled") is not False:
        raise ValueError("agent control state cannot execute actions")
    if not state.get("blocked_actions"):
        raise ValueError("blocked_actions must be explicit")
    if not state.get("ledger_refs"): raise ValueError("ledger_refs required")
    if not _text(state.get("state_ref")).startswith("agent-control:"):
        raise ValueError("state_ref required")


def _field(data: Mapping[str, Any], key: str, *aliases: str) -> str:
    for name in (key, *aliases):
        value = data.get(name)
        if _text(value):
            return _text(value)
    return ""


def _text(value: Any) -> str:
    return str(value or "").strip()


def _unique(values: Iterable[Any]) -> list[str]:
    refs: list[str] = []
    for value in values:
        text = _text(value)
        if text and text not in refs:
            refs.append(text)
    return refs


def _fingerprint(state: Mapping[str, Any]) -> str:
    basis = "|".join(
        [
            str(state["project_id"]),
            str(state["work_item_id"]),
            str(state["bric_id"]),
            str(state["assigned_role"]),
            str(state["context_packet_ref"]),
            ",".join(state["ledger_refs"]),
            str(state["last_evidence_ref"]),
        ]
    )
    return hashlib.sha256(basis.encode()).hexdigest()[:16]
