"""Notes latency registration."""

LATENCY = {
    "child": "notes",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "notes_ocr",
            "metrics": ["ocr_ms", "source_read_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "notes OCR action + backend.sync.manager sync --table notes",
        }
    ],
}
