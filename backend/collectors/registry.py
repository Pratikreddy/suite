"""Closed collector-lane registry matching migration 0006 exactly."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class LaneSpec:
    lane: str
    table: str
    id_column: str
    row_type: str
    source_lane_id: str
    source_system: str
    default_provider: str
    privacy_default: str
    row_type_registry_id: uuid.UUID
    source_lane_registry_id: uuid.UUID
    typed_columns: tuple[str, ...]
    json_columns: frozenset[str] = frozenset()
    array_columns: frozenset[str] = frozenset()


def _u(value: str) -> uuid.UUID:
    return uuid.UUID(value)


LANES: dict[str, LaneSpec] = {
    "x": LaneSpec("x", "x", "x_id", "post", "x_scraper", "x", "x_scraper", "internal", _u("dae6a65d-ab12-57da-9d95-4c5dd7d60297"), _u("d99c6f38-1e39-50d6-8bd8-0c81cc360d97"), ("author_handle", "post_text", "conversation_id", "metrics"), frozenset({"metrics"})),
    "meetings": LaneSpec("meetings", "meetings", "meeting_id", "meeting", "desktop_meetings", "meetings", "meeting_capture", "private", _u("e15f2646-543f-5329-b4d7-5502c89426be"), _u("65e4bc56-49d2-5fc4-afb2-55ea6c9a2fcb"), ("source_meeting_id", "subject", "transcript_text", "duration_seconds", "artifact_manifest"), frozenset({"artifact_manifest"})),
    "media": LaneSpec("media", "media", "media_id", "media", "local_media", "media", "media_intake", "private", _u("e9dbe093-2792-5241-b94f-e13606673b3e"), _u("b0bdf5f3-0b17-5d01-b89f-5f3b709fd350"), ("media_kind", "mime_type", "original_sha256", "size_bytes", "dimensions"), frozenset({"dimensions"})),
    "finances": LaneSpec("finances", "finances", "finance_id", "transaction", "union_bank", "finances", "union_bank", "private", _u("bbcbd7ce-bc03-528f-b204-750c8f4ba480"), _u("183ed29e-311c-55d6-a7a2-6b4d43889220"), ("transaction_date", "description_text", "amount_minor", "currency", "account_ref")),
    "gmail": LaneSpec("gmail", "gmail", "gmail_id", "message", "gmail_api", "gmail", "gmail_api", "private", _u("6bed2761-0ca1-58b7-b1af-32d7885f4358"), _u("e3a027fc-bbe1-55ef-80ef-bed0d6a75584"), ("message_id", "thread_id", "subject", "from_address", "snippet", "labels"), array_columns=frozenset({"labels"})),
    "communications": LaneSpec("communications", "communications", "communication_id", "message", "matrix", "communications", "matrix_api", "private", _u("956d379f-c19a-5723-a8f8-34c7e0b6cf2a"), _u("de529aee-c292-57fe-9dd4-32b87ff99971"), ("conversation_id", "event_id", "sender", "message_type", "body_text", "attachments"), array_columns=frozenset({"attachments"})),
    "switchboard": LaneSpec("switchboard", "switchboard", "switchboard_id", "control_event", "agentops_control", "switchboard", "agentops_api", "internal", _u("4e5c7a14-bef0-5570-91ff-300be685276b"), _u("e55a0472-c908-597e-9cb5-69a27739e97e"), ("control_event_type", "subject_key", "actor", "status_from", "status_to", "details"), frozenset({"details"})),
    "articles": LaneSpec("articles", "articles", "article_id", "article", "article_intake", "articles", "article_intake", "public_safe", _u("074b49bc-5e33-589c-b0e8-67447def5a09"), _u("8cf7a657-ba32-541e-babe-dd1ce1a9196c"), ("canonical_url", "author", "article_text", "published_at")),
    "maps": LaneSpec("maps", "maps", "map_id", "map", "map_intake", "maps", "map_intake", "public_safe", _u("f80a0b7b-8fa1-5377-b8f2-3d9ba3e86c12"), _u("757266d3-4b5e-5d79-9d7d-e102cf411663"), ("map_key", "subject", "geo_scope", "annotations"), array_columns=frozenset({"annotations"})),
    "charts": LaneSpec("charts", "charts", "chart_id", "chart", "chart_intake", "charts", "chart_intake", "public_safe", _u("fc2a6645-3ca9-59de-bcf3-1d0c2009832f"), _u("9d72c76c-2741-5dd0-9cd1-b093595651fd"), ("chart_key", "subject", "chart_type", "series"), array_columns=frozenset({"series"})),
    "youtube": LaneSpec("youtube", "youtube", "youtube_id", "video", "youtube_watch_history", "youtube", "google_takeout", "private", _u("5fa9b2c4-55b5-5542-9599-772e50e8d590"), _u("9326bbc1-51fd-552e-9137-64a9ce9b3a7e"), ("video_id", "channel_id", "title", "watch_action")),
    "website_events": LaneSpec("website_events", "website_events", "website_event_id", "event", "pratikr_web", "pratikr_web", "pratikr_events_api", "private", _u("53668da0-333c-5537-9107-abed0dc30505"), _u("46705f40-0082-5248-a862-eb2af9627eb4"), ("event_name", "page_path", "page_host", "referrer_host", "visitor_hash", "properties"), frozenset({"properties"})),
    "aichats": LaneSpec("aichats", "aichats", "aichat_id", "message", "codex_local", "aichats", "new_session_stream", "private", _u("09af36fd-96d1-51d4-ba76-280cc30e851e"), _u("59395a36-447c-5258-bf4f-46d9ec92f55c"), ("session_id", "message_id", "parent_message_id", "role", "model", "content_text", "input_tokens", "output_tokens", "total_tokens")),
}


def lane_spec(lane: str) -> LaneSpec:
    try:
        return LANES[lane]
    except KeyError as exc:
        raise ValueError(f"unsupported collector lane: {lane!r}") from exc
