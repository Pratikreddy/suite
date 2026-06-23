"""X latency registration."""

LATENCY = {
    "child": "x",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "x_scraper",
            "metrics": ["collect_ms", "export_ms", "sync_ms", "posts_saved", "replies_saved", "rows_inserted", "rows_updated"],
            "source": "x_collect_fresh action + backend.sync.manager sync --table x",
        }
    ],
}
