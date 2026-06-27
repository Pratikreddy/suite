"""Finance latency registration."""

FINANCE_LATENCY_METRICS = [
    "source_db_scan_ms",
    "pdf_parse_ms",
    "validation_ms",
    "suite_sync_ms",
    "source_rows_seen",
    "rows_inserted",
    "rows_updated",
    "rows_skipped",
]

LATENCY = {
    "child": "finances",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "unionbank_liteparse",
            "metrics": FINANCE_LATENCY_METRICS,
            "source": "LiteParse validation/extract action + Suite finance sync",
        },
        {
            "lane_id": "unionbank_backfill",
            "metrics": FINANCE_LATENCY_METRICS,
            "source": "stored historical Union Bank rows in provider SQLite + Suite finance sync",
        },
        {
            "lane_id": "phonepe_liteparse",
            "metrics": FINANCE_LATENCY_METRICS,
            "source": "stored LiteParse rows in unionbank_service SQLite + Suite finance sync",
        },
    ],
}
