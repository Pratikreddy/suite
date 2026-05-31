"""Thin Switchboard adapter for Suite approval action gates."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from suite.walls.approval_ledger.action_gates import ActionGateDecision, decide_action_gate


def decide_switchboard_action(
    *,
    action_request: Mapping[str, Any],
    work_item: Mapping[str, Any],
    completion_event: Mapping[str, Any],
    approval_event: Mapping[str, Any] | None,
    gate_requirement_map: Mapping[str, str] | None = None,
    git_policy_decisions: Iterable[Mapping[str, Any]] | Mapping[str, Any] = (),
    source_policy_decisions: Iterable[Mapping[str, Any]] | Mapping[str, Any] = (),
) -> ActionGateDecision:
    return decide_action_gate(
        action_request=action_request,
        work_item=work_item,
        completion_event=completion_event,
        approval_event=approval_event,
        gate_requirement_map=gate_requirement_map,
        git_policy_decisions=git_policy_decisions,
        source_policy_decisions=source_policy_decisions,
    )
