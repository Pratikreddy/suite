"""Thin P4-B04 Switchboard adapter for Suite work-ledger bridge."""

from __future__ import annotations

from typing import Iterable, Mapping

from suite.walls.work_ledger.switchboard_bridge import bridge_legacy_tasks, parse_tasks_completed_rows


def bridge_tasks_completed_text(
    tasks_completed_text: str,
    completion_events: Iterable[Mapping[str, object]],
    approval_events: Iterable[Mapping[str, object]],
    task_list_text: str | None = None,
) -> dict[str, object]:
    rows = parse_tasks_completed_rows(tasks_completed_text)
    return bridge_legacy_tasks(rows, completion_events, approval_events, task_list_text)
