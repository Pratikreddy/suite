"""Git Gateway transaction contract for Suite Phase 2.

This module validates transaction intent only. It does not run git commands.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


LANES = frozenset({"sync", "commit", "archive", "account"})
OPERATIONS_BY_LANE = {
    "sync": frozenset({"inspect_repo", "pull_bundle", "sync_sources"}),
    "commit": frozenset({"prepare_commit", "commit", "push"}),
    "archive": frozenset({"prepare_archive", "archive"}),
    "account": frozenset({"account_preflight"}),
}
WRITE_OPERATIONS = frozenset({"commit", "push", "archive"})
PREFLIGHT_STATUSES = frozenset({"pending", "passed", "failed", "blocked"})
EXPOSURE_STATUSES = frozenset({"unknown", "clean", "findings", "blocked"})
TRANSACTION_FIELDS = frozenset(
    {
        "git_transaction_id",
        "project_id",
        "repo",
        "account_id",
        "lane",
        "operation",
        "input_artifact_refs",
        "preflight_status",
        "exposure_status",
        "approval_ref",
        "result_refs",
        "rollback_plan",
        "created_at",
        "metadata",
    }
)


class GitTransactionError(ValueError):
    """Raised when a Git Gateway transaction violates the contract."""


@dataclass(frozen=True)
class GitTransaction:
    git_transaction_id: str
    project_id: str
    repo: str
    account_id: str
    lane: str
    operation: str
    input_artifact_refs: tuple[str, ...]
    preflight_status: str
    exposure_status: str
    approval_ref: str
    result_refs: tuple[str, ...] = field(default_factory=tuple)
    rollback_plan: str | None = None
    created_at: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "GitTransaction":
        unknown = sorted(set(data) - TRANSACTION_FIELDS)
        if unknown:
            raise GitTransactionError(f"git transaction has unknown fields: {', '.join(unknown)}")
        metadata = data.get("metadata", {})
        return cls(
            git_transaction_id=str(data.get("git_transaction_id", "")),
            project_id=str(data.get("project_id", "")),
            repo=str(data.get("repo", "")),
            account_id=str(data.get("account_id", "")),
            lane=str(data.get("lane", "")),
            operation=str(data.get("operation", "")),
            input_artifact_refs=tuple(str(item) for item in data.get("input_artifact_refs", ()) or ()),
            preflight_status=str(data.get("preflight_status", "")),
            exposure_status=str(data.get("exposure_status", "")),
            approval_ref=str(data.get("approval_ref", "")),
            result_refs=tuple(str(item) for item in data.get("result_refs", ()) or ()),
            rollback_plan=_optional_str(data.get("rollback_plan")),
            created_at=str(data.get("created_at", "")),
            metadata=metadata if isinstance(metadata, Mapping) else {},
        )

    def to_mapping(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "git_transaction_id": self.git_transaction_id,
            "project_id": self.project_id,
            "repo": self.repo,
            "account_id": self.account_id,
            "lane": self.lane,
            "operation": self.operation,
            "input_artifact_refs": list(self.input_artifact_refs),
            "preflight_status": self.preflight_status,
            "exposure_status": self.exposure_status,
            "approval_ref": self.approval_ref,
            "result_refs": list(self.result_refs),
            "rollback_plan": self.rollback_plan,
            "created_at": self.created_at,
        }
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        return data


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def validate_git_transaction(transaction: GitTransaction) -> None:
    required = {
        "git_transaction_id": transaction.git_transaction_id,
        "project_id": transaction.project_id,
        "repo": transaction.repo,
        "account_id": transaction.account_id,
        "lane": transaction.lane,
        "operation": transaction.operation,
        "preflight_status": transaction.preflight_status,
        "exposure_status": transaction.exposure_status,
        "approval_ref": transaction.approval_ref,
        "created_at": transaction.created_at,
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        raise GitTransactionError(f"git transaction missing required fields: {', '.join(missing)}")
    if not transaction.input_artifact_refs:
        raise GitTransactionError("git transaction requires input_artifact_refs")
    if transaction.lane not in LANES:
        raise GitTransactionError(f"invalid git transaction lane: {transaction.lane}")
    if transaction.operation not in OPERATIONS_BY_LANE[transaction.lane]:
        raise GitTransactionError(f"operation {transaction.operation} is not allowed in lane {transaction.lane}")
    if transaction.preflight_status not in PREFLIGHT_STATUSES:
        raise GitTransactionError(f"invalid preflight_status: {transaction.preflight_status}")
    if transaction.exposure_status not in EXPOSURE_STATUSES:
        raise GitTransactionError(f"invalid exposure_status: {transaction.exposure_status}")
    if transaction.operation in WRITE_OPERATIONS and not transaction.rollback_plan:
        raise GitTransactionError("write-capable git transaction requires rollback_plan")
    if transaction.lane == "sync":
        forbidden = ("commit:", "push:", "pr:")
        if any(ref.startswith(forbidden) for ref in transaction.result_refs):
            raise GitTransactionError("sync lane cannot emit commit, push, or PR result refs")


def validate_git_transactions(transactions: list[GitTransaction]) -> None:
    seen: set[str] = set()
    for transaction in transactions:
        validate_git_transaction(transaction)
        if transaction.git_transaction_id in seen:
            raise GitTransactionError(f"duplicate git_transaction_id: {transaction.git_transaction_id}")
        seen.add(transaction.git_transaction_id)
