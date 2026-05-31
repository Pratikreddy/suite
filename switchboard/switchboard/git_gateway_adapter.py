"""Thin Switchboard compatibility adapter for Suite Git Gateway.

The adapter translates supplied Switchboard evidence into Git Gateway wall
objects. It does not read files, run git/gh, call the network, or mutate state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from suite.walls.git_gateway import (
    CommitLanePackage,
    GitTransaction,
    PullBundleSyncPackage,
    build_commit_lane_package,
    github_repo_from_remote,
    validate_git_transaction,
)

from switchboard.pull_bundle_adapter import sync_package_from_switchboard_bundle


class SwitchboardGitGatewayAdapterError(ValueError):
    """Raised when supplied Switchboard evidence cannot satisfy Git Gateway."""


@dataclass(frozen=True)
class RepoInspection:
    project_id: str
    repo: str
    account_id: str
    status: str
    evidence_refs: tuple[str, ...]
    facts: Mapping[str, Any]

    def to_mapping(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "repo": self.repo,
            "account_id": self.account_id,
            "status": self.status,
            "evidence_refs": list(self.evidence_refs),
            "facts": dict(self.facts),
        }


@dataclass(frozen=True)
class TransactionStatus:
    git_transaction_id: str
    project_id: str
    repo: str
    lane: str
    operation: str
    status: str
    result_refs: tuple[str, ...]
    evidence_refs: tuple[str, ...]

    def to_mapping(self) -> dict[str, Any]:
        return {
            "git_transaction_id": self.git_transaction_id,
            "project_id": self.project_id,
            "repo": self.repo,
            "lane": self.lane,
            "operation": self.operation,
            "status": self.status,
            "result_refs": list(self.result_refs),
            "evidence_refs": list(self.evidence_refs),
        }


def inspect_repo_from_evidence(evidence: Mapping[str, Any]) -> RepoInspection:
    project_id = _required(evidence, "project_id")
    account_id = _required(evidence, "account_id")
    repo = _repo(evidence)
    evidence_refs = _refs(evidence.get("evidence_refs"))
    facts = {
        "remote_repo": repo,
        "branch": str(evidence.get("branch") or ""),
        "head_ref": str(evidence.get("head_ref") or ""),
        "clean": bool(evidence.get("clean", False)),
        "supplied_evidence_only": True,
    }
    return RepoInspection(project_id, repo, account_id, _status(evidence), evidence_refs, facts)


def create_sync_package_from_evidence(
    bundle: Mapping[str, Any],
    *,
    source_records: Iterable[Mapping[str, Any]],
    project_id: str,
    repo: str,
    account_id: str,
    approval_ref: str,
    created_at: str,
    approved_source_record_ids: Iterable[str] = (),
) -> PullBundleSyncPackage:
    return sync_package_from_switchboard_bundle(
        bundle,
        source_records=source_records,
        project_id=project_id,
        repo=repo,
        account_id=account_id,
        approval_ref=approval_ref,
        created_at=created_at,
        approved_source_record_ids=approved_source_record_ids,
    )


def prepare_commit_request_from_evidence(evidence: Mapping[str, Any]) -> CommitLanePackage:
    return build_commit_lane_package(**dict(evidence))


def read_transaction_status(transaction_record: GitTransaction | Mapping[str, Any]) -> TransactionStatus:
    transaction = transaction_record if isinstance(transaction_record, GitTransaction) else GitTransaction.from_mapping(transaction_record)
    validate_git_transaction(transaction)
    return TransactionStatus(
        git_transaction_id=transaction.git_transaction_id,
        project_id=transaction.project_id,
        repo=transaction.repo,
        lane=transaction.lane,
        operation=transaction.operation,
        status=transaction.preflight_status,
        result_refs=transaction.result_refs,
        evidence_refs=_refs((transaction.approval_ref, f"git_txn:{transaction.git_transaction_id}", *transaction.result_refs)),
    )


def _repo(evidence: Mapping[str, Any]) -> str:
    repo = str(evidence.get("repo") or evidence.get("remote_repo") or "").strip()
    remote_url = str(evidence.get("remote_url") or "").strip()
    if remote_url:
        parsed = github_repo_from_remote(remote_url)
        if repo and repo != parsed:
            raise SwitchboardGitGatewayAdapterError("repo evidence does not match remote_url")
        repo = parsed
    if not repo:
        raise SwitchboardGitGatewayAdapterError("repo evidence requires repo or remote_url")
    return repo


def _status(evidence: Mapping[str, Any]) -> str:
    status = str(evidence.get("status") or "supplied").strip()
    if status not in {"supplied", "ready", "blocked", "unknown"}:
        raise SwitchboardGitGatewayAdapterError(f"unsupported repo inspection status: {status}")
    return status


def _required(evidence: Mapping[str, Any], key: str) -> str:
    value = str(evidence.get(key) or "").strip()
    if not value:
        raise SwitchboardGitGatewayAdapterError(f"repo evidence requires {key}")
    return value


def _refs(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        items = (value,)
    else:
        items = tuple(value)
    return tuple(dict.fromkeys(str(item).strip() for item in items if str(item).strip()))
