"""Redacted Switchboard project projection for the Suite v1 UI."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = "switchboard-ui-project-projection-v1"


def build_project_projection(
    workspaces: Iterable[Mapping[str, Any]],
    projects: Iterable[Mapping[str, Any]],
    services: Iterable[Mapping[str, Any]],
    tasks: Iterable[Mapping[str, Any]],
    *,
    generated_at: str,
    source_refs: Iterable[Mapping[str, str]] = (),
) -> dict[str, Any]:
    service_by_id = {str(item.get("service_id")): item for item in services}
    projects_by_workspace: dict[str, list[Mapping[str, Any]]] = {}
    covered: dict[str, set[str]] = {}
    for project in projects:
        workspace_id = str(project.get("workspace_id") or "")
        projects_by_workspace.setdefault(workspace_id, []).append(project)
        covered.setdefault(workspace_id, set()).update(str(item) for item in project.get("service_ids", ()) or ())

    companies = []
    for workspace in sorted(workspaces, key=lambda item: _company_id(item)):
        workspace_id = str(workspace.get("workspace_id") or "")
        company_id = _company_id(workspace)
        project_rows = [_project_row(company_id, workspace, item) for item in projects_by_workspace.get(workspace_id, ())]
        missing_service_refs = _missing_service_refs(project_rows, service_by_id)
        for service_id in workspace.get("services", ()) or ():
            missing_service_refs.extend(_missing_workspace_service_ref(workspace_id, str(service_id), service_by_id))
        service_refs = [_service_ref(workspace_id, service_by_id.get(str(service_id), {"service_id": service_id})) for service_id in workspace.get("services", ()) or ()]
        service_only_refs = [
            _service_only_ref(company_id, workspace, service_by_id.get(str(service_id), {"service_id": service_id}))
            for service_id in workspace.get("services", ()) or ()
            if str(service_id) not in covered.get(workspace_id, set())
        ]
        server_refs = [_server_ref(str(server_id)) for server_id in workspace.get("servers", ()) or ()]
        companies.append(
            {
                "company_id": company_id,
                "legacy_workspace_id": workspace_id,
                "name": str(workspace.get("name") or workspace_id),
                "favorite_tier": str(workspace.get("favorite_tier") or "none"),
                "tags": _safe_tags(workspace.get("tags", ())),
                "status": "hold_classification" if workspace_id == "4" else "active",
                "notes_status": "omitted",
                "server_refs": server_refs,
                "projects": sorted(project_rows, key=lambda item: item["name"].lower()),
                "service_refs": service_refs,
                "service_only_refs": service_only_refs,
                "missing_service_refs": missing_service_refs,
                "counts": {
                    "project_count": len(project_rows),
                    "service_ref_count": len(service_refs),
                    "service_only_count": len(service_only_refs),
                    "missing_service_ref_count": len(missing_service_refs),
                    "server_ref_count": len(server_refs),
                },
            }
        )

    task_rows = [_task_row(index, task) for index, task in enumerate(tasks, 1)]
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "mode": "old_switchboard_redacted_projection",
        "policy": _policy(),
        "source_refs": [dict(item) for item in source_refs],
        "summary": {
            "company_count": len(companies),
            "project_count": sum(len(item["projects"]) for item in companies),
            "service_ref_count": sum(len(item["service_refs"]) for item in companies),
            "service_only_count": sum(len(item["service_only_refs"]) for item in companies),
            "missing_service_ref_count": sum(len(item["missing_service_refs"]) for item in companies),
            "server_ref_count": sum(len(item["server_refs"]) for item in companies),
            "old_switchboard_task_count": len(task_rows),
        },
        "companies": companies,
        "task_activity": _task_activity(task_rows),
    }


def _project_row(company_id: str, workspace: Mapping[str, Any], project: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "project_id": f"{company_id.replace('company:', 'project:')}:{_slug(project.get('display_name') or project.get('project_id'))}",
        "legacy_project_id": str(project.get("project_id") or ""),
        "name": str(project.get("display_name") or project.get("project_id") or "Unknown"),
        "company_id": company_id,
        "source_kind": "old_switchboard_project_manifest",
        "service_ids": [str(item) for item in project.get("service_ids", ()) or ()],
        "tags": _safe_tags(project.get("tags", ())),
        "server_labels": [_server_label(str(item)) for item in workspace.get("servers", ()) or ()],
        "notes_status": "omitted",
    }


def _service_only_ref(company_id: str, workspace: Mapping[str, Any], service: Mapping[str, Any]) -> dict[str, Any]:
    service_id = str(service.get("service_id") or "")
    return {
        "project_id": f"{company_id.replace('company:', 'service-only:')}:{_slug(service_id)}",
        "service_id": service_id,
        "name": str(service.get("display_name") or service_id),
        "company_id": company_id,
        "source_kind": "old_switchboard_service_only_ref",
        "server_labels": [_server_label(str(item)) for item in workspace.get("servers", ()) or ()],
        "tags": _safe_tags(service.get("tags", ())),
    }


def _service_ref(workspace_id: str, service: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "service_id": str(service.get("service_id") or ""),
        "workspace_id": workspace_id,
        "name": str(service.get("display_name") or service.get("service_id") or ""),
        "favorite_tier": str(service.get("favorite_tier") or "none"),
        "tags": _safe_tags(service.get("tags", ())),
        "source_kind": "old_switchboard_service_manifest",
    }


def _server_ref(server_id: str) -> dict[str, Any]:
    return {"server_id": server_id, "display_label": _server_label(server_id), "role": _server_role(server_id), "vpn_required": server_id == "pesu_dev_47", "raw_host_redacted": True}


def _task_row(index: int, task: Mapping[str, Any]) -> dict[str, Any]:
    title = str(task.get("title") or f"old-switchboard-task-{index}")
    return {
        "work_item_id": str(task.get("task_id") or f"old-switchboard-{index:03d}-{_slug(title)[:48]}"),
        "legacy_index": index,
        "project_id": "project:p:switchboard",
        "company_id": "company:p",
        "status": "done",
        "migration_status": "lineage_only_task_history",
        "title": title,
        "timestamp": str(task.get("timestamp") or ""),
        "source_ref": "old-switchboard/evidence/completed-tasks.json",
        "changed_path_count": len(task.get("changed_paths") or ()),
        "note_count": len(task.get("notes") or ()),
    }


def _task_activity(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts = dict(Counter(item["status"] for item in tasks))
    return {
        "schema_version": "switchboard-task-activity-history-v1",
        "truth_status": "lineage_only_not_suite_completion_truth",
        "global": {"total": len(tasks), "status_counts": status_counts},
        "companies": [{"company_id": "company:p", "total": len(tasks), "status_counts": status_counts}],
        "projects": [{"project_id": "project:p:switchboard", "company_id": "company:p", "total": len(tasks), "status_counts": status_counts}],
        "tasks": tasks,
    }


def _policy() -> dict[str, str]:
    return {
        "raw_hosts": "redacted_to_dot_labels",
        "raw_users": "omitted",
        "raw_env": "omitted",
        "raw_hosts_users_env_logs_secrets": "omitted",
        "remote_mutation": "blocked",
        "dot47_live_normalization": "deferred_human_gated",
        "local_pull_import_with_secret_findings": "allowed_as_local_review_package",
        "github_commit_push_pr_with_secret_findings": "blocked_until_human_gate",
        "bric_board_scope": "suite_v1_brics_only",
    }


def _company_id(workspace: Mapping[str, Any]) -> str:
    return f"company:{_slug(workspace.get('name') or workspace.get('workspace_id'))}"


def _server_label(server_id: str) -> str:
    if server_id == "local_mac":
        return "local"
    match = re.search(r"(\d+)$", server_id)
    return f".{match.group(1)}" if match else "remote"


def _server_role(server_id: str) -> str:
    for role in ("dev", "test", "prod"):
        if role in server_id:
            return role
    return "local" if server_id == "local_mac" else "remote"


def _safe_tags(tags: Iterable[Any]) -> list[str]:
    return [str(tag) for tag in tags if not str(tag).startswith(".")]


def _missing_service_refs(projects: Iterable[Mapping[str, Any]], service_by_id: Mapping[str, Mapping[str, Any]]) -> list[dict[str, str]]:
    refs = []
    for project in projects:
        for service_id in project.get("service_ids", ()) or ():
            if service_id not in service_by_id:
                refs.append({"service_id": str(service_id), "project_id": str(project["project_id"]), "reason": "missing_service_manifest"})
    return refs


def _missing_workspace_service_ref(workspace_id: str, service_id: str, service_by_id: Mapping[str, Mapping[str, Any]]) -> list[dict[str, str]]:
    if service_id in service_by_id:
        return []
    return [{"service_id": service_id, "workspace_id": workspace_id, "reason": "missing_service_manifest"}]


def _slug(value: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")
    return slug or "unknown"
