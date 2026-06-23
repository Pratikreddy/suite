"""Switchboard latency registration."""

LATENCY = {
    "child": "switchboard",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "switchboard_task_ledger",
            "metrics": ["source_read_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "backend.sync.manager sync --table switchboard",
        }
    ],
}
