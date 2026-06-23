"""API helpers for assistant usage v2."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from suite.walls.assistant_usage.index import DEFAULT_INDEX_ROOT, query_usage, rows_as_activities


def assistant_usage_for_period(
    *,
    params: Mapping[str, list[str]] | None = None,
    index_root: Path = DEFAULT_INDEX_ROOT,
) -> dict[str, Any]:
    return query_usage(params or {}, index_root=index_root)


def assistant_activities(*, index_root: Path = DEFAULT_INDEX_ROOT, limit: int | None = None) -> list[dict[str, Any]]:
    return rows_as_activities(index_root=index_root, limit=limit)
