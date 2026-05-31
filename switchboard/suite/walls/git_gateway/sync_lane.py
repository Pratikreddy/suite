"""Pull-bundle sync lane contract.

Validates supplied bundle/source facts only; it never creates bundles or runs git.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from suite.walls.git_gateway.transactions import GitTransaction, validate_git_transaction
from suite.walls.source_registry.registry import SourceRecord, validate_source_record


EXPOSURE_STATUSES = frozenset({"unknown", "clean", "findings", "blocked"})
PRIVATE_PRIVACY = frozenset({"private", "private_default", "restricted"})
PRIVATE_PROMPT_POLICIES = frozenset({"manual_review", "private_no_prompt"})
FORBIDDEN_REF_PREFIXES = ("commit:", "push:", "pr:")
FORBIDDEN_KEYS = frozenset({"commit_ref", "push_ref", "pr_ref", "pull_request_ref", "would_commit", "would_push", "commit_performed", "push_performed", "stage_performed", "git_command", "gh_command"})
SUMMARY_KEYS = ("bundle_id", "service_id", "workspace_id", "bundle_profile", "backup_readiness_status", "review_required", "included_file_count", "skipped_entry_count", "unresolved_exposure_count")
SYNC_POLICY = "read_package_review_only"


class PullBundleSyncLaneError(ValueError):
    """Raised when pull-bundle sync data violates the read-only lane contract."""


@dataclass(frozen=True)
class PullBundleSyncPackage:
    source_package_manifest_ref: str
    bundle_ref: str
    exposure_findings_ref: str
    exposure_status: str
    source_refs: tuple[str, ...]
    excluded_source_refs: tuple[str, ...]
    manifest: Mapping[str, Any]
    transaction: GitTransaction


def source_ref(record: SourceRecord) -> str:
    return f"source:{record.source_record_id}"


def select_source_refs(
    records: Iterable[SourceRecord | Mapping[str, Any]],
    *,
    project_id: str,
    approved_source_record_ids: Iterable[str] = (),
) -> tuple[tuple[str, ...], dict[str, str]]:
    approved = {str(item).strip().removeprefix("source:") for item in approved_source_record_ids}
    included: list[str] = []
    excluded: dict[str, str] = {}
    for item in records:
        record = item if isinstance(item, SourceRecord) else SourceRecord.from_mapping(item)
        validate_source_record(record)
        ref = source_ref(record)
        reason = _exclusion_reason(record, project_id, approved)
        if reason:
            excluded[ref] = reason
        else:
            included.append(ref)
    return tuple(dict.fromkeys(included)), excluded


def build_pull_bundle_sync_package(
    *,
    git_transaction_id: str,
    project_id: str,
    repo: str,
    account_id: str,
    bundle_ref: str,
    source_package_manifest_ref: str,
    exposure_findings_ref: str,
    exposure_status: str,
    source_records: Iterable[SourceRecord | Mapping[str, Any]],
    approval_ref: str,
    created_at: str,
    approved_source_record_ids: Iterable[str] = (),
    bundle_summary: Mapping[str, Any] | None = None,
) -> PullBundleSyncPackage:
    required = locals() | {"bundle_summary": bundle_summary or {}}
    missing = sorted(name for name, value in required.items() if name != "approved_source_record_ids" and not str(value).strip())
    if missing:
        raise PullBundleSyncLaneError(f"pull-bundle sync package missing required fields: {', '.join(missing)}")
    if exposure_status not in EXPOSURE_STATUSES:
        raise PullBundleSyncLaneError(f"invalid exposure_status: {exposure_status}")
    _reject_refs((bundle_ref, source_package_manifest_ref, exposure_findings_ref))

    source_refs, excluded = select_source_refs(
        source_records, project_id=project_id, approved_source_record_ids=approved_source_record_ids
    )
    blocked = exposure_status == "blocked" or not source_refs
    manifest = {
        "schema_version": "pull-bundle-sync-package-v0",
        "source_package_manifest_ref": source_package_manifest_ref,
        "project_id": project_id,
        "repo": repo,
        "lane": "sync",
        "operation": "pull_bundle",
        "status": "blocked" if blocked else "ready_for_review",
        "policy": SYNC_POLICY,
        "no_downstream_write": True,
        "bundle_ref": bundle_ref,
        "exposure_findings_ref": exposure_findings_ref,
        "exposure_status": exposure_status,
        "source_refs": list(source_refs),
        "excluded_source_refs": sorted(excluded),
        "source_exclusion_reasons": excluded,
        "bundle_summary": _bundle_summary(bundle_summary or {}),
        "created_at": created_at,
    }
    transaction = GitTransaction(
        git_transaction_id=git_transaction_id,
        project_id=project_id,
        repo=repo,
        account_id=account_id,
        lane="sync",
        operation="pull_bundle",
        input_artifact_refs=tuple(dict.fromkeys((bundle_ref, exposure_findings_ref, *source_refs))),
        preflight_status="blocked" if blocked else "passed",
        exposure_status=exposure_status,
        approval_ref=approval_ref,
        result_refs=tuple(dict.fromkeys((source_package_manifest_ref, bundle_ref, exposure_findings_ref))),
        rollback_plan=None,
        created_at=created_at,
        metadata={"sync_policy": SYNC_POLICY, "source_count": len(source_refs), "excluded_source_count": len(excluded)},
    )
    package = PullBundleSyncPackage(
        source_package_manifest_ref,
        bundle_ref,
        exposure_findings_ref,
        exposure_status,
        source_refs,
        tuple(sorted(excluded)),
        manifest,
        transaction,
    )
    validate_pull_bundle_sync_package(package)
    return package


def validate_pull_bundle_sync_package(package: PullBundleSyncPackage) -> None:
    _reject_refs(package.transaction.result_refs)
    _reject_write_shape(package.manifest)
    _reject_write_shape(package.transaction.metadata)
    if package.transaction.lane != "sync" or package.transaction.operation != "pull_bundle":
        raise PullBundleSyncLaneError("pull-bundle package must use sync lane pull_bundle operation")
    if package.transaction.rollback_plan is not None:
        raise PullBundleSyncLaneError("pull-bundle sync lane must not carry rollback plans")
    if package.exposure_status not in EXPOSURE_STATUSES:
        raise PullBundleSyncLaneError(f"invalid exposure_status: {package.exposure_status}")
    if list(package.manifest.get("source_refs", [])) != list(package.source_refs):
        raise PullBundleSyncLaneError("manifest source refs do not match package")
    validate_git_transaction(package.transaction)


def _exclusion_reason(record: SourceRecord, project_id: str, approved: set[str]) -> str:
    if record.project_id != project_id:
        return "project_mismatch"
    if record.privacy == "blocked" or record.sync_status == "blocked" or record.prompt_use_policy == "blocked" or record.exposure == "blocked_public":
        return "blocked_source"
    needs_approval = record.privacy in PRIVATE_PRIVACY or record.prompt_use_policy in PRIVATE_PROMPT_POLICIES or record.manual_review_required
    return "approval_required" if needs_approval and record.source_record_id not in approved else ""


def _bundle_summary(bundle: Mapping[str, Any]) -> dict[str, Any]:
    return {key: bundle[key] for key in SUMMARY_KEYS if key in bundle}


def _reject_refs(refs: Iterable[str]) -> None:
    if any(str(ref).startswith(FORBIDDEN_REF_PREFIXES) for ref in refs):
        raise PullBundleSyncLaneError("sync lane cannot emit commit, push, or PR refs")


def _reject_write_shape(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in FORBIDDEN_KEYS:
                raise PullBundleSyncLaneError(f"sync lane cannot represent {key}")
            _reject_write_shape(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_write_shape(item)
