"""Redacted Palimpsest retrieval eligibility adapter for P3-B06."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from suite.walls.source_registry.policy import SourcePolicyDecision
from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError, validate_source_record


GENERATOR = {"name": "palimpsest_rag_policy", "version": "1", "bric_id": "P3-B06"}
RETRIEVAL_REDACTION_MODES = frozenset({"standard", "summary_only", "summary_ref_only", "public_only"})


def build_retrieval_eligibility_rows(
    records: Sequence[SourceRecord],
    decisions: Sequence[SourcePolicyDecision | Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Convert supplied source records and policy decisions into git-safe retrieval rows."""
    indexed_decisions = _index_decisions(decisions)
    rows = [_row_for(record, indexed_decisions.get(record.source_record_id)) for record in records]
    seen: set[str] = set()
    for row in rows:
        source_record_id = row["source_record_id"]
        if source_record_id in seen:
            raise SourceRegistryError(f"duplicate source_record_id: {source_record_id}")
        seen.add(source_record_id)
    return sorted(rows, key=lambda row: row["source_record_id"])


def build_retrieval_manifest(
    records: Sequence[SourceRecord],
    decisions: Sequence[SourcePolicyDecision | Mapping[str, Any]],
    *,
    manifest_id: str = "manifest:p3-b06:retrieval-eligibility",
) -> dict[str, Any]:
    """Return a small manifest plus redacted row list; never emits raw source content."""
    rows = build_retrieval_eligibility_rows(records, decisions)
    eligible_count = sum(1 for row in rows if row["eligible"])
    return {
        "manifest_id": manifest_id,
        "generator": dict(GENERATOR),
        "row_count": len(rows),
        "eligible_count": eligible_count,
        "blocked_count": len(rows) - eligible_count,
        "source_refs": _unique(ref for row in rows for ref in row["source_refs"]),
        "lineage_refs": _unique(ref for row in rows for ref in row["lineage_refs"]),
        "rows": rows,
    }


def _row_for(record: SourceRecord, decision: SourcePolicyDecision | None) -> dict[str, Any]:
    validate_source_record(record)
    blocked_reason = _blocked_reason(record, decision)
    redaction_mode = decision.redaction_mode if decision else "none"
    source_refs = _unique((record.source_record_id, *(decision.source_refs if decision else ())))
    lineage_refs = _unique((*record.lineage_refs, *(decision.lineage_refs if decision else ())))
    return {
        "retrieval_eligibility_id": f"retrieval_{record.source_record_id}",
        "source_record_id": record.source_record_id,
        "source_refs": list(source_refs),
        "lineage_refs": list(lineage_refs),
        "summary_ref": record.summary_ref,
        "eligible": blocked_reason is None,
        "blocked_reason": blocked_reason,
        "redaction_mode": redaction_mode,
        "policy_decision": {
            "allowed": bool(decision.allowed) if decision else False,
            "denied_reason": decision.denied_reason if decision else "missing_policy_decision",
            "required_gate": decision.required_gate if decision else None,
        },
        "generator": dict(GENERATOR),
    }


def _blocked_reason(record: SourceRecord, decision: SourcePolicyDecision | None) -> str | None:
    if decision is None:
        return "missing_policy_decision"
    if record.source_record_id not in decision.source_refs:
        return "policy_source_ref_mismatch"
    if not decision.allowed:
        return decision.denied_reason or "policy_denied"
    if decision.redaction_mode not in RETRIEVAL_REDACTION_MODES:
        return "redaction_mode_not_retrieval_safe"
    if not record.summary_ref:
        return "summary_ref_required"
    return None


def _index_decisions(
    decisions: Sequence[SourcePolicyDecision | Mapping[str, Any]],
) -> dict[str, SourcePolicyDecision]:
    indexed: dict[str, SourcePolicyDecision] = {}
    for decision in (_decision_from(value) for value in decisions):
        for source_ref in decision.source_refs:
            if source_ref in indexed:
                raise SourceRegistryError(f"duplicate policy decision for source_ref: {source_ref}")
            indexed[source_ref] = decision
    return indexed


def _decision_from(value: SourcePolicyDecision | Mapping[str, Any]) -> SourcePolicyDecision:
    if isinstance(value, SourcePolicyDecision):
        return value
    return SourcePolicyDecision(
        allowed=bool(value.get("allowed", False)),
        denied_reason=_optional_text(value.get("denied_reason")),
        required_gate=_optional_text(value.get("required_gate")),
        source_refs=tuple(str(item) for item in value.get("source_refs", ()) or ()),
        lineage_refs=tuple(str(item) for item in value.get("lineage_refs", ()) or ()),
        redaction_mode=str(value.get("redaction_mode") or "none"),
        why_included=tuple(str(item) for item in value.get("why_included", ()) or ()),
    )


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _unique(items: Any) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        text = str(item).strip()
        if text:
            seen.setdefault(text, None)
    return list(seen)
