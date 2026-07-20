"""Explicit per-lane normalization into exact typed Child fields."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit, urlunsplit

from backend.projection.contracts import canonical_json

from .contracts import CollectorContractError, NormalizedRecord
from .registry import LaneSpec


_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_LOCAL_PATH_RE = re.compile(
    r"^(?:file:|~[/\\]|/(?:Users|home|private|tmp|var|opt|etc)/|[A-Za-z]:[/\\])",
    re.IGNORECASE,
)
_PATH_KEYS = {"source_path", "file_path", "local_path", "absolute_path", "filesystem_path"}
_PRIVACY_RANK = {"private": 0, "internal": 1, "public_safe": 2}


def _text(value: Any, *, required: bool = False, limit: int = 100_000) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise CollectorContractError("required text field is empty")
    if "\x00" in text:
        raise CollectorContractError("text contains a NUL byte")
    return text[:limit]


def _integer(value: Any, *, minimum: int | None = None) -> int:
    if isinstance(value, bool):
        raise CollectorContractError("boolean is not an integer field")
    try:
        result = int(value or 0)
    except (TypeError, ValueError) as exc:
        raise CollectorContractError(f"invalid integer: {value!r}") from exc
    if minimum is not None and result < minimum:
        raise CollectorContractError(f"integer must be at least {minimum}")
    return result


def _object(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise CollectorContractError("expected an object")
    return json.loads(canonical_json(value))


def _array(value: Any) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise CollectorContractError("expected an array")
    return json.loads(canonical_json(value))


def _timestamp(value: Any, field: str) -> datetime:
    text = _text(value, required=True, limit=80)
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        text += "T00:00:00Z"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CollectorContractError(f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CollectorContractError(f"{field} must include a timezone")
    return parsed.astimezone(UTC)


def _safe_url(value: Any) -> str:
    text = _text(value, limit=2048)
    if not text:
        return ""
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise CollectorContractError("URL must use http or https with a hostname")
    host = parsed.hostname.lower()
    port = f":{parsed.port}" if parsed.port else ""
    path = parsed.path or "/"
    return urlunsplit((parsed.scheme.lower(), host + port, path, "", ""))


def _check_no_local_paths(value: Any, *, key: str = "") -> None:
    if isinstance(value, Mapping):
        for child_key, child in value.items():
            normalized_key = str(child_key).strip().lower()
            if normalized_key in _PATH_KEYS and _text(child):
                raise CollectorContractError(
                    f"absolute/local source path field is forbidden: {normalized_key}"
                )
            _check_no_local_paths(child, key=normalized_key)
        return
    if isinstance(value, (list, tuple)):
        for child in value:
            _check_no_local_paths(child, key=key)
        return
    if isinstance(value, str) and _LOCAL_PATH_RE.search(value.strip()):
        raise CollectorContractError("absolute local source paths are forbidden")


def _common(
    spec: LaneSpec,
    raw: Mapping[str, Any],
    observed_at: datetime,
    typed: Mapping[str, Any],
    *,
    payload: Mapping[str, Any] | None = None,
    title: str = "",
    summary: str = "",
    body_text: str = "",
) -> NormalizedRecord:
    source_id = _text(
        raw.get("source_record_id") or raw.get("id"), required=True, limit=500
    )
    event_at = _timestamp(raw.get("event_at"), "event_at")
    privacy = _text(raw.get("privacy_level") or spec.privacy_default, required=True, limit=20)
    if privacy not in _PRIVACY_RANK:
        raise CollectorContractError("invalid privacy_level")
    if _PRIVACY_RANK[privacy] > _PRIVACY_RANK[spec.privacy_default]:
        raise CollectorContractError(
            f"privacy {privacy!r} is broader than lane default {spec.privacy_default!r}"
        )
    version_value = raw.get("source_version")
    version = None if version_value in (None, "") else _integer(version_value, minimum=1)
    original = _object(payload if payload is not None else raw)
    _check_no_local_paths(original)
    is_tombstone = bool(raw.get("deleted") or raw.get("is_tombstone"))
    resolved_title = _text(title or raw.get("title") or f"{spec.lane} {source_id}", required=True, limit=500)
    return NormalizedRecord(
        source_record_id=source_id,
        requested_version=version,
        event_at=event_at,
        observed_at=observed_at,
        privacy_level=privacy,  # type: ignore[arg-type]
        title=resolved_title,
        summary=_text(summary or raw.get("summary"), limit=4000),
        body_text=_text(body_text or raw.get("body_text"), limit=250_000),
        original_payload=original,
        typed=dict(typed),
        is_tombstone=is_tombstone,
    )


def adapt_x(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    post_text = _text(raw.get("post_text") or raw.get("text"), limit=100_000)
    return _common(spec, raw, observed_at, {
        "author_handle": _text(raw.get("author_handle"), limit=200),
        "post_text": post_text,
        "conversation_id": _text(raw.get("conversation_id"), limit=500),
        "metrics": _object(raw.get("metrics")),
    }, title=_text(raw.get("title") or post_text[:100]), summary=post_text[:1000], body_text=post_text)


def adapt_meetings(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    source_id = _text(raw.get("source_record_id") or raw.get("id"), required=True)
    transcript = _text(raw.get("transcript_text"), limit=250_000)
    subject = _text(raw.get("subject") or raw.get("title") or source_id, required=True)
    return _common(spec, raw, observed_at, {
        "source_meeting_id": source_id,
        "subject": subject,
        "transcript_text": transcript,
        "duration_seconds": _integer(raw.get("duration_seconds"), minimum=0),
        "artifact_manifest": _object(raw.get("artifact_manifest")),
    }, title=subject, summary=transcript[:1000], body_text=transcript)


def adapt_media(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    digest = _text(raw.get("original_sha256"), required=True, limit=64).lower()
    if not _SHA_RE.fullmatch(digest):
        raise CollectorContractError("original_sha256 must be lowercase SHA-256")
    kind = _text(raw.get("media_kind") or "media", required=True, limit=80).lower()
    return _common(spec, raw, observed_at, {
        "media_kind": kind,
        "mime_type": _text(raw.get("mime_type"), limit=200),
        "original_sha256": digest,
        "size_bytes": _integer(raw.get("size_bytes"), minimum=0),
        "dimensions": _object(raw.get("dimensions")),
    }, title=_text(raw.get("title") or f"{kind} {digest[:12]}"), summary=_text(raw.get("summary") or raw.get("mime_type")))


def adapt_finances(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    event_at = _timestamp(raw.get("event_at"), "event_at")
    currency = _text(raw.get("currency") or "INR", required=True, limit=3).upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise CollectorContractError("currency must be a three-letter code")
    description = _text(raw.get("description_text") or raw.get("description"), required=True)
    return _common(spec, raw, observed_at, {
        "transaction_date": event_at.date().isoformat(),
        "description_text": description,
        "amount_minor": _integer(raw.get("amount_minor")),
        "currency": currency,
        "account_ref": _text(raw.get("account_ref"), limit=200),
    }, title=description[:200], summary=f"{currency} {_integer(raw.get('amount_minor'))}")


def adapt_gmail(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    message_id = _text(raw.get("message_id") or raw.get("source_record_id") or raw.get("id"), required=True)
    subject = _text(raw.get("subject"), limit=1000)
    snippet = _text(raw.get("snippet"), limit=10_000)
    return _common(spec, raw, observed_at, {
        "message_id": message_id,
        "thread_id": _text(raw.get("thread_id"), limit=500),
        "subject": subject,
        "from_address": _text(raw.get("from_address"), limit=1000),
        "snippet": snippet,
        "labels": _array(raw.get("labels")),
    }, title=subject or f"Gmail {message_id}", summary=snippet, body_text=_text(raw.get("body_text"), limit=250_000))


def adapt_communications(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    event_id = _text(raw.get("event_id") or raw.get("source_record_id") or raw.get("id"), required=True)
    conversation_id = _text(raw.get("conversation_id"), required=True)
    body = _text(raw.get("body_text") or raw.get("body"), limit=250_000)
    return _common(spec, raw, observed_at, {
        "conversation_id": conversation_id,
        "event_id": event_id,
        "sender": _text(raw.get("sender"), limit=500),
        "message_type": _text(raw.get("message_type") or "m.text", required=True, limit=100),
        "body_text": body,
        "attachments": _array(raw.get("attachments")),
    }, title=_text(raw.get("title") or f"Message {event_id}"), summary=body[:1000], body_text=body)


def adapt_switchboard(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    origin = _text(raw.get("origin"), required=True, limit=40)
    if origin not in {"agentops", "api", "database"}:
        raise CollectorContractError(
            "Switchboard control events must originate from Agent Ops, API, or database"
        )
    event_type = _text(raw.get("control_event_type"), required=True, limit=100).lower()
    subject = _text(raw.get("subject_key"), required=True, limit=500)
    return _common(spec, raw, observed_at, {
        "control_event_type": event_type,
        "subject_key": subject,
        "actor": _text(raw.get("actor"), limit=300),
        "status_from": _text(raw.get("status_from"), limit=100),
        "status_to": _text(raw.get("status_to"), limit=100),
        "details": _object(raw.get("details")),
    }, title=_text(raw.get("title") or f"{event_type}: {subject}"), summary=_text(raw.get("summary") or raw.get("status_to")))


def adapt_articles(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    title = _text(raw.get("title"), required=True)
    body = _text(raw.get("article_text") or raw.get("body_text"), limit=250_000)
    published = raw.get("published_at")
    return _common(spec, raw, observed_at, {
        "canonical_url": _safe_url(raw.get("canonical_url")),
        "author": _text(raw.get("author"), limit=1000),
        "article_text": body,
        "published_at": _timestamp(published, "published_at") if published else None,
    }, title=title, summary=_text(raw.get("summary") or body[:1000]), body_text=body)


def adapt_maps(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    key = _text(raw.get("map_key") or raw.get("source_record_id") or raw.get("id"), required=True)
    subject = _text(raw.get("subject") or raw.get("title") or key)
    return _common(spec, raw, observed_at, {
        "map_key": key,
        "subject": subject,
        "geo_scope": _text(raw.get("geo_scope"), limit=1000),
        "annotations": _array(raw.get("annotations")),
    }, title=subject, summary=_text(raw.get("summary") or raw.get("geo_scope")))


def adapt_charts(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    key = _text(raw.get("chart_key") or raw.get("source_record_id") or raw.get("id"), required=True)
    subject = _text(raw.get("subject") or raw.get("title") or key)
    return _common(spec, raw, observed_at, {
        "chart_key": key,
        "subject": subject,
        "chart_type": _text(raw.get("chart_type"), limit=200),
        "series": _array(raw.get("series")),
    }, title=subject, summary=_text(raw.get("summary") or raw.get("chart_type")))


def adapt_youtube(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    video_id = _text(raw.get("video_id") or raw.get("source_record_id") or raw.get("id"), required=True)
    title = _text(raw.get("title") or f"YouTube {video_id}")
    return _common(spec, raw, observed_at, {
        "video_id": video_id,
        "channel_id": _text(raw.get("channel_id"), limit=500),
        "title": title,
        "watch_action": _text(raw.get("watch_action") or "observed", required=True, limit=100),
    }, title=title, summary=_text(raw.get("summary") or raw.get("watch_action")))


def _safe_web_properties(value: Any) -> dict[str, Any]:
    properties = _object(value)
    safe: dict[str, Any] = {}
    for key, item in properties.items():
        lowered = key.lower()
        if any(token in lowered for token in ("prompt", "message", "content", "password", "secret", "token", "email", "phone", "query")):
            safe[key[:80]] = "[redacted]"
        elif item is None or isinstance(item, (bool, int, float)):
            safe[key[:80]] = item
        else:
            safe[key[:80]] = _text(item, limit=200)
    return safe


def adapt_webs(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    event_name = _text(raw.get("event_name") or raw.get("name"), required=True, limit=100).lower()
    page = urlsplit(_safe_url(raw.get("page_url"))) if raw.get("page_url") else None
    referrer = urlsplit(_safe_url(raw.get("referrer"))) if raw.get("referrer") else None
    page_host = (page.hostname or "").lower() if page else _text(raw.get("page_host"), limit=253).lower()
    page_path = (page.path or "/") if page else _text(raw.get("page_path") or "/", limit=2000)
    if "?" in page_path or "#" in page_path:
        page_path = urlsplit(page_path).path or "/"
    referrer_host = (referrer.hostname or "").lower() if referrer else _text(raw.get("referrer_host"), limit=253).lower()
    raw_properties = _object(raw.get("properties"))
    # pratikr.com's durable export keeps server observations at the event
    # top level.  Fold the approved private analytics fields into the Child
    # properties object while retaining their separate meanings.
    for key in ("ip_address", "user_agent", "vercel_id"):
        if raw.get(key) not in (None, ""):
            raw_properties[key] = raw[key]
    raw_geo = raw.get("geo")
    if isinstance(raw_geo, Mapping):
        for source_key, target_key in (
            ("country", "geo_country"),
            ("region", "geo_region"),
            ("city", "geo_city"),
            ("timezone", "geo_timezone"),
        ):
            if raw_geo.get(source_key) not in (None, ""):
                raw_properties[target_key] = raw_geo[source_key]
    visitor = _text(raw.get("visitor_id") or raw_properties.get("anonymous_visitor_id") or "anonymous", limit=1000)
    visitor_hash = hashlib.sha256(visitor.encode("utf-8")).hexdigest()
    properties = _safe_web_properties(raw_properties)
    normalized_identity = dict(raw)
    normalized_identity["source_record_id"] = (
        raw.get("source_record_id") or raw.get("event_id") or raw.get("id")
    )
    normalized_identity["event_at"] = (
        raw.get("event_at") or raw.get("client_timestamp") or raw.get("received_at")
    )
    safe_payload = {
        "source_record_id": normalized_identity["source_record_id"],
        "event_at": normalized_identity["event_at"],
        "source_version": raw.get("source_version"),
        "privacy_level": raw.get("privacy_level") or spec.privacy_default,
        "event_name": event_name,
        "page_host": page_host,
        "page_path": page_path,
        "referrer_host": referrer_host,
        "visitor_hash": visitor_hash,
        "properties": properties,
        "deleted": bool(raw.get("deleted") or raw.get("is_tombstone")),
    }
    return _common(spec, normalized_identity, observed_at, {
        "event_name": event_name,
        "page_path": page_path,
        "page_host": page_host,
        "referrer_host": referrer_host,
        "visitor_hash": visitor_hash,
        "properties": properties,
    }, payload=safe_payload, title=_text(raw.get("title") or f"{event_name} · {page_path}"), summary=_text(raw.get("summary") or page_host))


def adapt_aichats(spec: LaneSpec, raw: Mapping[str, Any], observed_at: datetime) -> NormalizedRecord:
    if raw.get("is_new_session") is not True or raw.get("historical_export"):
        raise CollectorContractError(
            "AI chat collector accepts only explicitly new sessions, never historical exports"
        )
    session_id = _text(raw.get("session_id"), required=True)
    message_id = _text(raw.get("message_id") or raw.get("source_record_id") or raw.get("id"), required=True)
    role = _text(raw.get("role"), required=True, limit=20).lower()
    if role not in {"user", "assistant", "system", "tool"}:
        raise CollectorContractError("invalid AI chat role")
    content = _text(raw.get("content_text"), limit=250_000)
    input_tokens = _integer(raw.get("input_tokens"), minimum=0)
    output_tokens = _integer(raw.get("output_tokens"), minimum=0)
    total_tokens = _integer(raw.get("total_tokens"), minimum=0)
    if total_tokens < input_tokens + output_tokens:
        raise CollectorContractError("AI chat total_tokens cannot be lower than input plus output")
    normalized_identity = dict(raw)
    normalized_identity["source_record_id"] = f"{spec.source_lane_id}:{session_id}:{message_id}"
    return _common(spec, normalized_identity, observed_at, {
        "session_id": session_id,
        "message_id": message_id,
        "parent_message_id": _text(raw.get("parent_message_id") or raw.get("parent_id"), limit=500),
        "role": role,
        "model": _text(raw.get("model"), limit=500),
        "content_text": content,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }, payload=raw, title=_text(raw.get("title") or f"{role} message {message_id}"), summary=content[:1000], body_text=content)


Adapter = Callable[[LaneSpec, Mapping[str, Any], datetime], NormalizedRecord]
ADAPTERS: dict[str, Adapter] = {
    "x": adapt_x,
    "meetings": adapt_meetings,
    "media": adapt_media,
    "finances": adapt_finances,
    "gmail": adapt_gmail,
    "communications": adapt_communications,
    "switchboard": adapt_switchboard,
    "articles": adapt_articles,
    "maps": adapt_maps,
    "charts": adapt_charts,
    "youtube": adapt_youtube,
    "website_events": adapt_webs,
    "aichats": adapt_aichats,
}


def adapt_record(
    spec: LaneSpec,
    raw: Mapping[str, Any],
    observed_at: datetime,
) -> NormalizedRecord:
    try:
        adapter = ADAPTERS[spec.lane]
    except KeyError as exc:  # pragma: no cover - closed registry invariant
        raise CollectorContractError(f"collector adapter missing for {spec.lane}") from exc
    return adapter(spec, raw, observed_at)
