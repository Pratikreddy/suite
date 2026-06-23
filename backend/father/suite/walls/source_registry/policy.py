"""Pure source eligibility policy for Suite prompt and ingestion lanes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from suite.walls.approval_ledger.ledger import ApprovalEvent, ApprovalLedgerError, validate_approval_event
from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError, validate_source_record


REQUESTED_USES = frozenset({"default_context", "summary", "raw_review", "migration", "public_projection"})
PUBLIC_PROMPT_PRIVACY = frozenset({"public", "internal"})
PRIVATE_PRIVACY = frozenset({"private", "private_default", "restricted", "blocked"})
READY_PROMPT_POLICIES = frozenset({"default_context", "summary_only"})


@dataclass(frozen=True)
class SourcePolicyDecision:
    allowed: bool
    denied_reason: str | None
    required_gate: str | None
    source_refs: tuple[str, ...]
    lineage_refs: tuple[str, ...]
    redaction_mode: str
    why_included: tuple[str, ...]

    def to_mapping(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "denied_reason": self.denied_reason,
            "required_gate": self.required_gate,
            "source_refs": list(self.source_refs),
            "lineage_refs": list(self.lineage_refs),
            "redaction_mode": self.redaction_mode,
            "why_included": list(self.why_included),
        }


def decide_source_policy(
    records: Sequence[SourceRecord],
    *,
    approval_refs: Sequence[str | Mapping[str, Any]] = (),
    project_id: str,
    requested_use: str,
) -> SourcePolicyDecision:
    """Decide whether supplied source records may be used for one requested purpose."""
    if requested_use not in REQUESTED_USES:
        raise SourceRegistryError(f"invalid requested_use: {requested_use}")
    if not project_id.strip():
        raise SourceRegistryError("project_id is required")

    checked = tuple(records)
    if not checked:
        return _denied("no_sources", None, (), (), "none")

    for record in checked:
        validate_source_record(record)
    lineage_refs = _unique(ref for record in checked for ref in record.lineage_refs)
    source_refs = tuple(record.source_record_id for record in checked)
    unique_source_refs = _unique(source_refs)
    if len(unique_source_refs) != len(source_refs):
        return _denied("duplicate_source_refs", None, unique_source_refs, lineage_refs, "none")
    source_refs = unique_source_refs

    mismatched = [record.source_record_id for record in checked if record.project_id != project_id]
    if mismatched:
        return _denied("project_mismatch", None, source_refs, lineage_refs, "none")

    gate = _required_gate(checked, requested_use)
    if gate == "G5" and not _has_g5_ceo_approval(approval_refs):
        return _denied("ceo_gate_required", "G5", source_refs, lineage_refs, _redaction_mode(checked, requested_use))

    reason = _denied_reason_after_gate(checked, requested_use)
    if reason:
        return _denied(reason, gate, source_refs, lineage_refs, _redaction_mode(checked, requested_use))

    why = tuple(_why_included(record, requested_use) for record in checked)
    if not source_refs or len(why) != len(source_refs) or any(not item for item in why):
        return _denied("missing_allowed_snippet_refs", gate, source_refs, lineage_refs, _redaction_mode(checked, requested_use))
    return SourcePolicyDecision(
        allowed=True,
        denied_reason=None,
        required_gate=gate,
        source_refs=source_refs,
        lineage_refs=lineage_refs,
        redaction_mode=_redaction_mode(checked, requested_use),
        why_included=why,
    )


def _required_gate(records: Sequence[SourceRecord], requested_use: str) -> str | None:
    if requested_use == "raw_review":
        return "G5"
    for record in records:
        if record.privacy in PRIVATE_PRIVACY:
            return "G5"
        if record.prompt_use_policy in {"manual_review", "private_no_prompt", "blocked"}:
            return "G5"
        if record.manual_review_required or record.sync_status in {"manual", "partial", "blocked"}:
            return "G5"
        if record.exposure in {"private_default", "blocked_public"}:
            return "G5"
    return None


def _denied_reason_after_gate(records: Sequence[SourceRecord], requested_use: str) -> str | None:
    if requested_use == "public_projection":
        for record in records:
            if record.privacy != "public" or record.exposure != "public_allowed":
                return "public_projection_requires_public_source"
            if record.prompt_use_policy not in READY_PROMPT_POLICIES:
                return "prompt_use_policy_denied"
        return None

    if requested_use == "default_context":
        for record in records:
            if _is_private_or_review(record):
                return "default_context_requires_ready_public_or_internal_source"
            if record.prompt_use_policy not in READY_PROMPT_POLICIES:
                return "prompt_use_policy_denied"
        return None

    if requested_use == "summary":
        for record in records:
            if record.prompt_use_policy == "blocked" or record.sync_status == "blocked":
                return "blocked_source"
            if record.prompt_use_policy == "private_no_prompt" and not record.summary_ref:
                return "summary_ref_required"
        return None

    if requested_use in {"raw_review", "migration"}:
        for record in records:
            if record.prompt_use_policy == "blocked" and requested_use != "migration":
                return "blocked_source"
            if requested_use == "raw_review" and not (record.raw_storage_ref or record.uri):
                return "raw_ref_required"
        return None
    return "invalid_requested_use"


def _is_private_or_review(record: SourceRecord) -> bool:
    return (
        record.privacy not in PUBLIC_PROMPT_PRIVACY
        or record.manual_review_required
        or record.sync_status != "ready"
        or record.exposure in {"private_default", "blocked_public"}
    )


def _has_g5_ceo_approval(approval_refs: Sequence[str | Mapping[str, Any]]) -> bool:
    for ref in approval_refs:
        if not isinstance(ref, Mapping):
            continue
        try:
            event = ApprovalEvent.from_mapping(ref)
            validate_approval_event(event)
            if event.decision == "approved" and event.gate == "G5" and event.ceo_gate and event.reviewer_role == "ceo":
                return True
        except ApprovalLedgerError:
            continue
    return False


def _redaction_mode(records: Sequence[SourceRecord], requested_use: str) -> str:
    if requested_use == "raw_review":
        return "raw_ref_only"
    if requested_use == "public_projection":
        return "public_only"
    if any(record.privacy in PRIVATE_PRIVACY or record.prompt_use_policy == "private_no_prompt" for record in records):
        return "summary_ref_only"
    if any(record.prompt_use_policy == "summary_only" for record in records):
        return "summary_only"
    return "standard"


def _why_included(record: SourceRecord, requested_use: str) -> str:
    return f"{record.source_record_id}: eligible for {requested_use} by source registry policy"


def _denied(
    reason: str,
    gate: str | None,
    source_refs: Sequence[str],
    lineage_refs: Sequence[str],
    redaction_mode: str,
) -> SourcePolicyDecision:
    return SourcePolicyDecision(
        allowed=False,
        denied_reason=reason,
        required_gate=gate,
        source_refs=tuple(source_refs),
        lineage_refs=tuple(lineage_refs),
        redaction_mode=redaction_mode,
        why_included=(),
    )


def _unique(items: Sequence[str] | Any) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in items:
        text = str(item).strip()
        if text:
            seen.setdefault(text, None)
    return tuple(seen)
