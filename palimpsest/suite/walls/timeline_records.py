"""Metadata-only Palimpsest timeline row builders."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls.timeline_spine import normalize_timeline_row


RAW_PAYLOAD_KEYS = frozenset(
    {"raw_text", "content", "body", "transcript", "transcript_text", "messages", "message_text", "text", "media", "binary_media", "audio", "video", "image", "screenshot"}
)
SAFE_PRIVACY = frozenset({"public", "internal", "manager_private", "manager-private", "private", "private_default", "restricted", "blocked"})
SAFE_HEALTH = frozenset({"ready", "partial", "unverified", "blocked", "archived", "metadata_only", "safe_indexed"})


def build_meeting_timeline_row(*, meeting_id: str, source_ref: str, event_at: str, captured_at: str, ingested_at: str, lineage_refs: Sequence[str], privacy: str, data_health: str, metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Meeting row: event_at=recording time, captured_at=extraction time."""
    return _row(
        "meeting",
        "palimpsest-meeting",
        (f"meeting:{_required(meeting_id, 'meeting_id')}", _required(source_ref, "source_ref")),
        event_at,
        captured_at,
        ingested_at,
        lineage_refs,
        privacy,
        data_health,
        {"meeting_id": meeting_id, **_metadata(metadata)},
    )


def build_x_tweet_timeline_row(*, tweet_id: str, tweet_url: str, event_at: str, captured_at: str, ingested_at: str, comment_count: int, lineage_refs: Sequence[str], privacy: str, data_health: str, metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One row per tweet; comments are counted, not embedded."""
    return _row(
        "x_tweet",
        "x-scraper",
        (f"x-tweet:{_required(tweet_id, 'tweet_id')}", _required(tweet_url, "tweet_url")),
        event_at,
        captured_at,
        ingested_at,
        lineage_refs,
        privacy,
        data_health,
        {"tweet_id": tweet_id, "comment_count": _count(comment_count, "comment_count"), **_metadata(metadata)},
    )


def build_x_comment_timeline_row(*, comment_id: str, tweet_id: str, tweet_event_at: str, captured_at: str, ingested_at: str, lineage_refs: Sequence[str], privacy: str, data_health: str, comment_event_at: str | None = None, metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One row per comment; missing comment time is explicitly marked."""
    event_at = _text(comment_event_at) or _required(tweet_event_at, "tweet_event_at")
    return _row(
        "x_comment",
        "x-scraper",
        (f"x-comment:{_required(comment_id, 'comment_id')}", f"x-tweet:{_required(tweet_id, 'tweet_id')}"),
        event_at,
        captured_at,
        ingested_at,
        lineage_refs,
        privacy,
        data_health,
        {"comment_id": comment_id, "tweet_id": tweet_id, "event_at_inferred_from_tweet": not _text(comment_event_at), **_metadata(metadata)},
    )


def build_ai_chat_timeline_row(*, provider: str, source_lane: str, conversation_id: str, event_at: str, captured_at: str, ingested_at: str, turn_count: int, lineage_refs: Sequence[str], privacy: str, data_health: str, metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Common row id shape across GPT/OpenAI/Claude web/local lanes."""
    provider_slug = _slug(_required(provider, "provider"))
    lane_slug = _slug(_required(source_lane, "source_lane"))
    conversation_ref = f"ai-chat:{provider_slug}:{lane_slug}:{_slug(_required(conversation_id, 'conversation_id'))}"
    return _row(
        "ai_chat",
        f"ai-chat-{provider_slug}-{lane_slug}",
        (conversation_ref,),
        event_at,
        captured_at,
        ingested_at,
        lineage_refs,
        privacy,
        data_health,
        {"provider": provider_slug, "source_lane": lane_slug, "conversation_id": conversation_id, "conversation_ref": conversation_ref, "turn_count": _count(turn_count, "turn_count"), **_metadata(metadata)},
    )


def build_project_tree_sync_timeline_row(*, sync_id: str, source_project_id: str, source_root_id: str, target_project_id: str, target_root_id: str, synced_at: str, captured_at: str, ingested_at: str, lineage_refs: Sequence[str], privacy: str, data_health: str, metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One-button Switchboard/Agent Ops tree sync row."""
    meta = {
        "sync_id": _required(sync_id, "sync_id"),
        "source_project_id": _required(source_project_id, "source_project_id"),
        "source_root_id": _required(source_root_id, "source_root_id"),
        "target_project_id": _required(target_project_id, "target_project_id"),
        "target_root_id": _required(target_root_id, "target_root_id"),
        "synced_at": _required(synced_at, "synced_at"),
        **_metadata(metadata),
    }
    return _row(
        "project_tree_sync",
        "suite-tree-sync",
        (f"project:{meta['source_project_id']}", f"root:{meta['source_root_id']}", f"project:{meta['target_project_id']}", f"root:{meta['target_root_id']}"),
        synced_at,
        captured_at,
        ingested_at,
        lineage_refs,
        privacy,
        data_health,
        meta,
    )


def _row(data_type: str, source_system: str, source_refs: Sequence[str], event_at: str, captured_at: str, ingested_at: str, lineage_refs: Sequence[str], privacy: str, data_health: str, metadata: Mapping[str, Any]) -> dict[str, Any]:
    refs = _refs(source_refs, "source_refs")
    normalized = normalize_timeline_row(
        {
            "project_id": "palimpsest",
            "source_system": _required(source_system, "source_system"),
            "source_ref": refs[0],
            "data_type": _required(data_type, "data_type"),
            "event_at": _required(event_at, "event_at"),
            "captured_at": _required(captured_at, "captured_at"),
            "ingested_at": _required(ingested_at, "ingested_at"),
            "lineage_refs": _refs(lineage_refs, "lineage_refs"),
            "privacy": _privacy(privacy),
            "data_health": _health(data_health),
            "tags": [_slug(data_type)],
            "metadata": _metadata(metadata),
        }
    )
    return {
        "timeline_id": normalized.timeline_id,
        "schema_version": "palimpsest-timeline-row-v1",
        "project_id": normalized.project_id,
        "source_system": normalized.source_system,
        "source_ref": normalized.source_ref,
        "source_refs": list(refs),
        "data_type": normalized.data_type,
        "event_at": normalized.event_at,
        "captured_at": normalized.captured_at,
        "ingested_at": normalized.ingested_at,
        "lineage_refs": list(normalized.lineage_refs),
        "privacy": normalized.privacy,
        "data_health": normalized.data_health,
        "tags": list(normalized.tags),
        "metadata": dict(normalized.metadata),
    }


def _metadata(value: Mapping[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise SourceRegistryError("metadata must be a mapping")
    _reject_raw_payload(value)
    return dict(value)


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and item not in (None, "", (), [], {}):
                raise SourceRegistryError(f"raw timeline payload field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _refs(values: Sequence[str], name: str) -> tuple[str, ...]:
    refs = tuple(dict.fromkeys(_text(value) for value in values if _text(value)))
    if not refs:
        raise SourceRegistryError(f"{name} must include at least one ref")
    return refs


def _privacy(value: str) -> str:
    privacy = _required(value, "privacy").lower().replace("-", "_")
    if privacy not in SAFE_PRIVACY:
        raise SourceRegistryError(f"invalid privacy: {value}")
    return privacy


def _health(value: str) -> str:
    health = _required(value, "data_health").lower().replace("-", "_")
    if health not in SAFE_HEALTH:
        raise SourceRegistryError(f"invalid data_health: {value}")
    return health


def _count(value: int, name: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise SourceRegistryError(f"{name} must be a non-negative integer") from None
    if number < 0:
        raise SourceRegistryError(f"{name} must be a non-negative integer")
    return number


def _required(value: Any, name: str) -> str:
    text = _text(value)
    if not text:
        raise SourceRegistryError(f"{name} is required")
    return text


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._").lower() or "ref"
