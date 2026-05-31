"""Commit/PR intent validation only; never runs git, gh, network, or writes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from suite.walls.git_gateway.accounts import GitAccountRoute, GitAccountRouteError, require_permission, validate_git_account_route, validate_transaction_account_route
from suite.walls.git_gateway.transactions import GitTransaction, validate_git_transaction

INTENTS = frozenset({"prepare_commit", "commit", "push", "request_pr"})
GATES = frozenset({"not_requested", "pending", "approved", "blocked"})
PRIVACY = frozenset({"public", "internal", "private", "private_default", "restricted", "blocked"})
SAFE_PRIVACY = frozenset({"public", "internal"})
EXPOSURE = frozenset({"clean", "unknown", "findings", "blocked"})
PRIVATE_REF_PREFIXES = ("private:", "blocked:", "secret:", "credential:")


class CommitLaneError(ValueError): pass


@dataclass(frozen=True)
class CommitArtifactRef:
    artifact_ref: str
    artifact_type: str
    privacy: str = "internal"
    exposure_status: str = "clean"
    approved_for_commit: bool = False
    approval_ref: str | None = None


@dataclass(frozen=True)
class GitCommitRequest:
    request_id: str
    project_id: str
    repo: str
    account_route: GitAccountRoute
    intent: str
    approved_work_evidence_refs: tuple[str, ...]
    diff_refs: tuple[str, ...]
    commit_artifacts: tuple[CommitArtifactRef, ...]
    allowed_file_paths: tuple[str, ...]
    human_push_gate: str
    human_pr_gate: str
    approval_ref: str
    created_at: str
    rollback_plan: str | None = None


@dataclass(frozen=True)
class CommitLanePackage:
    request: GitCommitRequest
    manifest: Mapping[str, Any]
    transaction: GitTransaction | None


def build_commit_lane_package(**data: Any) -> CommitLanePackage:
    request = GitCommitRequest(
        request_id=str(data.get("request_id", "")),
        project_id=str(data.get("project_id", "")),
        repo=str(data.get("repo", "")),
        account_route=_route(data.get("account_route")),
        intent=str(data.get("intent", "")),
        approved_work_evidence_refs=_texts(data.get("approved_work_evidence_refs")),
        diff_refs=_texts(data.get("diff_refs")),
        commit_artifacts=_artifacts(data.get("commit_artifacts")),
        allowed_file_paths=_texts(data.get("allowed_file_paths")),
        human_push_gate=str(data.get("human_push_gate", "")),
        human_pr_gate=str(data.get("human_pr_gate", "")),
        approval_ref=str(data.get("approval_ref", "")),
        created_at=str(data.get("created_at", "")),
        rollback_plan=_optional(data.get("rollback_plan")),
    )
    package = CommitLanePackage(request, _manifest_for(request), _transaction_for(request))
    validate_commit_lane_package(package)
    return package


def validate_commit_lane_package(package: CommitLanePackage) -> None:
    request = package.request
    validate_commit_request(request)
    if package.manifest.get("intent") != request.intent:
        raise CommitLaneError("commit lane manifest intent mismatch")
    if not package.manifest.get("no_git_execution") or not package.manifest.get("no_pull_bundle_creation"):
        raise CommitLaneError("commit lane manifest must forbid execution and pull-bundle creation")
    if request.intent == "request_pr":
        if package.transaction is not None:
            raise CommitLaneError("PR request intent must not create a git transaction")
        return
    if package.transaction is None:
        raise CommitLaneError("commit lane intent requires a git transaction")
    if package.transaction.lane != "commit" or package.transaction.operation != request.intent:
        raise CommitLaneError("commit lane transaction does not match request intent")
    if package.transaction.result_refs:
        raise CommitLaneError("commit lane must not claim commit, push, or PR execution results")
    validate_git_transaction(package.transaction)
    validate_transaction_account_route(package.transaction, {request.account_route.account_id: request.account_route})


def validate_commit_request(request: GitCommitRequest) -> None:
    required = {
        "request_id": request.request_id,
        "project_id": request.project_id,
        "repo": request.repo,
        "intent": request.intent,
        "human_push_gate": request.human_push_gate,
        "human_pr_gate": request.human_pr_gate,
        "approval_ref": request.approval_ref,
        "created_at": request.created_at,
    }
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        raise CommitLaneError(f"git commit request missing required fields: {', '.join(sorted(missing))}")
    if request.intent not in INTENTS:
        raise CommitLaneError(f"invalid commit lane intent: {request.intent}")
    if not request.approved_work_evidence_refs or not request.diff_refs or not request.commit_artifacts:
        raise CommitLaneError("commit request requires approved work evidence, diff refs, and commit artifacts")
    _validate_files(request.allowed_file_paths)
    _validate_gates(request)
    _validate_artifacts(request.commit_artifacts)
    validate_git_account_route(request.account_route, repo=request.repo, known_account_ids={request.account_route.account_id})
    _require_passed_write_route(request.account_route)
    require_permission(request.account_route, "push" if request.intent in {"push", "request_pr"} else "commit")
    if request.intent in {"commit", "push"} and not request.rollback_plan:
        raise CommitLaneError("commit and push intents require rollback_plan")


def _transaction_for(request: GitCommitRequest) -> GitTransaction | None:
    if request.intent == "request_pr":
        return None
    return GitTransaction(
        git_transaction_id=f"git_txn_{request.request_id}",
        project_id=request.project_id,
        repo=request.repo,
        account_id=request.account_route.account_id,
        lane="commit",
        operation=request.intent,
        input_artifact_refs=tuple(dict.fromkeys((*request.approved_work_evidence_refs, *request.diff_refs, *_artifact_refs(request)))),
        preflight_status="passed",
        exposure_status="findings" if _has_exposure(request) else "clean",
        approval_ref=request.approval_ref,
        result_refs=(),
        rollback_plan=request.rollback_plan if request.intent in {"commit", "push"} else None,
        created_at=request.created_at,
        metadata={"request_id": request.request_id, "intent": request.intent, "no_git_execution": True, "no_pull_bundle_creation": True},
    )


def _manifest_for(request: GitCommitRequest) -> dict[str, Any]:
    return {
        "schema_version": "git-commit-request-v0", "request_id": request.request_id,
        "project_id": request.project_id, "repo": request.repo,
        "account_id": request.account_route.account_id, "lane": "commit",
        "intent": request.intent, "no_git_execution": True, "no_pull_bundle_creation": True,
        "approved_work_evidence_refs": list(request.approved_work_evidence_refs),
        "diff_refs": list(request.diff_refs), "commit_artifact_refs": list(_artifact_refs(request)),
        "allowed_file_paths": list(request.allowed_file_paths),
        "human_push_gate": request.human_push_gate, "human_pr_gate": request.human_pr_gate,
        "created_at": request.created_at,
    }


def _validate_gates(request: GitCommitRequest) -> None:
    if request.human_push_gate not in GATES or request.human_pr_gate not in GATES:
        raise CommitLaneError("invalid human push/PR gate status")
    if request.intent == "push" and request.human_push_gate != "approved":
        raise CommitLaneError("push intent requires approved human push gate")
    if request.intent == "request_pr" and request.human_pr_gate != "approved":
        raise CommitLaneError("PR request intent requires approved human PR gate")


def _validate_files(paths: tuple[str, ...]) -> None:
    if not paths:
        raise CommitLaneError("commit request requires allowed_file_paths")
    for path in paths:
        if path.startswith("/") or not path.strip() or ".." in path.split("/"):
            raise CommitLaneError(f"unsafe allowed file path: {path}")


def _validate_artifacts(artifacts: tuple[CommitArtifactRef, ...]) -> None:
    for artifact in artifacts:
        if not artifact.artifact_ref.strip() or not artifact.artifact_type.strip():
            raise CommitLaneError("commit artifact requires artifact_ref and artifact_type")
        if artifact.privacy not in PRIVACY or artifact.exposure_status not in EXPOSURE:
            raise CommitLaneError("invalid commit artifact privacy or exposure_status")
        unsafe = artifact.privacy not in SAFE_PRIVACY or artifact.exposure_status != "clean" or artifact.artifact_ref.startswith(PRIVATE_REF_PREFIXES)
        if unsafe and not (artifact.approved_for_commit and artifact.approval_ref):
            raise CommitLaneError("private, blocked, or exposure-unsafe commit artifacts require explicit approval")


def _require_passed_write_route(route: GitAccountRoute) -> None:
    if not route.human_selected or route.preflight_status != "passed":
        raise GitAccountRouteError("write intent requires human_selected account route with passed preflight")


def _has_exposure(request: GitCommitRequest) -> bool:
    return any(artifact.exposure_status != "clean" or artifact.privacy not in SAFE_PRIVACY for artifact in request.commit_artifacts)


def _artifact_refs(request: GitCommitRequest) -> tuple[str, ...]:
    return tuple(dict.fromkeys(artifact.artifact_ref for artifact in request.commit_artifacts))


def _route(value: Any) -> GitAccountRoute:
    if isinstance(value, GitAccountRoute):
        return value
    if isinstance(value, Mapping):
        return GitAccountRoute.from_mapping(value)
    raise CommitLaneError("git commit request requires account_route")


def _artifacts(value: Any) -> tuple[CommitArtifactRef, ...]:
    artifacts = []
    for item in value or ():
        if isinstance(item, CommitArtifactRef):
            artifacts.append(item)
            continue
        approved = item.get("approved_for_commit", False)
        if not isinstance(approved, bool):
            raise CommitLaneError("commit artifact approved_for_commit must be a boolean")
        artifacts.append(
            CommitArtifactRef(
                artifact_ref=str(item.get("artifact_ref", "")),
                artifact_type=str(item.get("artifact_type", "")),
                privacy=str(item.get("privacy", "internal")),
                exposure_status=str(item.get("exposure_status", "clean")),
                approved_for_commit=approved,
                approval_ref=_optional(item.get("approval_ref")),
            )
        )
    return tuple(artifacts)


def _texts(value: Any) -> tuple[str, ...]:
    return tuple(str(item) for item in value or ())


def _optional(value: Any) -> str | None:
    return None if value is None else (str(value).strip() or None)
