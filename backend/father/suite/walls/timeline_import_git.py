"""Metadata-only Switchboard Git event bridge for Palimpsest timeline rows."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls.timeline_spine import normalize_timeline_row


DEFAULT_SOURCE_SYSTEM = "switchboard-git"
RAW_KEYS = frozenset(
    {
        "raw",
        "raw_output",
        "command",
        "command_output",
        "stdout",
        "stderr",
        "terminal_output",
        "env",
        "environment",
        "raw_text",
        "content",
        "body",
        "messages",
        "text",
    }
)
SECRET_KEYS = re.compile(r"(secret|token|password|passwd|credential|private[_-]?key|api[_-]?key)", re.I)
SECRET_VALUES = (
    re.compile(r"\b(sk|ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def build_git_event_timeline_rows(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Normalize caller-supplied Git event summaries; performs no IO."""
    if not isinstance(events, Sequence) or isinstance(events, (str, bytes)):
        raise SourceRegistryError("events must be a list")
    return [build_git_event_timeline_row(event) for event in events]


def build_git_event_timeline_row(event: Mapping[str, Any]) -> dict[str, Any]:
    """Return one Palimpsest timeline row for a transaction, branch, or pull-bundle event."""
    if not isinstance(event, Mapping):
        raise SourceRegistryError("git event must be a mapping")
    _reject_unsafe(event)

    project_id = _required(event.get("project_id"), "project_id")
    source_ref = _required(event.get("source_ref"), "source_ref")
    event_at = _required(event.get("event_at"), "event_at")
    captured_at = _required(event.get("observed_at") or event.get("captured_at") or event.get("ingested_at"), "observed_at")
    ingested_at = _required(event.get("ingested_at") or captured_at, "ingested_at")
    privacy = _required(event.get("privacy"), "privacy")
    data_health = _text(event.get("data_health")) or "metadata_only"
    source_system = _text(event.get("source_system")) or DEFAULT_SOURCE_SYSTEM
    kind, stable_ref, kind_meta = _event_identity(event)
    lineage_refs = _lineage_refs(event.get("lineage_refs"), source_ref, stable_ref)

    normalized = normalize_timeline_row(
        {
            "project_id": project_id,
            "source_system": source_system,
            "source_ref": stable_ref,
            "data_type": "git_event",
            "event_at": event_at,
            "captured_at": captured_at,
            "ingested_at": ingested_at,
            "lineage_refs": lineage_refs,
            "privacy": privacy,
            "data_health": data_health,
            "tags": ("git_event", kind),
            "metadata": {
                "event_kind": kind,
                "source_system": source_system,
                "source_ref": source_ref,
                "ref": _text(event.get("ref")),
                "branch": _text(event.get("branch")),
                "commit_hash": _text(event.get("commit_hash") or event.get("commit_sha")),
                "lineage_refs": list(lineage_refs),
                "privacy": privacy,
                "data_health": data_health,
                "raw_payload_imported": False,
                "execution_performed": False,
                **kind_meta,
            },
        }
    )
    return {
        "timeline_id": normalized.timeline_id,
        "schema_version": "palimpsest-git-event-timeline-row-v1",
        "project_id": normalized.project_id,
        "source_system": normalized.source_system,
        "source_ref": normalized.source_ref,
        "source_refs": [source_ref, stable_ref],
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


def _event_identity(event: Mapping[str, Any]) -> tuple[str, str, dict[str, Any]]:
    ids: list[tuple[str, str, dict[str, Any]]] = []
    transaction_id = _text(event.get("transaction_id"))
    if transaction_id:
        ids.append(("transaction", f"git-transaction:{transaction_id}", {"transaction_id": transaction_id}))
    branch_event = _event_value(event.get("branch_event"), "branch_event")
    if branch_event:
        ids.append(("branch", f"git-branch-event:{branch_event}", {"branch_event": branch_event}))
    pull_bundle_event = _event_value(event.get("pull_bundle_event"), "pull_bundle_event")
    if pull_bundle_event:
        ids.append(("pull_bundle", f"git-pull-bundle:{pull_bundle_event}", {"pull_bundle_event": pull_bundle_event}))
    if len(ids) != 1:
        raise SourceRegistryError("exactly one git event identity is required")
    return ids[0]


def _event_value(value: Any, name: str) -> str:
    if isinstance(value, Mapping):
        _reject_unsafe(value)
        return _required(value.get("event_id") or value.get("id") or value.get("ref") or value.get("branch"), name)
    return _text(value)


def _lineage_refs(value: Any, source_ref: str, stable_ref: str) -> tuple[str, ...]:
    if isinstance(value, str):
        refs: Sequence[Any] = (value,)
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        refs = value
    elif value is None:
        refs = ()
    else:
        raise SourceRegistryError("lineage_refs must be a list")
    lineage = (f"source:{source_ref}", stable_ref, *(_text(ref) for ref in refs if _text(ref)))
    return tuple(dict.fromkeys(lineage))


def _reject_unsafe(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key)
            if key_text in RAW_KEYS or SECRET_KEYS.search(key_text):
                if item not in (None, "", (), [], {}):
                    raise SourceRegistryError(f"unsafe git event field is not allowed: {key_text}")
            _reject_unsafe(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_unsafe(item)
    elif isinstance(value, str):
        if any(pattern.search(value) for pattern in SECRET_VALUES):
            raise SourceRegistryError("secret-shaped git event value is not allowed")


def _required(value: Any, name: str) -> str:
    text = _text(value)
    if not text:
        raise SourceRegistryError(f"{name} is required")
    return text


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()
