"""Accepted Suite source and consumption lane contract.

This file is intentionally small and explicit. It encodes the hand-drawn
product contract Pratik is using as the build target, not the stale rows that
may already exist in Mother.

Canonical source image: architecture/source/CANONICAL-MAP.png ("third gate", confirmed
2026-07-07). Earlier sketches (gate 1) listed `google` as a word on the page;
this later, consolidated gate dropped it. Do not re-add a `google` source lane
or child table without a new confirmed photo replacing CANONICAL-MAP.png.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceLane:
    lane_id: str
    label: str
    provider: str
    status: str = "active"


@dataclass(frozen=True)
class ConsumptionLane:
    lane_id: str
    label: str
    consumer: str
    status: str = "active"


ACCEPTED_SOURCE_LANES: dict[str, tuple[SourceLane, ...]] = {
    "agentops": (
        SourceLane("agentops_direct", "Validated Agent Ops write", "postgresql"),
    ),

    "aichats": (
        SourceLane("codex_local", "Codex local", "codex_session_jsonl"),
        SourceLane("chatgpt_web", "ChatGPT web export", "chatgpt_web_export"),
        SourceLane("claude_local", "Claude local", "claude_code_jsonl"),
        SourceLane("claude_web", "Claude web export", "claude_web_export"),
    ),
    "articles": (
        SourceLane("pratikr_public_data", "Pratikr public data", "articles_ts"),
    ),
    "charts": (
        SourceLane("pratikr_public_data", "Pratikr public data", "charts_annotations_json"),
    ),
    "communications": (
        SourceLane("whis", "Whis", "matrix_whis"),
    ),
    "finances": (
        SourceLane("union_bank", "Union Bank", "union_bank"),
        SourceLane("phonepe", "PhonePe", "phonepe"),
    ),
    # Gmail private product lane (CEO 2026-07-09: promote, not excluded).
    "gmail": (
        SourceLane("gmail_api", "Gmail API pull", "gmail_api"),
    ),
    "maps": (
        SourceLane("pratikr_public_data", "Pratikr public data", "maps_annotations_json"),
    ),
    "media": (
        SourceLane("screenshots", "Screenshots", "desktop_screenshot"),
        SourceLane("media_library", "Media library", "media_library"),
        SourceLane("pratikr_proof", "Pratikr proof media", "pratikr_proof"),
    ),
    "meetings": (
        SourceLane("desktop_meetings", "Desktop meetings", "meeting_extractor"),
        SourceLane("manual_meetings", "Manual meetings", "manual_import"),
    ),
    "notes": (
        SourceLane("handwritten", "Handwritten / scanned notes", "manual_scan"),
    ),
    "switchboard": (
        SourceLane("task_ledger", "Task ledger", "tasks_completed_md"),
    ),
    "x": (
        SourceLane("x_scraper", "X scraper", "twit_db"),
    ),
    "youtube": (
        SourceLane("youtube_takeout", "YouTube Takeout", "google_takeout"),
        SourceLane("youtube_music_takeout", "YouTube Music Takeout", "google_takeout"),
    ),
    "repos": (
        SourceLane("x_github_link", "GitHub links from X", "x"),
        SourceLane("manual_repo_url", "Paste repo URL", "operator"),
        SourceLane("github_cli_starred", "GitHub starred", "gh_cli"),
        SourceLane("github_cli_following", "GitHub following seed", "gh_cli", status="partial"),
    ),
    # CEO-authorized 2026-07-09: pratikr.com first-party website analytics as product data.
    "website_events": (
        SourceLane("pratikr_web", "pratikr.com web events", "pratikr_vercel_export"),
    ),
}


ACCEPTED_CONSUMPTION_LANES: tuple[ConsumptionLane, ...] = (
    ConsumptionLane(
        "agentops_artifact_build",
        "Disposable Agent Ops artifact build",
        "agentops_generator",
    ),
    ConsumptionLane("on_this_day", "On This Day / calendar", "suite_ui"),
    ConsumptionLane("signals", "Signals", "signals_ui"),
    ConsumptionLane("rag", "RAG", "rag"),
    ConsumptionLane("annotation", "Annotation", "annotation"),
    ConsumptionLane("whis", "Whis", "matrix_whis_rag"),
    ConsumptionLane("obsidian_search", "Obsidian search", "obsidian", status="planned"),
)


SOURCE_LANE_ALIASES: dict[str, dict[str, str]] = {
    "agentops": {},
    "aichats": {
        "ai_chat": "chatgpt_web",
    },
    "communications": {
        "matrix_element": "whis",
        "media_refs": "whis",
        "whis_agent": "whis",
    },
    "finances": {
        "unionbank_backfill": "union_bank",
        "unionbank_liteparse": "union_bank",
        "phonepe_liteparse": "phonepe",
    },
    "gmail": {
        "gmail_pull": "gmail_api",
        "gmail": "gmail_api",
    },
    "media": {
        # media_library / pratikr_proof are first-class accepted lanes
    },

    "meetings": {
        "meeting_bric": "desktop_meetings",
        "screen_recordings": "desktop_meetings",
        "transcripts": "manual_meetings",
    },
    "notes": {
        "image_scan": "handwritten",
        "notes_ocr": "handwritten",
    },
    "switchboard": {
        "switchboard_task_ledger": "task_ledger",
        "actions": "task_ledger",
        "git": "task_ledger",
    },
    "x": {
        "x_fx_recapture": "x_scraper",
        "twit_db": "x_scraper",
        "screenshot_store": "x_scraper",
    },
    "youtube": {
        "youtube": "youtube_takeout",
        "public_data": "youtube_takeout",
    },
}


def accepted_source_lane_ids(table: str) -> set[str]:
    return {lane.lane_id for lane in ACCEPTED_SOURCE_LANES.get(table, ())}


def accepted_consumption_lane_ids(*, include_planned: bool = True) -> set[str]:
    return {
        lane.lane_id
        for lane in ACCEPTED_CONSUMPTION_LANES
        if include_planned or lane.status == "active"
    }
