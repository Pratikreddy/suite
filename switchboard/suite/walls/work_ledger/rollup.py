"""Pure task activity rollups for Switchboard v2."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Iterable, Mapping


OPEN_STATUSES = frozenset({"proposed", "approved", "active", "blocked", "review_ready", "open", "pending"})
BLOCKED_STATUSES = frozenset({"blocked"})
DONE_LIKE_STATUSES = frozenset({"approved_done", "done", "completed", "approved_completion_projected"})
TERMINAL_STATUSES = DONE_LIKE_STATUSES | frozenset({"rejected", "superseded"})


def build_task_activity_rollup(
    records: Iterable[object],
    project_company_map: Mapping[str, str] | None = None,
    *,
    unknown_company_id: str = "unknown",
) -> dict[str, object]:
    """Aggregate task records into deterministic project, company, and global totals.

    Company ownership comes from an explicit per-record ``company_id`` or from
    ``project_company_map``. Unmapped projects are placed in ``unknown``.
    """

    project_map = {str(project_id): str(company_id) for project_id, company_id in (project_company_map or {}).items()}
    projects: dict[str, dict[str, object]] = {}
    companies: dict[str, dict[str, object]] = {}
    global_summary = _empty_summary("global", "global")

    for raw in records:
        record = _record_mapping(raw)
        work_item_id = _required(record, "work_item_id")
        project_id = _required(record, "project_id")
        status = _status(record)
        company_id = _company_id(record, project_id, project_map, unknown_company_id)

        project = projects.setdefault(project_id, _empty_summary(project_id, "project", company_id=company_id))
        if project["company_id"] != company_id:
            raise ValueError(f"conflicting company_id for project_id: {project_id}")
        company = companies.setdefault(company_id, _empty_summary(company_id, "company"))

        _add_record(project, status, work_item_id, record)
        _add_record(company, status, work_item_id, record)
        _add_record(global_summary, status, work_item_id, record)

    sorted_projects = [_finalize(summary) for _, summary in sorted(projects.items())]
    sorted_companies = []
    for company_id, summary in sorted(companies.items()):
        company = _finalize(summary)
        company["projects"] = [item for item in sorted_projects if item["company_id"] == company_id]
        sorted_companies.append(company)

    return {
        "schema_version": "suite-switchboard-task-activity-rollup-v1",
        "projects": sorted_projects,
        "companies": sorted_companies,
        "global": _finalize(global_summary),
    }


def _record_mapping(raw: object) -> Mapping[str, Any]:
    if isinstance(raw, Mapping):
        return raw
    if is_dataclass(raw):
        return asdict(raw)
    data = {
        "work_item_id": getattr(raw, "work_item_id", ""),
        "project_id": getattr(raw, "project_id", ""),
        "status": getattr(raw, "status", ""),
        "company_id": getattr(raw, "company_id", None),
        "is_stale": getattr(raw, "is_stale", None),
        "stale": getattr(raw, "stale", None),
        "stale_reason": getattr(raw, "stale_reason", None),
    }
    return data


def _empty_summary(summary_id: str, level: str, company_id: str | None = None) -> dict[str, object]:
    summary: dict[str, object] = {
        "id": summary_id,
        "level": level,
        "total": 0,
        "status_counts": {},
        "open_count": 0,
        "blocked_count": 0,
        "done_like_count": 0,
        "stale_count": 0,
        "_work_item_ids": [],
    }
    if company_id is not None:
        summary["company_id"] = company_id
    return summary


def _add_record(summary: dict[str, object], status: str, work_item_id: str, record: Mapping[str, Any]) -> None:
    status_counts = summary["status_counts"]
    assert isinstance(status_counts, dict)
    status_counts[status] = int(status_counts.get(status, 0)) + 1
    summary["total"] = int(summary["total"]) + 1
    if _is_open(status):
        summary["open_count"] = int(summary["open_count"]) + 1
    if status in BLOCKED_STATUSES:
        summary["blocked_count"] = int(summary["blocked_count"]) + 1
    if status in DONE_LIKE_STATUSES:
        summary["done_like_count"] = int(summary["done_like_count"]) + 1
    if _is_stale(record, status):
        summary["stale_count"] = int(summary["stale_count"]) + 1
    item_ids = summary["_work_item_ids"]
    assert isinstance(item_ids, list)
    item_ids.append(work_item_id)


def _finalize(summary: Mapping[str, object]) -> dict[str, object]:
    result = dict(summary)
    status_counts = result["status_counts"]
    assert isinstance(status_counts, dict)
    result["status_counts"] = {key: status_counts[key] for key in sorted(status_counts)}
    work_item_ids = result.pop("_work_item_ids")
    assert isinstance(work_item_ids, list)
    result["work_item_ids"] = sorted(work_item_ids)
    return result


def _company_id(
    record: Mapping[str, Any],
    project_id: str,
    project_company_map: Mapping[str, str],
    unknown_company_id: str,
) -> str:
    company = _optional(record.get("company_id"))
    if company:
        return company
    return project_company_map.get(project_id, unknown_company_id)


def _is_open(status: str) -> bool:
    if status in DONE_LIKE_STATUSES or status in TERMINAL_STATUSES:
        return False
    return status in OPEN_STATUSES or status not in TERMINAL_STATUSES


def _is_stale(record: Mapping[str, Any], status: str) -> bool:
    if status == "stale":
        return True
    for key in ("stale", "is_stale"):
        if key in record and bool(record[key]):
            return True
    return bool(_optional(record.get("stale_reason")) or _optional(record.get("stale_at")))


def _status(record: Mapping[str, Any]) -> str:
    status = _optional(record.get("status")) or _optional(record.get("migration_status"))
    if not status:
        raise ValueError("task record missing status")
    return status


def _required(record: Mapping[str, Any], key: str) -> str:
    value = _optional(record.get(key))
    if not value:
        raise ValueError(f"task record missing {key}")
    return value


def _optional(value: Any) -> str | None:
    text = "" if value is None else str(value).strip()
    return text or None
