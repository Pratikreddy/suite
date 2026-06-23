"""Agent Ops latency registration."""

LATENCY = {
    "child": "agentops",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "canonical_editor",
            "metrics": ["source_read_ms", "sync_ms", "rows_inserted", "rows_updated", "rows_skipped"],
            "source": "backend.sync.manager sync --table agentops",
        }
    ],
}
