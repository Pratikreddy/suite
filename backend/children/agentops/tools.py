"""Agent Ops tools."""

from backend.children.shared import tool

TOOLS = [
    tool("agentops_sync", label="Agent Ops Sync", table="agentops", mechanism="simple_adapter", status="active", action_path="", entrypoint="backend sync manager", notes="Protected evidence/chat metadata adapter."),
]
