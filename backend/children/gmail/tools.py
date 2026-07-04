"""Gmail tools."""

from backend.children.shared import tool

TOOLS = [
    tool(
        "gmail_pull",
        label="Gmail Pull",
        table="gmail",
        mechanism="read_only_api_poll",
        status="active",
        entrypoint="backend/children/google/gmail_pull.py ids|messages",
        notes="Read-only local pull. Does not archive, delete, label, send, or clean Gmail.",
    ),
    tool(
        "gmail_takeout_scan",
        label="Gmail Takeout Scan",
        table="gmail",
        mechanism="source_archive_scan",
        status="planned",
        entrypoint="pending Takeout parser",
        notes="For full Google source extraction when Takeout archive is supplied.",
    ),
]
