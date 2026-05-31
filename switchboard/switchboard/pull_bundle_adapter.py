"""Pure Switchboard pull-bundle record adapter for Suite Git Gateway sync."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from suite.walls.git_gateway.sync_lane import PullBundleSyncPackage, build_pull_bundle_sync_package
from suite.walls.source_registry.registry import SourceRecord


def sync_package_from_switchboard_bundle(
    bundle: Mapping[str, Any],
    *,
    source_records: Iterable[SourceRecord | Mapping[str, Any]],
    project_id: str,
    repo: str,
    account_id: str,
    approval_ref: str,
    created_at: str,
    approved_source_record_ids: Iterable[str] = (),
) -> PullBundleSyncPackage:
    bundle_id = str(bundle.get("bundle_id") or "").strip()
    service_id = str(bundle.get("service_id") or project_id).strip()
    if not bundle_id:
        raise ValueError("Switchboard pull-bundle record requires bundle_id")
    return build_pull_bundle_sync_package(
        git_transaction_id=f"git_txn_pull_bundle_sync__{service_id}__{bundle_id}",
        project_id=project_id,
        repo=repo,
        account_id=account_id,
        bundle_ref=str(bundle.get("bundle_ref") or f"pull-bundle:{service_id}:{bundle_id}"),
        source_package_manifest_ref=str(bundle.get("source_package_manifest_ref") or f"source-package-manifest:{service_id}:{bundle_id}"),
        exposure_findings_ref=str(bundle.get("exposure_findings_ref") or f"exposure-findings:{service_id}:{bundle_id}"),
        exposure_status=_exposure_status(bundle),
        source_records=_selected_sources(source_records, bundle),
        approval_ref=approval_ref,
        created_at=created_at,
        approved_source_record_ids=approved_source_record_ids,
        bundle_summary=_summary(bundle),
    )


def _selected_sources(records: Iterable[SourceRecord | Mapping[str, Any]], bundle: Mapping[str, Any]) -> list[SourceRecord | Mapping[str, Any]]:
    wanted = {str(item).strip().removeprefix("source:") for item in bundle.get("source_record_ids", ()) or ()}
    rows = list(records)
    if not wanted:
        return rows
    return [row for row in rows if _source_id(row) in wanted]


def _exposure_status(bundle: Mapping[str, Any]) -> str:
    explicit = str(bundle.get("exposure_status") or "")
    if explicit in {"unknown", "clean", "findings", "blocked"}:
        return explicit
    if bool(bundle.get("exposure_blocked")):
        return "blocked"
    if _int(bundle.get("unresolved_exposure_count")) > 0:
        return "findings"
    findings = bundle.get("exposure_findings")
    return "findings" if isinstance(findings, list) and findings else "clean" if isinstance(findings, list) else "unknown"


def _summary(bundle: Mapping[str, Any]) -> dict[str, Any]:
    files = bundle.get("files")
    file_count = bundle.get("file_count")
    if file_count is None:
        file_count = len(files) if isinstance(files, list) else 0
    return {
        "bundle_id": str(bundle.get("bundle_id") or ""),
        "service_id": str(bundle.get("service_id") or ""),
        "workspace_id": str(bundle.get("workspace_id") or ""),
        "bundle_profile": str(bundle.get("bundle_profile") or ""),
        "backup_readiness_status": str(bundle.get("backup_readiness_status") or ""),
        "review_required": bool(bundle.get("review_required", False)),
        "included_file_count": _int(file_count),
        "skipped_entry_count": _int(bundle.get("skipped_entry_count")),
        "unresolved_exposure_count": _int(bundle.get("unresolved_exposure_count")),
    }


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _source_id(row: SourceRecord | Mapping[str, Any]) -> str:
    return row.source_record_id if isinstance(row, SourceRecord) else str(row.get("source_record_id") or "")
