"""AI chat latency registration."""

AI_CHAT_LATENCY_METRICS = [
    "source_scan_ms",
    "index_append_ms",
    "suite_sync_ms",
    "rows_seen",
    "rows_inserted",
    "rows_updated",
    "rows_skipped",
]

LATENCY = {
    "child": "aichats",
    "status": "registered",
    "trackers": [
        {
            "lane_id": "codex_local",
            "metrics": AI_CHAT_LATENCY_METRICS,
            "source": "aichats_pull action + assistant_usage_index append",
        },
        {
            "lane_id": "claude_local",
            "metrics": AI_CHAT_LATENCY_METRICS,
            "source": "aichats_pull action + assistant_usage_index append",
        },
        {
            "lane_id": "chatgpt_web",
            "metrics": AI_CHAT_LATENCY_METRICS,
            "source": "aichats_pull action + assistant_usage_index append",
        },
        {
            "lane_id": "claude_web",
            "metrics": AI_CHAT_LATENCY_METRICS,
            "source": "aichats_pull action + assistant_usage_index append",
        },
        {
            "lane_id": "llm_enrichment",
            "metrics": [*AI_CHAT_LATENCY_METRICS, "cost_refresh_ms"],
            "source": "Palimpsest specialist LLM usage rows + aichat cost refresh",
        },
    ],
}
