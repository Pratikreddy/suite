"""Small helpers for typed Child tool descriptions."""

from __future__ import annotations

from typing import Any


def tool(
    tool_id: str,
    *,
    label: str,
    table: str,
    mechanism: str,
    status: str,
    action_path: str = "",
    entrypoint: str = "",
    notes: str = "",
) -> dict[str, Any]:
    return {
        "tool_id": tool_id,
        "label": label,
        "table": table,
        "mechanism": mechanism,
        "status": status,
        "action_path": action_path,
        "entrypoint": entrypoint,
        "notes": notes,
    }
