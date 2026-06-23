"""Articles tools."""

from backend.children.shared import tool

TOOLS = [
    tool("articles_sync", label="Articles Sync", table="articles", mechanism="simple_adapter", status="active", action_path="", entrypoint="backend sync manager", notes="No standalone tool; source files are adapted into articles rows."),
]
