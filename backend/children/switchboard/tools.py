"""Switchboard tools."""

from backend.children.shared import tool

TOOLS = [
    tool("switchboard_sync", label="Switchboard Sync", table="switchboard", mechanism="simple_adapter", status="active", action_path="", entrypoint="backend sync manager", notes="Reads the local task ledger; no separate pull tool needed."),
]
