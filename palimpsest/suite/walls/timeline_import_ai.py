"""Metadata-only AI chat manifest to Palimpsest timeline rows."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls.timeline_records import build_ai_chat_timeline_row


SUITE_ROOT = Path(__file__).resolve().parents[3]
PALIMPSEST_ROOT = Path(__file__).resolve().parents[2]
PRIVATE_MANIFEST_DIR = PALIMPSEST_ROOT / "private" / "palimpsest-rag" / "manifests" / "assistant-brics"
DEFAULT_GPT_OPENAI_MANIFEST = PRIVATE_MANIFEST_DIR / "palimpsest-ai-ingest-gpt-openai.json"
DEFAULT_CLAUDE_MANIFEST = PRIVATE_MANIFEST_DIR / "palimpsest-ai-ingest-claude.json"
DEFAULT_IMPORT_SUMMARY = SUITE_ROOT / "sysdocs" / "documentation" / "imports" / "2026-06-01-palimpsest-rag-ai-chat-import.json"
DEFAULT_PROVIDER_MANIFESTS = {"gpt_openai": DEFAULT_GPT_OPENAI_MANIFEST, "claude": DEFAULT_CLAUDE_MANIFEST}
SOURCE_TYPE_TO_LANE = {
    "chatgpt_web_export": "assistant-gpt-web-export",
    "codex_session_jsonl": "codex-session-jsonl",
    "codex_usage_event": "codex-session-jsonl",
    "claude_web_export": "assistant-claude-web-export",
    "claude_desktop_app_support": "claude-desktop-app-support",
    "claude_code_jsonl": "claude-jsonl",
}
FORBIDDEN_RAW_KEYS = frozenset(
    {
        "raw_text", "content", "body", "transcript", "transcript_text", "messages", "message_text",
        "text", "title", "name", "export_payload", "session_jsonl_payload",
    }
)


def load_local_ai_chat_timeline_rows(
    *,
    provider_manifests: Mapping[str, Path | str] = DEFAULT_PROVIDER_MANIFESTS,
    import_summary_path: Path | str = DEFAULT_IMPORT_SUMMARY,
) -> list[dict[str, Any]]:
    summary = _load_json(Path(import_summary_path))
    rows: list[dict[str, Any]] = []
    for provider, manifest_path in provider_manifests.items():
        path = Path(manifest_path)
        manifest = _load_json(path)
        rows.extend(
            build_ai_chat_timeline_rows(
                manifest,
                provider=provider,
                import_summary=summary,
                manifest_ref=path,
            )
        )
    return rows


def build_ai_chat_timeline_rows(
    manifest: Mapping[str, Any],
    *,
    provider: str | None = None,
    import_summary: Mapping[str, Any] | None = None,
    manifest_ref: Path | str | None = None,
    captured_at: str | None = None,
    ingested_at: str | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(manifest, Mapping):
        raise SourceRegistryError("manifest must be a mapping")
    _reject_raw_payload(manifest)
    bric_id = _required_text(manifest.get("bric_id"), "bric_id")
    provider_id = _provider_id(provider or _provider_from_bric(bric_id))
    summary = import_summary if isinstance(import_summary, Mapping) else {}
    provider_summary = _provider_summary(summary, provider_id, bric_id)
    capture_time = _required_text(captured_at or summary.get("generated_at"), "captured_at")
    ingest_time = _required_text(ingested_at or summary.get("generated_at"), "ingested_at")
    parsed_records = _records(manifest.get("parsed_records"))
    source_counts = _source_counts(manifest.get("source_counts"))

    rows = [
        _row_from_record(
            record,
            provider=provider_id,
            bric_id=bric_id,
            index=index,
            captured_at=capture_time,
            ingested_at=ingest_time,
            manifest_sha=_text(provider_summary.get("manifest_sha256")),
            manifest_ref=manifest_ref,
        )
        for index, record in enumerate(parsed_records)
    ]
    _validate_source_lane_counts(rows, source_counts)
    return rows


def provider_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return dict(Counter(str(row.get("metadata", {}).get("provider", "")) for row in rows))


def source_lane_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return dict(Counter(str(row.get("metadata", {}).get("source_lane", "")) for row in rows))


def _row_from_record(
    record: Mapping[str, Any],
    *,
    provider: str,
    bric_id: str,
    index: int,
    captured_at: str,
    ingested_at: str,
    manifest_sha: str,
    manifest_ref: Path | str | None,
) -> dict[str, Any]:
    _reject_raw_payload(record)
    source_type = _required_text(record.get("source_type"), "source_type")
    source_lane = SOURCE_TYPE_TO_LANE.get(source_type, source_type.replace("_", "-"))
    source_record_id = _required_text(record.get("source_record_id"), "source_record_id")
    source_id = _required_text(record.get("source_id"), "source_id")
    source_path = _required_text(record.get("source_path"), "source_path")
    event_at = _required_text(record.get("event_at"), "event_at")
    chunk_id = _required_text(record.get("chunk_id"), "chunk_id")
    source_path_hash = _sha256(source_path)
    chunk_hash = _sha256(chunk_id)
    conversation_id = f"{source_record_id}:{chunk_hash[:16]}:{source_path_hash[:16]}:{index:06d}"
    lineage = [
        f"manifest:{bric_id}",
        f"source-id:{source_id}",
        f"source-record:{source_record_id}",
        f"source-path-sha256:{source_path_hash}",
    ]
    if manifest_sha:
        lineage.append(f"manifest-sha256:{manifest_sha.removeprefix('sha256:')}")
    if manifest_ref:
        lineage.append(f"manifest-ref-sha256:{_sha256(str(manifest_ref))}")
    return build_ai_chat_timeline_row(
        provider=provider,
        source_lane=source_lane,
        conversation_id=conversation_id,
        event_at=event_at,
        captured_at=captured_at,
        ingested_at=ingested_at,
        turn_count=0,
        lineage_refs=lineage,
        privacy="private_default",
        data_health="metadata_only",
        metadata={
            "bric_id": bric_id,
            "source_id": source_id,
            "source_record_id": source_record_id,
            "source_type": source_type,
            "manifest_record_index": index,
            "source_path_hash": f"sha256:{source_path_hash}",
            "chunk_id_hash": f"sha256:{chunk_hash}",
            "source_path_private": True,
            "raw_payload_imported": False,
            "turn_count_known": False,
        },
    )


def _provider_summary(summary: Mapping[str, Any], provider: str, bric_id: str) -> Mapping[str, Any]:
    for item in summary.get("providers", ()) or ():
        if isinstance(item, Mapping) and item.get("provider") == provider:
            return item
        if isinstance(item, Mapping) and item.get("bric_id") == bric_id:
            return item
    return {}


def _validate_source_lane_counts(rows: Sequence[Mapping[str, Any]], expected: Mapping[str, int]) -> None:
    if expected and source_lane_counts(rows) != dict(expected):
        raise SourceRegistryError("source lane counts do not match manifest source_counts")


def _records(value: Any) -> Sequence[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise SourceRegistryError("parsed_records must be a list")
    if any(not isinstance(item, Mapping) for item in value):
        raise SourceRegistryError("parsed_records entries must be mappings")
    return value


def _source_counts(value: Any) -> dict[str, int]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise SourceRegistryError("source_counts must be a mapping")
    return {str(key): _count(count, f"source_counts.{key}") for key, count in value.items()}


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in FORBIDDEN_RAW_KEYS and item not in (None, "", (), [], {}):
                raise SourceRegistryError(f"raw AI chat payload field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _provider_from_bric(bric_id: str) -> str:
    if "claude" in bric_id:
        return "claude"
    if "gpt-openai" in bric_id:
        return "gpt_openai"
    raise SourceRegistryError(f"unknown AI chat provider for bric_id: {bric_id}")


def _provider_id(value: str) -> str:
    provider = _required_text(value, "provider").lower().replace("-", "_")
    if provider not in {"gpt_openai", "claude"}:
        raise SourceRegistryError(f"unsupported AI chat provider: {value}")
    return provider


def _load_json(path: Path) -> Mapping[str, Any]:
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, Mapping):
        raise SourceRegistryError(f"JSON file must contain an object: {path}")
    return data


def _count(value: Any, name: str) -> int:
    try:
        count = int(value)
    except (TypeError, ValueError):
        raise SourceRegistryError(f"{name} must be a non-negative integer") from None
    if count < 0:
        raise SourceRegistryError(f"{name} must be a non-negative integer")
    return count


def _required_text(value: Any, name: str) -> str:
    text = _text(value)
    if not text:
        raise SourceRegistryError(f"{name} is required")
    return text


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()
