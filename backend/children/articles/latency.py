"""Articles latency registration."""

LATENCY = {
    "child": "articles",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "pratikr_public_data",
            "metrics": ["source_read_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "backend.sync.manager sync --table articles",
        }
    ],
}
