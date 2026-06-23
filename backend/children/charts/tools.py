"""Charts tools."""

from backend.children.shared import tool

TOOLS = [
    tool("charts_sync", label="Charts Sync", table="charts", mechanism="simple_adapter", status="active", action_path="", entrypoint="backend sync manager", notes="No standalone tool; source JSON is adapted into charts rows."),
]
