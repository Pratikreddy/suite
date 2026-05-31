"""Thin Switchboard adapter for reference-only context packets."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from suite.walls.context_assembler.assembler import assemble_context_packet


def build_context_packet_from_evidence(
    *,
    project_id: str,
    active_work_item: Mapping[str, Any],
    bric_id: str,
    source_policy_decisions: Iterable[Mapping[str, Any]],
    approval_records: Iterable[Mapping[str, Any]] = (),
    complaint_pattern_summaries: Iterable[Mapping[str, Any]] = (),
    mistake_guardrail_refs: Iterable[str] = (),
    budget_tier: str = "standard",
) -> dict[str, Any]:
    return assemble_context_packet(
        project_id=project_id,
        active_work_item=active_work_item,
        bric_id=bric_id,
        source_policy_decisions=source_policy_decisions,
        approval_records=approval_records,
        complaint_pattern_summaries=complaint_pattern_summaries,
        mistake_guardrail_refs=mistake_guardrail_refs,
        budget_tier=budget_tier,
    )
