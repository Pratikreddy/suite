"""Maps tools."""

from backend.children.shared import tool

TOOLS = [
    tool("maps_sync", label="Maps Sync", table="maps", mechanism="simple_adapter", status="active", action_path="", entrypoint="backend sync manager", notes="No standalone tool; source JSON is adapted into maps rows."),
]
