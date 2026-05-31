"""Git-safe AI conversation ingestion manifest helpers."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError


RAW_PAYLOAD_KEYS = frozenset({"raw_text", "content", "body", "transcript", "messages", "text"})
CHAT_RECORD_TYPES = frozenset({"chat", "conversation", "ai_conversation"})
SIDECAR_RECORD_TYPES = frozenset({"sidecar", "metadata", "asset", "attachment", "index", "manifest"})
DEFAULT_PARSER_VERSION = "p3-b04-ai-conversation-ingest-v1"


def build_ai_conversation_ingest_manifest(
    export_refs: Sequence[str | Mapping[str, Any]],
    conversation_rows: Sequence[Mapping[str, Any]],
    *,
    provider: str,
    project_id: str,
    source_policy_decision: Mapping[str, Any],
    parser_version: str = DEFAULT_PARSER_VERSION,
    privacy_mode: str = "source_policy_ref_only",
) -> dict[str, Any]:
    """Return a git-safe manifest from supplied export refs and metadata rows only."""
    provider = _required_slug(provider, "provider")
    project_id = _required_slug(project_id, "project_id")
    parser_version = _required_text(parser_version, "parser_version")
    privacy_mode = _required_text(privacy_mode, "privacy_mode")
    refs = _normalize_refs(export_refs)
    decision = _validate_policy_decision(source_policy_decision)

    parsed_rows: list[dict[str, str]] = []
    rejected = 0
    blocked = 0
    for row in conversation_rows:
        raw_key = _raw_payload_key(row)
        if raw_key:
            blocked += 1
            continue
        if not _is_chat_row(row):
            rejected += 1
            continue
        parsed_rows.append(_parse_chat_row(row))

    if parsed_rows and not decision["allowed"]:
        raise SourceRegistryError("source policy decision must allow supplied source refs before ingest")

    ingested_rows = parsed_rows if decision["allowed"] else []
    if parsed_rows and not ingested_rows:
        raise SourceRegistryError("zero-ingest is invalid when parseable rows exist")

    timestamps = sorted(row["timestamp"] for row in ingested_rows if row["timestamp"])
    lineage_refs = tuple(dict.fromkeys((*refs, *decision["source_refs"], *decision["lineage_refs"])))
    return {
        "provider": provider,
        "project_id": project_id,
        "counts": {
            "discovered": len(conversation_rows),
            "parsed": len(parsed_rows),
            "rejected": rejected,
            "blocked": blocked,
            "ingested": len(ingested_rows),
        },
        "earliest_timestamp": timestamps[0] if timestamps else None,
        "latest_timestamp": timestamps[-1] if timestamps else None,
        "parser_version": parser_version,
        "lineage_hash": _lineage_hash(provider, project_id, parser_version, lineage_refs, ingested_rows),
        "lineage_refs": list(lineage_refs),
        "privacy_mode": privacy_mode,
        "source_policy_ref": decision["policy_ref"],
        "conversation_refs": [row["conversation_ref"] for row in ingested_rows],
    }


def _validate_policy_decision(decision: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(decision, Mapping):
        raise SourceRegistryError("source_policy_decision is required")
    source_refs = _tuple_text(decision.get("source_refs") or decision.get("allowed_source_refs") or ())
    if not source_refs:
        raise SourceRegistryError("source policy decision must include allowed source refs")
    bad_refs = [ref for ref in source_refs if not re.match(r"^source_[A-Za-z0-9][A-Za-z0-9._-]{2,}$", ref)]
    if bad_refs:
        raise SourceRegistryError(f"source policy refs must be Suite source ids: {', '.join(bad_refs)}")
    allowed = bool(decision.get("allowed"))
    return {
        "allowed": allowed,
        "source_refs": source_refs,
        "lineage_refs": _tuple_text(decision.get("lineage_refs") or ()),
        "policy_ref": _policy_ref(decision, source_refs),
    }


def _parse_chat_row(row: Mapping[str, Any]) -> dict[str, str]:
    conversation_id = _first_text(row, "conversation_id", "chat_id", "id", "session_id")
    if not conversation_id:
        raise SourceRegistryError("chat row missing conversation id")
    timestamp = _first_text(row, "created_at", "updated_at", "timestamp", "last_message_at")
    title = _first_text(row, "title", "name")
    return {
        "conversation_ref": f"ai-conversation:{_slug(conversation_id)}",
        "timestamp": timestamp,
        "title_hash": _hash_text(title) if title else "",
    }


def _normalize_refs(export_refs: Sequence[str | Mapping[str, Any]]) -> tuple[str, ...]:
    refs = []
    for item in export_refs:
        if isinstance(item, Mapping):
            ref = _first_text(item, "source_ref", "export_ref", "session_ref", "ref", "id")
            _reject_raw_payload(item)
        else:
            ref = str(item).strip()
        if ref:
            refs.append(ref)
    unique = tuple(dict.fromkeys(refs))
    if not unique:
        raise SourceRegistryError("at least one export or session ref is required")
    return unique


def _is_chat_row(row: Mapping[str, Any]) -> bool:
    record_type = _first_text(row, "record_type", "type", "kind").lower().replace("-", "_")
    if record_type in SIDECAR_RECORD_TYPES:
        return False
    if record_type:
        return record_type in CHAT_RECORD_TYPES
    return bool(_first_text(row, "conversation_id", "chat_id", "session_id"))


def _raw_payload_key(value: Any) -> str:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and _has_payload(item):
                return str(key)
            nested = _raw_payload_key(item)
            if nested:
                return nested
    elif isinstance(value, (list, tuple)):
        for item in value:
            nested = _raw_payload_key(item)
            if nested:
                return nested
    return ""


def _reject_raw_payload(value: Any) -> None:
    key = _raw_payload_key(value)
    if key:
        raise SourceRegistryError(f"raw transcript/content field is not allowed: {key}")


def _has_payload(value: Any) -> bool:
    if value in (None, "", (), [], {}):
        return False
    return True


def _first_text(source: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        text = _optional_text(source.get(key))
        if text:
            return text
    return ""


def _optional_text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _tuple_text(values: Sequence[Any]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


def _required_text(value: str, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise SourceRegistryError(f"{name} is required")
    return text


def _required_slug(value: str, name: str) -> str:
    return _slug(_required_text(value, name))


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._").lower() or "ref"


def _policy_ref(decision: Mapping[str, Any], source_refs: Sequence[str]) -> str:
    ref = _first_text(decision, "decision_ref", "policy_ref", "approval_ref")
    return ref or f"source-policy:{_hash_text('|'.join(source_refs))[:16]}"


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _lineage_hash(
    provider: str, project_id: str, parser_version: str, refs: Sequence[str], rows: Sequence[Mapping[str, str]]
) -> str:
    parts = [provider, project_id, parser_version, *refs]
    parts.extend(f"{row['conversation_ref']}@{row['timestamp']}#{row['title_hash']}" for row in rows)
    return f"sha256:{_hash_text('|'.join(parts))}"
