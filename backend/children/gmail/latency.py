"""Latency budget for Gmail child table."""

LATENCY = {
    "status": "active",
    "trackers": [
        {"lane_id": "gmail_api", "source": "Gmail API pages", "metrics": ["ids", "messages", "errors", "remaining"]},
        {"lane_id": "google_takeout_gmail", "source": "Takeout archive", "metrics": ["files", "messages", "parser_errors"]},
    ],
    "targets": {
        "id_inventory_ms": 120000,
        "message_chunk_ms": 300000,
        "tool_page_ms": 500,
    },
}
