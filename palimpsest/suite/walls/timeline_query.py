"""Pure Palimpsest timeline query helpers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


DEFAULT_ALLOWED_DATA_TYPES = frozenset(
    {"summary", "metadata", "timeline_event", "bric_metadata", "meeting", "x_tweet", "x_comment", "ai_chat", "project_tree_sync"}
)
DEFAULT_ALLOWED_PRIVACY = frozenset({"public", "internal", "manager-private", "manager_private"})
DEFAULT_ALLOWED_PROMPT_POLICIES = frozenset({"public_ok", "summary_only", "metadata_only", "no_raw"})


def filter_project_timeline_rows(
    rows: Iterable[Any],
    *,
    project_id: str,
    allowed_data_types: Iterable[str] = DEFAULT_ALLOWED_DATA_TYPES,
    allowed_privacy: Iterable[str] = DEFAULT_ALLOWED_PRIVACY,
    allowed_prompt_policies: Iterable[str] = DEFAULT_ALLOWED_PROMPT_POLICIES,
) -> list[Any]:
    """Return only rows eligible for one project's retrieval context."""
    project = str(project_id).strip()
    if not project:
        raise ValueError("project_id is required")
    data_types = _normalized_set(allowed_data_types)
    privacy_values = _normalized_set(allowed_privacy)
    prompt_policies = _normalized_set(allowed_prompt_policies)
    return [
        row
        for row in rows
        if _text(row, "project_id") == project
        and _text(row, "data_type") in data_types
        and _text(row, "privacy") in privacy_values
        and _prompt_policy(row) in prompt_policies
    ]


def count_suite_item_lines(file_stats: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Build deterministic suite/sub/subsub/bric LOC counters from supplied stats."""
    suite_items: dict[str, dict[str, Any]] = {}
    total_lines = 0
    total_files = 0
    for stat in file_stats:
        lines = _line_count(stat)
        suite_item = _field(stat, "suite_item")
        sub = _field(stat, "sub", "subsuite", default="uncategorized")
        subsub = _field(stat, "subsub", default="none")
        bric = _field(stat, "bric", "bric_id", default="unassigned")
        suite_bucket = suite_items.setdefault(suite_item, {"line_count": 0, "file_count": 0, "subs": {}})
        sub_bucket = suite_bucket["subs"].setdefault(sub, {"line_count": 0, "file_count": 0, "subsubs": {}})
        subsub_bucket = sub_bucket["subsubs"].setdefault(
            subsub,
            {"line_count": 0, "file_count": 0, "brics": {}},
        )
        bric_bucket = subsub_bucket["brics"].setdefault(bric, {"line_count": 0, "file_count": 0})
        for bucket in (suite_bucket, sub_bucket, subsub_bucket, bric_bucket):
            bucket["line_count"] += lines
            bucket["file_count"] += 1
        total_lines += lines
        total_files += 1
    return {
        "line_count": total_lines,
        "file_count": total_files,
        "suite_items": _sorted_tree(suite_items),
    }


def _text(row: Any, key: str) -> str:
    if isinstance(row, Mapping):
        value = row.get(key)
    else:
        value = getattr(row, key, None)
    return str(value).strip() if value is not None else ""


def _prompt_policy(row: Any) -> str:
    return _text(row, "prompt_use_policy") or _text(row, "prompt_policy") or _metadata_text(row, "prompt_use_policy") or "metadata_only"


def _metadata_text(row: Any, key: str) -> str:
    metadata = row.get("metadata") if isinstance(row, Mapping) else getattr(row, "metadata", None)
    if isinstance(metadata, Mapping):
        return str(metadata.get(key, "") or "").strip()
    return ""


def _normalized_set(values: Iterable[str]) -> set[str]:
    return {str(value).strip() for value in values if str(value).strip()}


def _field(stat: Mapping[str, Any], *keys: str, default: str | None = None) -> str:
    for key in keys:
        value = stat.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    if default is not None:
        return default
    raise ValueError(f"{keys[0]} is required")


def _line_count(stat: Mapping[str, Any]) -> int:
    value = stat.get("line_count", stat.get("lines", stat.get("loc")))
    if value is None:
        raise ValueError("line_count is required")
    lines = int(value)
    if lines < 0:
        raise ValueError("line_count must be non-negative")
    return lines


def _sorted_tree(value: dict[str, Any]) -> dict[str, Any]:
    sorted_value: dict[str, Any] = {}
    for key in sorted(value):
        item = dict(value[key])
        if "subs" in item:
            item["subs"] = _sorted_tree(item["subs"])
        if "subsubs" in item:
            item["subsubs"] = _sorted_tree(item["subsubs"])
        if "brics" in item:
            item["brics"] = _sorted_tree(item["brics"])
        sorted_value[key] = item
    return sorted_value
