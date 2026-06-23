"""YouTube tools."""

from backend.children.shared import tool

TOOLS = [
    tool("youtube_sync", label="YouTube Sync", table="youtube", mechanism="simple_adapter", status="active", action_path="", entrypoint="backend sync manager", notes="No standalone tool; source JSON is adapted into youtube rows."),
]
