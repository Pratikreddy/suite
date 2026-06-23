"""Meetings latency registration."""

LATENCY = {
    "child": "meetings",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "meeting_bric",
            "metrics": ["probe_ms", "compression_ms", "audio_extract_ms", "frame_extract_ms", "transcript_ms", "sync_ms"],
            "source": "meeting action manifest + backend.sync.manager sync --table meetings",
        }
    ],
}
