"""Reference-only context packet assembler for Suite Phase 4."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping

from suite.walls.approval_ledger.ledger import ApprovalEvent, ApprovalLedgerError, validate_approval_event


SCHEMA_VERSION = "suite-context-packet-v1"
PRIVATE_PRIVACY = frozenset({"private", "private_default", "restricted"})
BLOCKED_VALUES = frozenset({"blocked", "rejected", "deny", "denied"})
RAW_KEYS = frozenset({"raw_text", "text", "body", "content", "transcript", "raw_transcript", "prompt", "messages"})
BUDGET_LIMITS = {"tiny": (2, 1), "compact": (3, 2), "standard": (6, 4), "expanded": (12, 8)}


class ContextAssemblerError(ValueError): pass


def assemble_context_packet(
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
    project = _required(project_id, "project_id")
    bric = _required(bric_id, "bric_id")
    approvals = _approval_refs(approval_records)
    max_sources, max_patterns = BUDGET_LIMITS.get(str(budget_tier), BUDGET_LIMITS["compact"])
    included, omitted = _select_sources(source_policy_decisions, project, approvals, max_sources)
    packet = {
        "schema_version": SCHEMA_VERSION,
        "project_id": project,
        "bric_id": bric,
        "active_work_item": _work_item(active_work_item),
        "budget_tier": str(budget_tier),
        "durable_truth": False,
        "privacy": {"mode": "reference_only_redacted", "raw_text_included": False, "palimpsest_raw_reads": False},
        "source_refs": included,
        "omitted_sources": omitted,
        "approval_refs": list(approvals),
        "complaint_patterns": _complaint_patterns(complaint_pattern_summaries, max_patterns),
        "mistake_guardrail_refs": _refs(mistake_guardrail_refs),
    }
    packet["generated"] = {"generator": "suite.walls.context_assembler.assembler", "input_fingerprint": _fingerprint(packet), "deterministic": True, "not_durable_truth": True}
    return packet


def _select_sources(
    decisions: Iterable[Mapping[str, Any]],
    project_id: str,
    approval_refs: tuple[str, ...],
    max_sources: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    approved = {ref.removeprefix("source:") for ref in approval_refs} | set(approval_refs)
    included: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    for decision in sorted((dict(item) for item in decisions), key=_source_sort_key):
        source_refs = _source_refs(decision)
        privacy = str(decision.get("privacy") or "unknown").strip()
        policy_ref = str(decision.get("policy_ref") or decision.get("source_policy_ref") or decision.get("decision_ref") or "").strip()
        summary_ref = _summary_ref(decision)
        lineage_refs = _refs(decision.get("lineage_refs", ()))
        for index, source_ref in enumerate(source_refs):
            reason = _omit_reason(decision, project_id, source_ref, privacy, approved)
            if reason:
                omitted.append(_clean({"source_ref": source_ref, "reason": reason, "privacy": privacy, "policy_ref": policy_ref}))
                continue
            if len(included) >= max_sources:
                omitted.append(_clean({"source_ref": source_ref, "reason": "budget_limit", "privacy": privacy, "policy_ref": policy_ref}))
                continue
            redaction = _redaction_mode(decision, privacy)
            if not (summary_ref or policy_ref or lineage_refs):
                omitted.append(_clean({"source_ref": source_ref, "reason": "source_evidence_ref_required", "privacy": privacy}))
                continue
            included.append(
                _clean(
                    {
                        "source_ref": source_ref,
                        "summary_ref": summary_ref,
                        "policy_ref": policy_ref,
                        "why_included": _why(decision, privacy, source_ref, index),
                        "privacy": privacy,
                        "redaction_mode": redaction,
                        "lineage_refs": lineage_refs,
                    }
                )
            )
    return included, omitted


def _omit_reason(decision: Mapping[str, Any], project_id: str, source_ref: str, privacy: str, approved: set[str]) -> str:
    if decision.get("allowed") is False:
        return str(decision.get("denied_reason") or "source_policy_denied").strip()
    source_project = str(decision.get("project_id") or project_id).strip()
    if source_project != project_id:
        return "project_mismatch"
    values = {str(decision.get(key) or "").strip() for key in ("decision", "status", "sync_status", "prompt_use_policy", "exposure")}
    if privacy == "blocked" or values & BLOCKED_VALUES or "blocked_public" in values:
        return "blocked_source"
    source_id = source_ref.removeprefix("source:")
    approval_ref = str(decision.get("approval_ref") or "").strip()
    explicit = bool(decision.get("context_allowed") or decision.get("approved_for_context"))
    if privacy in PRIVATE_PRIVACY and not (explicit and (approval_ref in approved or source_id in approved or source_ref in approved)):
        return "private_requires_explicit_approval"
    if str(decision.get("raw_storage_ref") or "").startswith("palimpsest:raw"):
        return "palimpsest_raw_read_blocked"
    return ""


def _work_item(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "work_item_id": str(item.get("work_item_id") or item.get("id") or "").strip(),
        "status": str(item.get("status") or "").strip(),
        "intent": str(item.get("intent") or item.get("task") or "").strip(),
        "approval_gate": str(item.get("approval_gate") or "").strip(),
        "source_record_id": str(item.get("source_record_id") or "").strip(),
        "evidence_refs": _refs(item.get("evidence_refs", ())),
    }


def _complaint_patterns(patterns: Iterable[Mapping[str, Any]], limit: int) -> list[dict[str, Any]]:
    rows = []
    for pattern in sorted((dict(item) for item in patterns), key=lambda item: str(item.get("pattern_id") or item.get("ref") or "")):
        rows.append(
            _clean(
                {
                    "pattern_id": str(pattern.get("pattern_id") or pattern.get("ref") or "").strip(),
                    "summary_ref": str(pattern.get("summary_ref") or "").strip(),
                    "count": pattern.get("count", 0),
                    "why_included": str(pattern.get("why_included") or "complaint pattern summary supplied").strip(),
                }
            )
        )
        if len(rows) >= limit:
            break
    return rows


def _approval_refs(records: Iterable[Mapping[str, Any]]) -> tuple[str, ...]:
    refs = []
    for record in records:
        try:
            event = ApprovalEvent.from_mapping(record)
            validate_approval_event(event)
        except (ApprovalLedgerError, TypeError, ValueError):
            continue
        if event.decision == "approved":
            refs.extend(_refs((event.approval_ref,)))
    return tuple(sorted(dict.fromkeys(refs)))


def _source_refs(decision: Mapping[str, Any]) -> tuple[str, ...]:
    if "source_refs" in decision:
        refs = tuple(_refs(decision.get("source_refs", ())))
        if not refs:
            raise ContextAssemblerError("source policy decision missing source_refs")
        return refs
    return (_source_ref(decision),)


def _source_ref(decision: Mapping[str, Any]) -> str:
    value = str(decision.get("source_ref") or decision.get("source_record_id") or decision.get("id") or "").strip()
    if not value:
        raise ContextAssemblerError("source policy decision missing source_ref")
    return value if value.startswith("source:") else f"source:{value}"


def _source_sort_key(decision: Mapping[str, Any]) -> tuple[str, str]:
    refs = _refs(decision.get("source_refs", ()))
    source_ref = refs[0] if refs else str(decision.get("source_ref") or decision.get("source_record_id") or decision.get("id") or "")
    return (str(decision.get("project_id") or ""), source_ref)


def _summary_ref(decision: Mapping[str, Any]) -> str:
    for key in ("summary_ref", "policy_summary_ref", "redacted_summary_ref"):
        value = str(decision.get(key) or "").strip()
        if value:
            return value
    return ""


def _redaction_mode(decision: Mapping[str, Any], privacy: str) -> str:
    supplied = str(decision.get("redaction_mode") or "").strip()
    if supplied and "source_refs" in decision:
        return supplied
    if str(decision.get("prompt_use_policy") or "") == "summary_only":
        return "summary_ref_only"
    return "redacted_summary_only" if privacy in PRIVATE_PRIVACY else "reference_only"


def _why(decision: Mapping[str, Any], privacy: str, source_ref: str, index: int) -> str:
    supplied = decision.get("why_included")
    if isinstance(supplied, str):
        supplied = supplied.strip()
    else:
        reasons = _refs(supplied or ())
        for reason in reasons:
            if source_ref and reason.startswith(f"{source_ref}:"):
                return reason
        supplied = reasons[index] if index < len(reasons) else (reasons[0] if reasons else "")
    supplied = str(supplied or decision.get("reason") or "").strip()
    if supplied:
        return supplied
    return "approved redacted summary reference" if privacy in PRIVATE_PRIVACY else "default context source reference"


def _refs(value: Any) -> list[str]:
    if value is None:
        return []
    items = (value,) if isinstance(value, str) else tuple(value)
    return list(dict.fromkeys(str(item).strip() for item in items if str(item).strip()))


def _required(value: str, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ContextAssemblerError(f"{name} is required")
    return text


def _clean(row: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key not in RAW_KEYS and value not in ("", [], None)}


def _fingerprint(packet: Mapping[str, Any]) -> str:
    payload = json.dumps(packet, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
