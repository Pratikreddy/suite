"""Media latency registration."""

LATENCY = {
    "child": "media",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "media_library",
            "metrics": ["ingest_ms", "thumbnail_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "media ingest action + backend.sync.manager sync --table media",
        }
    ],
}
