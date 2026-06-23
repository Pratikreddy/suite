"""YouTube latency registration."""

LATENCY = {
    "child": "youtube",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "youtube",
            "metrics": ["source_read_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "backend.sync.manager sync --table youtube",
        }
    ],
}
