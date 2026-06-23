"""Communications latency registration."""

LATENCY = {
    "child": "communications",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "matrix_element",
            "metrics": ["collector_lag_seconds", "source_read_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "matrix collector + backend.sync.manager sync --table communications",
        }
    ],
}
