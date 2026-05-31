"""Human gate checks between Git Gateway lanes.

Pure validation only: no git, gh, subprocess, network, scheduler, or file IO.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from suite.walls.git_gateway.transactions import (
    OPERATIONS_BY_LANE,
    WRITE_OPERATIONS,
    GitTransaction,
    GitTransactionError,
    validate_git_transaction,
)


GATE_STATUSES = frozenset({"not_requested", "approved", "pending", "blocked"})
EXPOSURE_STATUSES = frozenset({"unknown", "clean", "findings", "blocked"})
READ_ONLY_OPERATIONS = frozenset({"inspect_repo", "account_preflight"})
WRITE_LANES = frozenset({"commit", "archive"})
HUMAN_GATED_TRANSITIONS = frozenset({("sync", "commit"), ("commit", "sync")})
GATE_FIELDS = frozenset({"gate_id", "status", "from_lane", "to_lane", "operation", "explicit", "approval_ref", "override_name", "evidence_refs", "created_at"})


@dataclass(frozen=True)
class HumanGateRecord:
    gate_id: str
    status: str
    from_lane: str
    to_lane: str
    operation: str
    explicit: bool
    approval_ref: str | None = None
    override_name: str | None = None
    evidence_refs: tuple[str, ...] = ()
    created_at: str = ""

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "HumanGateRecord":
        unknown = sorted(set(data) - GATE_FIELDS)
        if unknown:
            raise ValueError(f"human gate has unknown fields: {', '.join(unknown)}")
        explicit = data.get("explicit", False)
        if not isinstance(explicit, bool):
            raise ValueError("human gate explicit must be boolean")
        return cls(
            gate_id=str(data.get("gate_id", "")),
            status=str(data.get("status", "")),
            from_lane=str(data.get("from_lane", "")),
            to_lane=str(data.get("to_lane", "")),
            operation=str(data.get("operation", "")),
            explicit=explicit,
            approval_ref=_optional(data.get("approval_ref")),
            override_name=_optional(data.get("override_name")),
            evidence_refs=_texts(data.get("evidence_refs")),
            created_at=str(data.get("created_at", "")),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "status": self.status,
            "from_lane": self.from_lane,
            "to_lane": self.to_lane,
            "operation": self.operation,
            "explicit": self.explicit,
            "approval_ref": self.approval_ref,
            "override_name": self.override_name,
            "evidence_refs": list(self.evidence_refs),
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class LaneTransitionDecision:
    status: str
    reason: str
    evidence_refs: tuple[str, ...]

    def to_mapping(self) -> dict[str, Any]:
        return {"status": self.status, "reason": self.reason, "evidence_refs": list(self.evidence_refs)}


def validate_lane_transition(
    *,
    previous_transaction: GitTransaction | Mapping[str, Any],
    requested_lane: str,
    requested_operation: str,
    human_gate: HumanGateRecord | Mapping[str, Any] | None = None,
    source_exposure_status: str = "unknown",
    evidence_refs: Iterable[str] = (),
) -> LaneTransitionDecision:
    previous, base_evidence = _previous(previous_transaction, evidence_refs)
    if previous is None:
        return LaneTransitionDecision("blocked", "previous git transaction is invalid", base_evidence)
    requested_lane = str(requested_lane)
    requested_operation = str(requested_operation)
    if requested_lane not in OPERATIONS_BY_LANE or requested_operation not in OPERATIONS_BY_LANE[requested_lane]:
        return LaneTransitionDecision("blocked", "requested lane or operation is invalid", base_evidence)
    if source_exposure_status not in EXPOSURE_STATUSES:
        return LaneTransitionDecision("blocked", "source exposure status is invalid", base_evidence)

    gate, gate_error = _gate(human_gate)
    evidence = _evidence(base_evidence, previous.result_refs, (gate.approval_ref if gate else None), gate.evidence_refs if gate else ())
    if gate_error:
        return LaneTransitionDecision("blocked", gate_error, evidence)
    if previous.lane == "sync" and _has_write_shaped_metadata(previous.metadata):
        return LaneTransitionDecision("blocked", "sync lane metadata must not carry write-shaped commands", evidence)
    if _same_lane_read_only(previous, requested_lane, requested_operation):
        return LaneTransitionDecision("allowed", "same-lane read-only inspection allowed", evidence)
    if _blocked_exposure_write(source_exposure_status, requested_lane, requested_operation):
        if not (gate and gate.status == "approved" and gate.explicit and gate.approval_ref and gate.override_name):
            return LaneTransitionDecision("blocked", "blocked exposure requires explicit named override before write transition", evidence)
    if (previous.lane, requested_lane) in HUMAN_GATED_TRANSITIONS:
        return _decision_from_gate(previous, requested_lane, requested_operation, gate, evidence)
    return LaneTransitionDecision("allowed", "lane transition does not require this human gate", evidence)


def _decision_from_gate(
    previous: GitTransaction,
    requested_lane: str,
    requested_operation: str,
    gate: HumanGateRecord | None,
    evidence: tuple[str, ...],
) -> LaneTransitionDecision:
    if gate is None:
        return LaneTransitionDecision("requires_human_gate", "cross-lane sync/commit transition requires explicit human gate", evidence)
    if gate.status == "blocked":
        return LaneTransitionDecision("blocked", "human gate is blocked", evidence)
    if gate.status != "approved":
        return LaneTransitionDecision("requires_human_gate", "human gate is not approved", evidence)
    if not gate.explicit or not gate.approval_ref:
        return LaneTransitionDecision("requires_human_gate", "human gate must be explicit and carry approval_ref", evidence)
    if (gate.from_lane, gate.to_lane, gate.operation) != (previous.lane, requested_lane, requested_operation):
        return LaneTransitionDecision("requires_human_gate", "human gate does not match requested lane transition", evidence)
    return LaneTransitionDecision("allowed", "explicit human gate allows lane transition", evidence)


def _previous(value: GitTransaction | Mapping[str, Any], evidence_refs: Iterable[str]) -> tuple[GitTransaction | None, tuple[str, ...]]:
    base = _evidence(evidence_refs)
    try:
        previous = value if isinstance(value, GitTransaction) else GitTransaction.from_mapping(value)
        validate_git_transaction(previous)
    except (GitTransactionError, ValueError, TypeError):
        return None, base
    return previous, _evidence(base, previous.approval_ref, f"git_txn:{previous.git_transaction_id}")


def _gate(value: HumanGateRecord | Mapping[str, Any] | None) -> tuple[HumanGateRecord | None, str]:
    if value is None:
        return None, ""
    try:
        gate = value if isinstance(value, HumanGateRecord) else HumanGateRecord.from_mapping(value)
    except (ValueError, TypeError) as exc:
        return None, str(exc)
    required = (gate.gate_id, gate.status, gate.from_lane, gate.to_lane, gate.operation)
    if any(not item.strip() for item in required):
        return gate, "human gate missing required fields"
    if gate.status not in GATE_STATUSES:
        return gate, "human gate status is invalid"
    return gate, ""


def _same_lane_read_only(previous: GitTransaction, requested_lane: str, requested_operation: str) -> bool:
    return previous.lane == requested_lane and requested_operation in READ_ONLY_OPERATIONS


def _blocked_exposure_write(source_exposure_status: str, requested_lane: str, requested_operation: str) -> bool:
    return source_exposure_status == "blocked" and (requested_lane in WRITE_LANES or requested_operation in WRITE_OPERATIONS)


def _has_write_shaped_metadata(metadata: Mapping[str, Any]) -> bool:
    blocked_keys = {"would_push", "commit_performed", "git_command", "gh_command"}
    blocked_prefixes = ("commit:", "push:", "pr:")
    for key, value in metadata.items():
        if str(key) in blocked_keys:
            return True
        if isinstance(value, str) and value.startswith(blocked_prefixes):
            return True
    return False


def _evidence(*groups: Any) -> tuple[str, ...]:
    refs: list[str] = []
    for group in groups:
        if group is None:
            continue
        if isinstance(group, str):
            items = (group,)
        else:
            try:
                items = tuple(group)
            except TypeError:
                items = (str(group),)
        for item in items:
            text = str(item).strip()
            if text and text not in refs:
                refs.append(text)
    return tuple(refs)


def _texts(value: Any) -> tuple[str, ...]:
    return _evidence(value or ())


def _optional(value: Any) -> str | None:
    return None if value is None else (str(value).strip() or None)
