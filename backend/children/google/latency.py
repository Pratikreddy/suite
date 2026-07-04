"""Draft latency budget for Google intake."""

LATENCY = {
    "inventory_read": {
        "target_ms": 500,
        "notes": "Credential/manifest shape only; no external API call.",
    },
    "api_poll": {
        "target_ms": 5000,
        "notes": "One small service/page at a time after OAuth is configured.",
    },
    "takeout_manifest_scan": {
        "target_ms": 15000,
        "notes": "Local archive metadata pass; full extraction is a separate approved job.",
    },
}
