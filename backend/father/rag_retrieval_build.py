#!/usr/bin/env python3
"""Build Palimpsest private retrieval chunks and compact hook context packets.

Tracked Palimpsest records describe what happened. This tool creates the
private text layer that can be embedded later, and writes it outside tracked
source by default under the local Palimpsest private directory.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

try:
    import tiktoken
except Exception:
    tiktoken = None


ROOT = Path(__file__).resolve().parents[2]
PRIVATE_ROOT = ROOT / "data" / "father" / "palimpsest" / "private" / "palimpsest-rag"
HOOKS_DB = Path.home() / ".agent-ops" / "private" / "hooks" / "timeline.sqlite"
CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
CLAUDE_APP_SUPPORT = Path.home() / "Library" / "Application Support" / "Claude"
CODEX_SESSIONS = Path.home() / ".codex" / "sessions"
CODEX_APP_SUPPORT = Path.home() / "Library" / "Application Support" / "Codex"
WEB_EXPORT_DIR = Path.home() / "Downloads"
CONSUMER = "switchboard-hooks-memory-query"

BRIC_GPT_OPENAI = "palimpsest-ai-ingest-gpt-openai"
BRIC_CLAUDE = "palimpsest-ai-ingest-claude"
ASSISTANT_BRIC_IDS = [BRIC_GPT_OPENAI, BRIC_CLAUDE]
ASSISTANT_SOURCE_TO_BRIC = {
    "assistant-gpt-web-export": BRIC_GPT_OPENAI,
    "codex-session-jsonl": BRIC_GPT_OPENAI,
    "codex-app-support": BRIC_GPT_OPENAI,
    "assistant-claude-web-export": BRIC_CLAUDE,
    "claude-jsonl": BRIC_CLAUDE,
    "claude-desktop-app-support": BRIC_CLAUDE,
}
WEB_EXPORT_PARSE_SUFFIXES = {".json", ".jsonl"}
WEB_EXPORT_SCAN_SUFFIXES = WEB_EXPORT_PARSE_SUFFIXES | {".zip", ".html", ".md", ".dmg", ".webp", ".png", ".jpg", ".jpeg", ".dat"}
WEB_EXPORT_MAX_MEMBER_BYTES = 50 * 1024 * 1024
GPT_EXPORT_NAME_MARKERS = ("chatgpt", "openai", "conversations", "conversation")
CLAUDE_EXPORT_NAME_MARKERS = ("claude", "anthropic")

REQUIRED_FIELDS = {
    "chunk_id",
    "source_record_id",
    "source_id",
    "source_type",
    "bric_id",
    "source_path",
    "parser_status",
    "event_at",
    "captured_at",
    "embedding_text",
    "display_summary",
    "privacy",
    "exposure",
    "confidence",
    "sync_status",
    "allowed_consumers",
    "prompt_use",
    "lineage",
    "hash",
    "vector_status",
    "chat_token_count",
    "input_token_count",
    "output_token_count",
    "tool_token_count",
    "thinking_token_count",
    "other_token_count",
    "chat_word_count",
    "token_source",
    "model",
    "message_count",
    "is_archived",
}

ALLOWED_CONFIDENCE = {"exact", "month-level", "year-level", "inferred", "unclear"}
ALLOWED_PRIVACY = {
    "public_candidate",
    "public_after_review",
    "private_default",
    "sensitive_candidate",
    "secret_candidate",
}
ALLOWED_EXPOSURE = ALLOWED_PRIVACY | {"blocked_public"}
ALLOWED_SYNC = {
    "fresh",
    "ready",
    "manual",
    "partial",
    "stale",
    "blocked",
    "pending",
    "ready_to_normalize",
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_timestamp(value: Any, fallback: str | None = None) -> str:
    if value is None or value == "":
        return fallback or utc_now()
    if isinstance(value, (int, float)):
        number = float(value)
        if number > 10_000_000_000:
            number = number / 1000
        try:
            return dt.datetime.fromtimestamp(number, dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        except (OSError, OverflowError, ValueError):
            return fallback or utc_now()

    text = str(value).strip()
    if not text:
        return fallback or utc_now()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return normalize_timestamp(float(text), fallback)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return f"{text}T00:00:00Z"
    candidate = text.replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(candidate)
    except ValueError:
        return fallback or utc_now()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.isoformat().replace("+00:00", "Z")


def stable_id(*parts: str, limit: int = 110) -> str:
    raw = "-".join(part for part in parts if part)
    slug = re.sub(r"[^a-z0-9._-]+", "-", raw.lower()).strip("-")
    return (slug or "chunk")[:limit].strip("-") or "chunk"


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def compact_text(value: Any, max_chars: int = 900) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "..."


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def iter_jsonl(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
        if limit is not None and len(rows) >= limit:
            break
    return rows


def safe_rglob(root: Path, pattern: str) -> list[Path]:
    if not root.exists():
        return []
    paths: list[Path] = []
    try:
        iterator = root.rglob(pattern)
        for path in iterator:
            try:
                if path.is_file():
                    paths.append(path)
            except OSError:
                continue
    except OSError:
        return paths
    return paths


def walk_matching_files(root: Path, *, suffixes: set[str] | None = None, markers: tuple[str, ...] = ()) -> tuple[list[Path], list[dict[str, str]]]:
    if not root.exists():
        return [], [{"path": str(root), "reason": "missing_root"}]
    files: list[Path] = []
    blocked: list[dict[str, str]] = []

    def onerror(error: OSError) -> None:
        blocked.append({"path": getattr(error, "filename", str(root)), "reason": error.strerror or error.__class__.__name__})

    for directory, _dirs, names in os.walk(root, onerror=onerror):
        base = Path(directory)
        for name in names:
            path = base / name
            lower = name.lower()
            if suffixes is not None and path.suffix.lower() not in suffixes:
                continue
            if markers and not any(marker in lower for marker in markers):
                continue
            files.append(path)
    files.sort(key=lambda item: safe_mtime(item), reverse=True)
    return files, blocked


def recent_files(root: Path, pattern: str, limit: int | None = None) -> list[Path]:
    paths = safe_rglob(root, pattern)
    paths.sort(key=lambda item: safe_mtime(item), reverse=True)
    return paths[:limit] if limit else paths


def safe_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def text_fragments(value: Any) -> list[str]:
    fragments: list[str] = []
    if isinstance(value, str):
        if value.strip():
            fragments.append(value)
    elif isinstance(value, list):
        for entry in value:
            fragments.extend(text_fragments(entry))
    elif isinstance(value, dict):
        for key in ("text", "content", "parts", "value", "message", "summary"):
            if key in value:
                fragments.extend(text_fragments(value.get(key)))
    return fragments


def extract_message_text(message: Any) -> str:
    if isinstance(message, dict):
        return compact_text(" ".join(text_fragments(message)), 3000)
    return compact_text(" ".join(text_fragments(message)), 3000)


def chat_word_count(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def chat_token_count(text: str) -> tuple[int, str]:
    if not text:
        return 0, "empty"
    if tiktoken is None:
        return 0, "missing_tiktoken"
    try:
        encoding = tiktoken.get_encoding("cl100k_base")
    except Exception:
        return 0, "tokenizer_error"
    return len(encoding.encode(text, disallowed_special=())), "tiktoken_cl100k_base"


def token_count_only(text: str) -> int:
    return chat_token_count(text)[0]


def source_usage_tokens(value: Any) -> int:
    accepted = {
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "prompt_tokens",
        "completion_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    }
    if isinstance(value, dict):
        total = 0
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in accepted and isinstance(item, (int, float)):
                total += int(item)
            else:
                total += source_usage_tokens(item)
        return total
    if isinstance(value, list):
        return sum(source_usage_tokens(item) for item in value)
    return 0


def bucket_for_role(role: str, content_type: str = "") -> str:
    role = (role or "").lower()
    content_type = (content_type or "").lower()
    if "reason" in content_type or "thinking" in content_type:
        return "thinking"
    if role == "user":
        return "input"
    if role == "assistant":
        return "output"
    if role == "tool":
        return "tool"
    return "other"


def empty_token_breakdown() -> dict[str, int]:
    return {"input": 0, "output": 0, "tool": 0, "thinking": 0, "other": 0}


def single_role_breakdown(text: str, role: str) -> dict[str, int]:
    breakdown = empty_token_breakdown()
    breakdown[bucket_for_role(role)] = token_count_only(text)
    return breakdown


def provider_usage_breakdown(source_usage: Any) -> tuple[dict[str, int], int, str]:
    usage = source_usage if isinstance(source_usage, dict) else {}
    if not usage:
        return empty_token_breakdown(), 0, "unavailable"
    input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
    cached_tokens = int(usage.get("cached_input_tokens") or usage.get("cache_read_input_tokens") or 0)
    cache_create = int(usage.get("cache_creation_input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    reasoning_tokens = int(usage.get("reasoning_output_tokens") or 0)
    if not any((input_tokens, cached_tokens, cache_create, output_tokens, reasoning_tokens)):
        return empty_token_breakdown(), 0, "unavailable"
    breakdown = empty_token_breakdown()
    breakdown["input"] = input_tokens
    breakdown["output"] = output_tokens
    breakdown["thinking"] = reasoning_tokens
    breakdown["other"] = cached_tokens + cache_create
    if usage.get("total_tokens") is not None:
        return breakdown, int(usage.get("total_tokens") or 0), "provider_total_tokens"
    total_tokens = sum(breakdown.values())
    return breakdown, total_tokens, "provider_usage_synthesized"


def new_bric_manifest(bric_id: str, source_roots: list[Path]) -> dict[str, Any]:
    return {
        "schema": "palimpsest.assistant_ingestion_bric_manifest.v1",
        "bric_id": bric_id,
        "source_roots": [str(path) for path in source_roots],
        "discovered_files": [],
        "parsed_files": [],
        "parsed_records": [],
        "rejected_files": [],
        "blocked_files": [],
        "counts": {
            "discovered_files": 0,
            "parsed_files": 0,
            "ingested_records": 0,
            "rejected_files": 0,
            "blocked_files": 0,
            "reconciled": False,
        },
        "timestamp_coverage": {
            "min_event_at": "",
            "max_event_at": "",
            "non_iso_event_at_count": 0,
        },
        "source_counts": {},
    }


def record_discovered(manifest: dict[str, Any], path: str | Path) -> None:
    value = str(path)
    if value not in manifest["discovered_files"]:
        manifest["discovered_files"].append(value)
        manifest["counts"]["discovered_files"] = len(manifest["discovered_files"])


def record_parsed_file(manifest: dict[str, Any], path: str | Path, record_count: int) -> None:
    if record_count <= 0:
        return
    record_discovered(manifest, path)
    value = {"path": str(path), "record_count": record_count}
    if value not in manifest["parsed_files"]:
        manifest["parsed_files"].append(value)
        manifest["counts"]["parsed_files"] = len(manifest["parsed_files"])


def record_reject(manifest: dict[str, Any], path: str | Path, reason: str, detail: str = "") -> None:
    record_discovered(manifest, path)
    value = {"path": str(path), "reason": reason, "detail": compact_text(detail, 500)}
    if value not in manifest["rejected_files"]:
        manifest["rejected_files"].append(value)
        manifest["counts"]["rejected_files"] = len(manifest["rejected_files"])


def record_blocked(manifest: dict[str, Any], path: str | Path, reason: str) -> None:
    value_path = str(path)
    if value_path not in manifest["discovered_files"]:
        manifest["discovered_files"].append(value_path)
        manifest["counts"]["discovered_files"] = len(manifest["discovered_files"])
    value = {"path": str(path), "reason": reason}
    if value not in manifest["blocked_files"]:
        manifest["blocked_files"].append(value)
        manifest["counts"]["blocked_files"] = len(manifest["blocked_files"])


def record_ingested(manifest: dict[str, Any], chunk: dict[str, Any]) -> None:
    manifest["parsed_records"].append(
        {
            "source_record_id": chunk["source_record_id"],
            "source_id": chunk["source_id"],
            "source_type": chunk["source_type"],
            "source_path": chunk["source_path"],
            "event_at": chunk["event_at"],
            "chunk_id": chunk["chunk_id"],
        }
    )
    counts = manifest["counts"]
    counts["ingested_records"] = len(manifest["parsed_records"])
    source_counts = manifest["source_counts"]
    source_id = chunk["source_id"]
    source_counts[source_id] = source_counts.get(source_id, 0) + 1
    coverage = manifest["timestamp_coverage"]
    event_at = str(chunk["event_at"])
    if "T" not in event_at:
        coverage["non_iso_event_at_count"] += 1
    if not coverage["min_event_at"] or event_at < coverage["min_event_at"]:
        coverage["min_event_at"] = event_at
    if not coverage["max_event_at"] or event_at > coverage["max_event_at"]:
        coverage["max_event_at"] = event_at


def finalize_bric_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    counts = manifest["counts"]
    counts["reconciled"] = counts["discovered_files"] == (
        counts["parsed_files"] + counts["rejected_files"] + counts["blocked_files"]
    )
    return manifest


def normalize_confidence(value: Any) -> str:
    candidate = str(value or "unclear").strip().lower()
    return candidate if candidate in ALLOWED_CONFIDENCE else "unclear"


def normalize_privacy(value: Any) -> str:
    candidate = str(value or "private_default").strip().lower()
    return candidate if candidate in ALLOWED_PRIVACY else "private_default"


def normalize_exposure(value: Any) -> str:
    candidate = str(value or "private_default").strip().lower()
    return candidate if candidate in ALLOWED_EXPOSURE else "private_default"


def normalize_sync(value: Any) -> str:
    candidate = str(value or "pending").strip().lower()
    return candidate if candidate in ALLOWED_SYNC else "pending"


def prompt_policy(
    *,
    privacy: str,
    exposure: str,
    sync_status: str,
    allowed: bool = True,
    manual_review: bool = False,
    reason: str = "",
) -> dict[str, Any]:
    if not allowed or sync_status == "blocked" or exposure == "blocked_public" or privacy == "secret_candidate":
        return {
            "allowed": False,
            "mode": "blocked",
            "max_chars": 0,
            "blocked_reason": reason or "Blocked by source status, exposure, or privacy policy.",
        }
    if manual_review or sync_status in {"ready_to_normalize", "stale", "pending", "partial"} or privacy == "sensitive_candidate":
        return {
            "allowed": False,
            "mode": "manual_review",
            "max_chars": 0,
            "blocked_reason": reason or "Manual review required before prompt use.",
        }
    return {
        "allowed": True,
        "mode": "summary_only",
        "max_chars": 700,
        "blocked_reason": "",
    }


def make_chunk(
    *,
    source_record_id: str,
    source_id: str,
    source_type: str,
    event_at: str,
    captured_at: str,
    embedding_text: str,
    display_summary: str,
    bric_id: str = "",
    source_path: str = "",
    parser_status: str = "parsed",
    privacy: str = "private_default",
    exposure: str = "private_default",
    confidence: str = "unclear",
    sync_status: str = "pending",
    lineage: dict[str, Any] | None = None,
    prompt_allowed: bool = True,
    manual_review: bool = False,
    prompt_reason: str = "",
    vector_backend: str = "jsonl",
    token_text: str | None = None,
    token_breakdown: dict[str, int] | None = None,
    role: str = "",
    model: str = "",
    message_count: int = 0,
    is_archived: bool = False,
    source_usage: Any = None,
) -> dict[str, Any]:
    lineage = lineage or {
        "adapter": "palimpsest.rag_retrieval_build",
        "raw_source": source_id,
        "derived_from": [source_record_id],
    }
    source_path = source_path or str(lineage.get("raw_source") or source_id)
    bric_id = bric_id or ASSISTANT_SOURCE_TO_BRIC.get(source_id, source_id)
    event_at = normalize_timestamp(event_at, fallback=normalize_timestamp(captured_at, fallback=utc_now()))
    captured_at = normalize_timestamp(captured_at, fallback=event_at)
    privacy = normalize_privacy(privacy)
    exposure = normalize_exposure(exposure)
    confidence = normalize_confidence(confidence)
    sync_status = normalize_sync(sync_status)
    embedding_text = compact_text(embedding_text, 3000)
    display_summary = compact_text(display_summary, 700)
    policy = prompt_policy(
        privacy=privacy,
        exposure=exposure,
        sync_status=sync_status,
        allowed=prompt_allowed,
        manual_review=manual_review,
        reason=prompt_reason,
    )
    content_hash = sha256_text(
        "\n".join([source_record_id, source_id, source_type, event_at, embedding_text])
    )
    suffix = content_hash.split(":", 1)[1][:12]
    vector_status = "lancedb_ready" if vector_backend == "lancedb" else "jsonl_ready"
    if not policy["allowed"] and policy["mode"] == "blocked":
        vector_status = "blocked"
    breakdown, tokens, token_source = provider_usage_breakdown(source_usage)

    return {
        "chunk_id": stable_id(source_id, source_record_id, suffix),
        "source_record_id": source_record_id,
        "source_id": source_id,
        "source_type": source_type,
        "bric_id": bric_id,
        "source_path": source_path,
        "parser_status": parser_status,
        "event_at": str(event_at or captured_at or utc_now()),
        "captured_at": str(captured_at or utc_now()),
        "embedding_text": embedding_text,
        "display_summary": display_summary,
        "privacy": privacy,
        "exposure": exposure,
        "confidence": confidence,
        "sync_status": sync_status,
        "allowed_consumers": [CONSUMER] if policy["allowed"] else [],
        "prompt_use": policy,
        "lineage": lineage,
        "hash": content_hash,
        "vector_status": vector_status,
        "chat_token_count": tokens,
        "input_token_count": int(breakdown.get("input") or 0),
        "output_token_count": int(breakdown.get("output") or 0),
        "tool_token_count": int(breakdown.get("tool") or 0),
        "thinking_token_count": int(breakdown.get("thinking") or 0),
        "other_token_count": int(breakdown.get("other") or 0),
        "chat_word_count": chat_word_count(token_text if token_text is not None else embedding_text),
        "token_source": token_source,
        "model": compact_text(model, 120),
        "message_count": int(message_count or 0),
        "is_archived": bool(is_archived),
    }


def validate_chunk(chunk: dict[str, Any]) -> None:
    missing = REQUIRED_FIELDS - set(chunk)
    if missing:
        raise ValueError(f"chunk {chunk.get('chunk_id')} missing fields: {sorted(missing)}")
    if not chunk["embedding_text"] or not chunk["display_summary"]:
        raise ValueError(f"chunk {chunk.get('chunk_id')} has empty text")
    if "T" not in str(chunk["event_at"]) or "T" not in str(chunk["captured_at"]):
        raise ValueError(f"chunk {chunk.get('chunk_id')} has non-ISO timestamps")
    if not chunk["bric_id"] or not chunk["source_path"] or chunk["parser_status"] != "parsed":
        raise ValueError(f"chunk {chunk.get('chunk_id')} has invalid bric/source/parser metadata")
    if chunk["confidence"] not in ALLOWED_CONFIDENCE:
        raise ValueError(f"chunk {chunk.get('chunk_id')} has invalid confidence")
    if chunk["privacy"] not in ALLOWED_PRIVACY:
        raise ValueError(f"chunk {chunk.get('chunk_id')} has invalid privacy")
    if chunk["exposure"] not in ALLOWED_EXPOSURE:
        raise ValueError(f"chunk {chunk.get('chunk_id')} has invalid exposure")
    if chunk["sync_status"] not in ALLOWED_SYNC:
        raise ValueError(f"chunk {chunk.get('chunk_id')} has invalid sync status")


def timeline_chunks(root: Path, vector_backend: str, limit: int | None = None) -> list[dict[str, Any]]:
    path = root / "timeline" / "timeline-records.jsonl"
    chunks: list[dict[str, Any]] = []
    for row in iter_jsonl(path, limit):
        record_id = str(row.get("record_id") or row.get("id") or "timeline-record")
        text = " ".join(
            [
                row.get("title", ""),
                row.get("summary", ""),
                row.get("evidence_path", ""),
                " ".join(row.get("deeplinks") or []),
            ]
        )
        chunks.append(
            make_chunk(
                source_record_id=record_id,
                source_id=str(row.get("source_id") or "timeline-records"),
                source_type=str(row.get("source_type") or "palimpsest_timeline_record"),
                event_at=str(row.get("event_at") or ""),
                captured_at=str(row.get("captured_at") or ""),
                embedding_text=text,
                display_summary=f"{row.get('title', record_id)}: {row.get('summary', '')}",
                privacy=str(row.get("privacy") or "private_default"),
                exposure=str(row.get("exposure") or "private_default"),
                confidence=str(row.get("confidence") or "unclear"),
                sync_status=str(row.get("sync_status") or "manual"),
                lineage=row.get("lineage"),
                vector_backend=vector_backend,
            )
        )
    return chunks


def source_state_chunks(root: Path, vector_backend: str, limit: int | None = None) -> list[dict[str, Any]]:
    path = root / "sources" / "source-state-v1.json"
    if not path.exists():
        return []
    payload = load_json(path)
    chunks: list[dict[str, Any]] = []
    for source in (payload.get("sources") or [])[: limit or None]:
        source_id = str(source.get("source_id") or source.get("id") or "source")
        status = normalize_sync(source.get("sync_status"))
        text = " ".join(
            [
                source.get("display_name", ""),
                source.get("source_type", ""),
                source.get("adapter_channel", ""),
                source.get("freshness", ""),
                source.get("blocker", ""),
                source.get("next_action", ""),
            ]
        )
        chunks.append(
            make_chunk(
                source_record_id=source_id,
                source_id=source_id,
                source_type=str(source.get("source_type") or "source_state"),
                event_at=str(source.get("generated_at") or payload.get("generated_at") or ""),
                captured_at=str(payload.get("generated_at") or utc_now()),
                embedding_text=text,
                display_summary=(
                    f"{source.get('display_name', source_id)} is {status}: "
                    f"{source.get('freshness', source.get('blocker', ''))}"
                ),
                privacy=str(source.get("privacy") or "private_default"),
                exposure=str(source.get("exposure") or "private_default"),
                confidence=str(source.get("confidence") or "unclear"),
                sync_status=status,
                lineage={
                    "adapter": "palimpsest.source_state",
                    "raw_source": str(path),
                    "derived_from": [source_id],
                },
                vector_backend=vector_backend,
            )
        )
    return chunks


def hook_chunks(
    hooks_db: Path,
    vector_backend: str,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    if not hooks_db.exists():
        return []
    rows: list[tuple[Any, ...]] = []
    with sqlite3.connect(hooks_db) as conn:
        try:
            rows = conn.execute(
                """
                SELECT event_id, captured_at, agent, hook_event_name, cwd,
                       source_type, prompt_preview
                FROM hook_events
                WHERE prompt_preview IS NOT NULL AND TRIM(prompt_preview) != ''
                ORDER BY captured_at DESC
                LIMIT ?
                """,
                (limit or 100,),
            ).fetchall()
        except sqlite3.Error:
            return []

    chunks: list[dict[str, Any]] = []
    for event_id, captured_at, agent, hook_name, cwd, source_type, preview in rows:
        record_id = str(event_id or "hook-event")
        event_label = f"{agent or 'codex'} {hook_name or source_type or 'hook'}"
        chunks.append(
            make_chunk(
                source_record_id=record_id,
                source_id="codex-hook-timeline",
                source_type=str(source_type or hook_name or "codex_hook_event"),
                event_at=str(captured_at or ""),
                captured_at=str(captured_at or utc_now()),
                embedding_text=str(preview),
                display_summary=f"{event_label} in {cwd or 'unknown cwd'}: {compact_text(preview, 220)}",
                privacy="private_default",
                exposure="private_default",
                confidence="exact",
                sync_status="ready",
                lineage={
                    "adapter": "switchboard.hooks.timeline_sqlite",
                    "raw_source": str(hooks_db),
                    "derived_from": [record_id],
                    "raw_prompt_used": False,
                },
                vector_backend=vector_backend,
            )
        )
    return chunks


def extract_text_from_claude_row(row: dict[str, Any]) -> str:
    candidates: list[str] = []
    for key in ("message", "content", "text", "summary"):
        candidates.extend(text_fragments(row.get(key)))
    return compact_text(" ".join(candidates), 3000)


def claude_chunks(
    claude_projects: Path,
    vector_backend: str,
    limit: int | None = None,
    bric_manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if not claude_projects.exists():
        if bric_manifest is not None:
            record_blocked(bric_manifest, claude_projects, "missing_root")
        return []
    files = recent_files(claude_projects, "*.jsonl")
    chunks: list[dict[str, Any]] = []
    max_chunks = limit
    for path in files:
        if bric_manifest is not None:
            record_discovered(bric_manifest, path)
        file_count = 0
        for row in iter_jsonl(path, None):
            text = extract_text_from_claude_row(row)
            if not text:
                continue
            message = row.get("message") if isinstance(row.get("message"), dict) else {}
            timestamp = normalize_timestamp(
                row.get("timestamp")
                or row.get("created_at")
                or dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z")
            )
            record_id = str(row.get("uuid") or row.get("id") or stable_id(path.stem, str(len(chunks))))
            chunk = make_chunk(
                source_record_id=record_id,
                source_id="claude-jsonl",
                source_type="claude_code_jsonl",
                bric_id=BRIC_CLAUDE,
                source_path=str(path),
                event_at=timestamp,
                captured_at=timestamp,
                embedding_text=text,
                display_summary=f"Claude local JSONL message from {path.parent.name}/{path.name}; text held private.",
                privacy="private_default",
                exposure="private_default",
                confidence="exact",
                sync_status="ready_to_normalize",
                lineage={
                    "adapter": "palimpsest.claude_jsonl_dry_run",
                    "raw_source": str(path),
                    "derived_from": [record_id],
                },
                manual_review=True,
                prompt_reason="Claude JSONL is ready to normalize but not yet approved for automatic prompt injection.",
                vector_backend=vector_backend,
                token_text=text,
                role=str(row.get("type") or row.get("role") or ""),
                model=compact_text(
                    str(row.get("model") or row.get("model_slug") or message.get("model") or message.get("model_slug") or ""),
                    120,
                ),
                message_count=1,
                source_usage=message.get("usage") if isinstance(message, dict) else {},
            )
            chunks.append(chunk)
            file_count += 1
            if bric_manifest is not None:
                record_ingested(bric_manifest, chunk)
            if max_chunks is not None and len(chunks) >= max_chunks:
                record_parsed_file(bric_manifest, path, file_count) if bric_manifest is not None else None
                return chunks
        if bric_manifest is not None:
            if file_count:
                record_parsed_file(bric_manifest, path, file_count)
            else:
                record_reject(bric_manifest, path, "no_parseable_messages")
    return chunks


def claude_app_support_chunks(
    claude_app_support: Path,
    vector_backend: str,
    limit: int | None = None,
    bric_manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if not claude_app_support.exists():
        if bric_manifest is not None:
            record_blocked(bric_manifest, claude_app_support, "missing_root")
        return []
    roots = [
        claude_app_support / "claude-code-sessions",
        claude_app_support / "local-agent-mode-sessions",
    ]
    files: list[Path] = []
    for root in roots:
        root_files, blocked = walk_matching_files(root, suffixes={".json", ".jsonl"})
        files.extend(root_files)
        if bric_manifest is not None:
            for blocked_item in blocked:
                record_blocked(bric_manifest, blocked_item["path"], blocked_item["reason"])
    files.sort(key=lambda item: safe_mtime(item), reverse=True)

    chunks: list[dict[str, Any]] = []
    max_chunks = limit
    for path in files:
        if bric_manifest is not None:
            record_discovered(bric_manifest, path)
        payloads: list[dict[str, Any]] = []
        if path.suffix == ".jsonl":
            payloads = iter_jsonl(path, None)
        else:
            try:
                loaded = load_json(path)
            except (json.JSONDecodeError, OSError):
                loaded = {}
            if isinstance(loaded, dict):
                payloads = [loaded]
        file_count = 0
        for row in payloads:
            if not any(
                key in row
                for key in (
                    "sessionId",
                    "cliSessionId",
                    "uuid",
                    "conversationId",
                    "initialMessage",
                    "message",
                    "messages",
                )
            ):
                continue
            session_id = str(row.get("sessionId") or row.get("cliSessionId") or row.get("uuid") or path.stem)
            title = compact_text(row.get("title") or row.get("customTitle") or row.get("type") or path.stem, 180)
            cwd = compact_text(row.get("cwd") or row.get("originCwd") or "", 220)
            model = compact_text(row.get("model") or row.get("effort") or "", 120)
            initial_message = compact_text(row.get("initialMessage") or extract_message_text(row.get("message")), 700)
            timestamp = normalize_timestamp(
                row.get("lastActivityAt")
                or row.get("createdAt")
                or row.get("timestamp")
                or dt.datetime.fromtimestamp(safe_mtime(path), dt.timezone.utc)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z")
            )
            text = " ".join(part for part in [title, cwd, model, initial_message] if part)
            if not text:
                continue
            chunk = make_chunk(
                source_record_id=session_id,
                source_id="claude-desktop-app-support",
                source_type="claude_desktop_app_support",
                bric_id=BRIC_CLAUDE,
                source_path=str(path),
                event_at=timestamp,
                captured_at=timestamp,
                embedding_text=text,
                display_summary=f"Claude app-support session {title}; metadata/text held private.",
                privacy="private_default",
                exposure="private_default",
                confidence="exact",
                sync_status="ready_to_normalize",
                lineage={
                    "adapter": "palimpsest.claude_app_support_inventory",
                    "raw_source": str(path),
                    "derived_from": [session_id],
                },
                manual_review=True,
                prompt_reason="Claude app-support files are indexed privately but require review before prompt use.",
                vector_backend=vector_backend,
                token_text=text,
                model=model,
                message_count=len(row.get("messages") or []) if isinstance(row.get("messages"), list) else 1,
                source_usage=row,
            )
            chunks.append(chunk)
            file_count += 1
            if bric_manifest is not None:
                record_ingested(bric_manifest, chunk)
            if max_chunks is not None and len(chunks) >= max_chunks:
                record_parsed_file(bric_manifest, path, file_count) if bric_manifest is not None else None
                return chunks
        if bric_manifest is not None:
            if file_count:
                record_parsed_file(bric_manifest, path, file_count)
            else:
                record_reject(bric_manifest, path, "no_parseable_session")
    return chunks


def extract_text_from_codex_payload(payload: dict[str, Any]) -> str:
    content = payload.get("content")
    if isinstance(content, list):
        fragments: list[str] = []
        for entry in content:
            fragments.extend(text_fragments(entry))
        return compact_text(" ".join(fragments), 3000)
    return extract_message_text(content or payload.get("message") or payload.get("text"))


def codex_session_chunks(
    codex_sessions: Path,
    vector_backend: str,
    limit: int | None = None,
    bric_manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if not codex_sessions.exists():
        if bric_manifest is not None:
            record_blocked(bric_manifest, codex_sessions, "missing_root")
        return []
    chunks: list[dict[str, Any]] = []
    max_chunks = limit
    for path in recent_files(codex_sessions, "*.jsonl"):
        if bric_manifest is not None:
            record_discovered(bric_manifest, path)
        session_id = path.stem
        try:
            rows = iter_jsonl(path, None)
        except OSError:
            if bric_manifest is not None:
                record_blocked(bric_manifest, path, "read_failed")
            continue
        file_count = 0
        current_model = ""
        for index, row in enumerate(rows):
            payload = row.get("payload")
            if row.get("type") == "turn_context" and isinstance(payload, dict):
                current_model = compact_text(
                    str(
                        payload.get("model")
                        or payload.get("model_slug")
                        or payload.get("collaboration_mode", {}).get("settings", {}).get("model")
                        or current_model
                    ),
                    120,
                )
            if isinstance(payload, dict):
                current_model = compact_text(
                    str(
                        payload.get("model")
                        or payload.get("model_slug")
                        or payload.get("collaboration_mode", {}).get("settings", {}).get("model")
                        or current_model
                    ),
                    120,
                )
            if row.get("type") == "event_msg" and isinstance(payload, dict) and payload.get("type") == "token_count":
                info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                usage = info.get("last_token_usage") or info.get("total_token_usage") or {}
                if isinstance(usage, dict) and usage:
                    timestamp = normalize_timestamp(row.get("timestamp") or dt.datetime.fromtimestamp(safe_mtime(path), dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"))
                    record_id = stable_id(session_id, "usage", str(index))
                    chunk = make_chunk(
                        source_record_id=record_id,
                        source_id="codex-session-jsonl",
                        source_type="codex_usage_event",
                        bric_id=BRIC_GPT_OPENAI,
                        source_path=str(path),
                        event_at=timestamp,
                        captured_at=timestamp,
                        embedding_text=f"Codex provider usage event for {path.name}",
                        display_summary=f"Codex usage event {path.name}; provider usage only.",
                        privacy="private_default",
                        exposure="private_default",
                        confidence="exact",
                        sync_status="ready_to_normalize",
                        lineage={
                            "adapter": "palimpsest.codex_token_usage",
                            "raw_source": str(path),
                            "derived_from": [record_id],
                        },
                        manual_review=True,
                        prompt_reason="Codex usage metadata is private local provider usage.",
                        vector_backend=vector_backend,
                        model=current_model,
                        message_count=0,
                        source_usage=usage,
                    )
                    chunks.append(chunk)
                    file_count += 1
                    if bric_manifest is not None:
                        record_ingested(bric_manifest, chunk)
                    if max_chunks is not None and len(chunks) >= max_chunks:
                        record_parsed_file(bric_manifest, path, file_count) if bric_manifest is not None else None
                        return chunks
                continue
            if row.get("type") != "response_item":
                continue
            if not isinstance(payload, dict):
                continue
            role = str(payload.get("role") or "")
            if role not in {"user", "assistant"}:
                continue
            text = extract_text_from_codex_payload(payload)
            if not text:
                continue
            timestamp = normalize_timestamp(row.get("timestamp") or dt.datetime.fromtimestamp(safe_mtime(path), dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"))
            record_id = stable_id(session_id, role, str(index))
            chunk = make_chunk(
                source_record_id=record_id,
                source_id="codex-session-jsonl",
                source_type="codex_session_jsonl",
                bric_id=BRIC_GPT_OPENAI,
                source_path=str(path),
                event_at=timestamp,
                captured_at=timestamp,
                embedding_text=f"{role}: {text}",
                display_summary=f"Codex session {path.name} {role} message; text held private.",
                privacy="private_default",
                exposure="private_default",
                confidence="exact",
                sync_status="ready_to_normalize",
                lineage={
                    "adapter": "palimpsest.codex_session_jsonl",
                    "raw_source": str(path),
                    "derived_from": [record_id],
                },
                manual_review=True,
                prompt_reason="Codex session JSONL is privately indexed but not approved for automatic prompt use.",
                vector_backend=vector_backend,
                token_text=text,
                role=role,
                model=compact_text(str(payload.get("model") or payload.get("model_slug") or current_model or ""), 120),
                message_count=1,
                source_usage=payload,
            )
            chunks.append(chunk)
            file_count += 1
            if bric_manifest is not None:
                record_ingested(bric_manifest, chunk)
            if max_chunks is not None and len(chunks) >= max_chunks:
                record_parsed_file(bric_manifest, path, file_count) if bric_manifest is not None else None
                return chunks
        if bric_manifest is not None:
            if file_count:
                record_parsed_file(bric_manifest, path, file_count)
            else:
                record_reject(bric_manifest, path, "no_parseable_codex_messages")
    return chunks


def codex_app_support_chunks(
    codex_app_support: Path,
    vector_backend: str,
    limit: int | None = None,
    bric_manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if not codex_app_support.exists():
        if bric_manifest is not None:
            record_blocked(bric_manifest, codex_app_support, "missing_root")
        return []
    files, blocked = walk_matching_files(codex_app_support, suffixes={".json", ".jsonl"})
    if bric_manifest is not None:
        for blocked_item in blocked:
            record_blocked(bric_manifest, blocked_item["path"], blocked_item["reason"])
    chunks: list[dict[str, Any]] = []
    max_chunks = limit
    for path in files:
        if bric_manifest is not None:
            record_discovered(bric_manifest, path)
        payloads = iter_json_payloads_from_export(path)
        file_count = 0
        for _label, payload in payloads:
            for index, row in enumerate(conversation_candidates(payload)):
                text = conversation_text(row)
                if not text:
                    continue
                title = compact_text(row.get("title") or row.get("name") or path.stem, 220)
                event_at = conversation_timestamp(row, path)
                record_id = stable_id("codex-app-support", path.stem, str(index))
                chunk = make_chunk(
                    source_record_id=record_id,
                    source_id="codex-app-support",
                    source_type="codex_app_support",
                    bric_id=BRIC_GPT_OPENAI,
                    source_path=str(path),
                    event_at=event_at,
                    captured_at=event_at,
                    embedding_text=f"{title} {text}",
                    display_summary=f"Codex app-support conversation-shaped record {title}; text held private.",
                    privacy="private_default",
                    exposure="private_default",
                    confidence="exact",
                    sync_status="ready_to_normalize",
                    lineage={
                        "adapter": "palimpsest.codex_app_support",
                        "raw_source": str(path),
                        "derived_from": [record_id],
                    },
                    manual_review=True,
                    prompt_reason="Codex app-support files are privately indexed but not approved for automatic prompt use.",
                    vector_backend=vector_backend,
                )
                chunks.append(chunk)
                file_count += 1
                if bric_manifest is not None:
                    record_ingested(bric_manifest, chunk)
                if max_chunks is not None and len(chunks) >= max_chunks:
                    record_parsed_file(bric_manifest, path, file_count) if bric_manifest is not None else None
                    return chunks
        if bric_manifest is not None:
            if file_count:
                record_parsed_file(bric_manifest, path, file_count)
            else:
                record_reject(bric_manifest, path, "no_conversation_or_session_shape")
    return chunks


def web_provider_markers(provider: str) -> tuple[str, ...]:
    return GPT_EXPORT_NAME_MARKERS if provider == "gpt" else CLAUDE_EXPORT_NAME_MARKERS


def has_web_name_marker(path: Path, provider: str) -> bool:
    lower = path.name.lower()
    return any(marker in lower for marker in web_provider_markers(provider))


def export_root_names(path: Path) -> set[str]:
    names: set[str] = set()
    if path.is_dir():
        for child in path.rglob("*"):
            if child.is_file():
                names.add(child.name.lower())
        return names
    if path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                for info in archive.infolist():
                    if not info.is_dir():
                        names.add(Path(info.filename).name.lower())
        except (OSError, zipfile.BadZipFile):
            return names
        return names
    names.add(path.name.lower())
    return names


def export_names_match_provider(path: Path, provider: str) -> bool:
    names = export_root_names(path)
    has_numbered_gpt_conversations = any(re.fullmatch(r"conversations-\d+\.json", name) for name in names)
    has_generic_conversations = "conversations.json" in names
    if provider == "gpt":
        return bool(
            has_numbered_gpt_conversations
            or (
                has_generic_conversations
                and (
                    "chat.html" in names
                    or "conversation_asset_file_names.json" in names
                    or "message_feedback.json" in names
                    or "shared_conversations.json" in names
                    or "user.json" in names
                )
            )
        )
    return bool(has_generic_conversations and ("users.json" in names or "memories.json" in names))


def conversation_matches_provider(row: dict[str, Any], provider: str) -> bool:
    if provider == "gpt":
        return isinstance(row.get("mapping"), dict)
    if not isinstance(row.get("chat_messages"), list):
        return False
    expected = {"uuid", "name", "created_at", "updated_at"}
    return expected.issubset(row.keys())


def export_member_payloads(path: Path) -> list[tuple[str, list[tuple[str, Any]], str, str]]:
    """Return export members as source_path, payloads, reject_reason, detail."""
    members: list[tuple[str, list[tuple[str, Any]], str, str]] = []
    if path.is_dir():
        for member in sorted((child for child in path.rglob("*") if child.is_file()), key=lambda item: str(item)):
            suffix = member.suffix.lower()
            if suffix not in WEB_EXPORT_SCAN_SUFFIXES:
                members.append((str(member), [], "sidecar_non_chat_file", suffix))
                continue
            if suffix not in WEB_EXPORT_PARSE_SUFFIXES:
                members.append((str(member), [], "sidecar_non_chat_file", suffix))
                continue
            try:
                if member.stat().st_size > WEB_EXPORT_MAX_MEMBER_BYTES:
                    members.append((str(member), [], "export_member_too_large", str(member.stat().st_size)))
                    continue
                data = member.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                members.append((str(member), [], "read_error", str(exc)))
                continue
            payloads = parse_export_text(member.name, data, member.name.lower())
            members.append((str(member), payloads, "" if payloads else "no_parseable_export_payload", ""))
        return members
    if path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                for info in sorted(archive.infolist(), key=lambda item: item.filename):
                    if info.is_dir():
                        continue
                    member_name = info.filename.lower()
                    suffix = Path(member_name).suffix.lower()
                    source_path = f"{path}::{info.filename}"
                    if suffix not in WEB_EXPORT_SCAN_SUFFIXES:
                        members.append((source_path, [], "sidecar_non_chat_file", suffix))
                        continue
                    if suffix not in WEB_EXPORT_PARSE_SUFFIXES:
                        members.append((source_path, [], "sidecar_non_chat_file", suffix))
                        continue
                    if info.file_size > WEB_EXPORT_MAX_MEMBER_BYTES:
                        members.append((source_path, [], "export_member_too_large", str(info.file_size)))
                        continue
                    try:
                        with archive.open(info) as handle:
                            data = handle.read().decode("utf-8", errors="replace")
                    except OSError as exc:
                        members.append((source_path, [], "read_error", str(exc)))
                        continue
                    label = f"{path.name}:{info.filename}"
                    payloads = parse_export_text(label, data, member_name)
                    members.append((source_path, payloads, "" if payloads else "no_parseable_export_payload", ""))
        except (OSError, zipfile.BadZipFile) as exc:
            members.append((str(path), [], "bad_zip", str(exc)))
        return members
    suffix = path.suffix.lower()
    if suffix not in WEB_EXPORT_PARSE_SUFFIXES:
        return [(str(path), [], "unsupported_export_suffix", suffix)]
    try:
        if path.stat().st_size > WEB_EXPORT_MAX_MEMBER_BYTES:
            return [(str(path), [], "export_member_too_large", str(path.stat().st_size))]
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [(str(path), [], "read_error", str(exc))]
    payloads = parse_export_text(path.name, data, path.name.lower())
    return [(str(path), payloads, "" if payloads else "no_parseable_export_payload", "")]


def path_has_provider_conversation(path: Path, provider: str) -> bool:
    for _source_path, payloads, _reject_reason, _detail in export_member_payloads(path):
        for _label, payload in payloads:
            for row in conversation_candidates(payload):
                if conversation_matches_provider(row, provider):
                    return True
    return False


def candidate_web_export_files(export_dir: Path, provider: str) -> list[Path]:
    if not export_dir.exists():
        return []
    try:
        children = [child for child in export_dir.iterdir() if child.is_file() or child.is_dir()]
    except OSError:
        return []
    children.sort(key=lambda item: safe_mtime(item), reverse=True)
    candidates: list[Path] = []
    accepted_dirs: set[Path] = set()

    for child in children:
        if not child.is_dir():
            continue
        if export_names_match_provider(child, provider) or path_has_provider_conversation(child, provider):
            candidates.append(child)
            accepted_dirs.add(child)

    for child in children:
        if child.is_dir():
            continue
        if child.suffix.lower() == ".zip" and child.with_suffix("") in accepted_dirs:
            continue
        suffix = child.suffix.lower()
        content_match = export_names_match_provider(child, provider) or (
            suffix in WEB_EXPORT_PARSE_SUFFIXES | {".zip"} and path_has_provider_conversation(child, provider)
        )
        marker_match = has_web_name_marker(child, provider) and suffix in WEB_EXPORT_SCAN_SUFFIXES
        if content_match or marker_match:
            candidates.append(child)
    candidates.sort(key=lambda item: safe_mtime(item), reverse=True)
    return candidates


def iter_json_payloads_from_export(path: Path) -> list[tuple[str, Any]]:
    payloads: list[tuple[str, Any]] = []
    for _source_path, member_payloads, reject_reason, _detail in export_member_payloads(path):
        if reject_reason:
            continue
        payloads.extend(member_payloads)
    return payloads


def parse_export_text(label: str, data: str, name: str) -> list[tuple[str, Any]]:
    if name.endswith(".jsonl"):
        rows = []
        for line in data.splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return [(label, rows)] if rows else []
    if name.endswith(".json"):
        try:
            return [(label, json.loads(data))]
        except json.JSONDecodeError:
            return []
    return []


def conversation_candidates(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        if all(isinstance(item, dict) for item in payload):
            return [item for item in payload if looks_like_conversation(item)]
        return []
    if not isinstance(payload, dict):
        return []
    for key in ("conversations", "chats", "threads", "items", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict) and looks_like_conversation(item)]
    if looks_like_conversation(payload):
        return [payload]
    return []


def looks_like_conversation(row: dict[str, Any]) -> bool:
    return any(key in row for key in ("messages", "mapping", "chat_messages", "turns"))


def conversation_text(row: dict[str, Any]) -> str:
    messages = conversation_messages(row)
    if not messages:
        messages = [row]
    fragments = []
    for message in messages:
        fragments.append(extract_message_text(message))
    text = compact_text(" ".join(fragment for fragment in fragments if fragment), 3000)
    if text:
        return text
    return compact_text(
        " ".join(str(row.get(key) or "") for key in ("title", "name", "summary", "uuid", "id", "conversation_id")),
        3000,
    )


def message_role(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    author = message.get("author")
    if isinstance(author, dict) and author.get("role"):
        return str(author["role"])
    return str(message.get("role") or message.get("type") or "")


def message_content_type(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, dict):
        return str(content.get("content_type") or "")
    return ""


def conversation_token_breakdown(row: dict[str, Any]) -> dict[str, int]:
    breakdown = empty_token_breakdown()
    for message in conversation_messages(row):
        text = extract_message_text(message)
        if not text:
            continue
        bucket = bucket_for_role(message_role(message), message_content_type(message))
        breakdown[bucket] += token_count_only(text)
    return breakdown


def conversation_messages(row: dict[str, Any]) -> list[Any]:
    messages: list[Any] = []
    if isinstance(row.get("mapping"), dict):
        for entry in row["mapping"].values():
            if isinstance(entry, dict):
                message = entry.get("message")
                if message:
                    messages.append(message)
    for key in ("messages", "chat_messages", "turns"):
        if isinstance(row.get(key), list):
            messages.extend(row[key])
    return messages


def conversation_model(row: dict[str, Any]) -> str:
    models: list[str] = []
    for key in ("default_model_slug", "model", "model_slug"):
        if row.get(key):
            models.append(str(row[key]))
    for message in conversation_messages(row):
        if not isinstance(message, dict):
            continue
        metadata = message.get("metadata")
        if isinstance(metadata, dict):
            for key in ("model_slug", "model", "selected_github_model"):
                if metadata.get(key):
                    models.append(str(metadata[key]))
    return compact_text(", ".join(dict.fromkeys(models)), 180)


def conversation_archived(row: dict[str, Any]) -> bool:
    return any(bool(row.get(key)) for key in ("is_archived", "archived", "isArchived"))


def conversation_timestamp(row: dict[str, Any], path: Path) -> str:
    for key in ("update_time", "create_time", "created_at", "createdAt", "timestamp"):
        value = row.get(key)
        if value:
            return normalize_timestamp(value)
    return normalize_timestamp(safe_mtime(path))


def web_export_chunks(
    *,
    export_dir: Path,
    provider: str,
    source_id: str,
    source_type: str,
    vector_backend: str,
    limit: int | None = None,
    bric_manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    files = candidate_web_export_files(export_dir, provider)
    chunks: list[dict[str, Any]] = []
    max_chunks = limit
    if bric_manifest is not None and not export_dir.exists():
        record_blocked(bric_manifest, export_dir, "missing_root")
    for path in files:
        for source_path, payloads, reject_reason, detail in export_member_payloads(path):
            if bric_manifest is not None:
                record_discovered(bric_manifest, source_path)
            if reject_reason:
                if bric_manifest is not None:
                    record_reject(bric_manifest, source_path, reject_reason, detail)
                continue
            file_count = 0
            for label, payload in payloads:
                provider_rows = [
                    row for row in conversation_candidates(payload) if conversation_matches_provider(row, provider)
                ]
                for index, row in enumerate(provider_rows):
                    text = conversation_text(row)
                    if not text:
                        continue
                    title = compact_text(row.get("title") or row.get("name") or label, 220)
                    event_at = conversation_timestamp(row, path)
                    record_id = stable_id(source_id, source_path, str(index))
                    chunk = make_chunk(
                        source_record_id=record_id,
                        source_id=source_id,
                        source_type=source_type,
                        bric_id=ASSISTANT_SOURCE_TO_BRIC[source_id],
                        source_path=source_path,
                        event_at=event_at,
                        captured_at=utc_now(),
                        embedding_text=f"{title} {text}",
                        display_summary=f"{provider.upper()} web/export conversation {title}; text held private.",
                        privacy="private_default",
                        exposure="private_default",
                        confidence="exact",
                        sync_status="ready_to_normalize",
                        lineage={
                            "adapter": "palimpsest.assistant_web_export",
                            "raw_source": source_path,
                            "derived_from": [record_id],
                        },
                        manual_review=True,
                        prompt_reason="Assistant web exports are privately indexed but require review before prompt use.",
                        vector_backend=vector_backend,
                        token_text=text,
                        token_breakdown=conversation_token_breakdown(row),
                        model=conversation_model(row),
                        message_count=len(conversation_messages(row)),
                        is_archived=conversation_archived(row),
                        source_usage=row,
                    )
                    chunks.append(chunk)
                    file_count += 1
                    if bric_manifest is not None:
                        record_ingested(bric_manifest, chunk)
                    if max_chunks is not None and len(chunks) >= max_chunks:
                        record_parsed_file(bric_manifest, source_path, file_count) if bric_manifest is not None else None
                        return chunks
            if bric_manifest is not None:
                if file_count:
                    record_parsed_file(bric_manifest, source_path, file_count)
                else:
                    record_reject(bric_manifest, source_path, "no_conversation_records")
    return chunks


def twit_chunks(root: Path, vector_backend: str, limit: int | None = None) -> list[dict[str, Any]]:
    path = root / "sources" / "personal-reservoir" / "intelligence_records.jsonl"
    chunks: list[dict[str, Any]] = []
    for row in iter_jsonl(path, limit):
        record_id = str(row.get("record_id") or row.get("id") or stable_id("twit", str(len(chunks))))
        text = compact_text(
            " ".join(
                str(row.get(key) or "")
                for key in ("title", "summary", "text", "content", "public_summary", "body")
            ),
            3000,
        )
        if not text:
            continue
        event_at = str(row.get("event_at") or row.get("created_at") or row.get("timestamp") or "")
        chunks.append(
            make_chunk(
                source_record_id=record_id,
                source_id="twit-export",
                source_type=str(row.get("source_type") or "twit_export"),
                event_at=event_at,
                captured_at=str(row.get("captured_at") or event_at or utc_now()),
                embedding_text=text,
                display_summary=f"Twit export record {record_id}: {compact_text(text, 240)}",
                privacy=str(row.get("privacy") or "private_default"),
                exposure=str(row.get("exposure") or "private_default"),
                confidence=str(row.get("confidence") or "exact"),
                sync_status=str(row.get("sync_status") or "ready"),
                lineage={
                    "adapter": "palimpsest.twit_export",
                    "raw_source": str(path),
                    "derived_from": [record_id],
                },
                vector_backend=vector_backend,
            )
        )
    return chunks


def meeting_chunks(root: Path, vector_backend: str) -> list[dict[str, Any]]:
    path = root / "meeting-extractor" / "state" / "bric_runs" / "latest.json"
    if not path.exists():
        return []
    payload = load_json(path)
    summary = payload.get("manifest_summary") or {}
    counts = summary.get("counts") or {}
    meeting_id = str(payload.get("meeting_id") or summary.get("meeting_id") or "latest-meeting")
    text = (
        f"Meeting bric {meeting_id} status {payload.get('status')} "
        f"manifest status {summary.get('status')} frames {counts.get('frames_10s')} "
        f"breakdown rows {counts.get('breakdown_rows')} screenshots {counts.get('screenshots')} "
        f"transcript chars {counts.get('transcript_chars')} source preserved {summary.get('source_preserved')}."
    )
    return [
        make_chunk(
            source_record_id=meeting_id,
            source_id="meeting-extractor",
            source_type="meeting_bric",
            event_at=str(payload.get("generated_at_local") or utc_now()),
            captured_at=str(payload.get("generated_at_local") or utc_now()),
            embedding_text=text,
            display_summary=text,
            privacy="private_default",
            exposure="private_default",
            confidence="exact",
            sync_status="ready" if payload.get("status") == "done" else "partial",
            lineage={
                "adapter": "palimpsest.meeting_bric_summary",
                "raw_source": str(path),
                "derived_from": [meeting_id],
            },
            vector_backend=vector_backend,
        )
    ]


def collect_chunks(
    *,
    root: Path = ROOT,
    hooks_db: Path = HOOKS_DB,
    claude_projects: Path = CLAUDE_PROJECTS,
    claude_app_support: Path = CLAUDE_APP_SUPPORT,
    codex_sessions: Path = CODEX_SESSIONS,
    codex_app_support: Path = CODEX_APP_SUPPORT,
    web_export_dir: Path = WEB_EXPORT_DIR,
    limit_per_source: int | None = None,
    vector_backend: str = "jsonl",
    assistant_only: bool = False,
    bric_manifests: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    if not assistant_only:
        chunks.extend(timeline_chunks(root, vector_backend, limit_per_source))
        chunks.extend(source_state_chunks(root, vector_backend, limit_per_source))
        chunks.extend(hook_chunks(hooks_db, vector_backend, limit_per_source))
    manifests = bric_manifests if bric_manifests is not None else {}
    claude_manifest = manifests.get(BRIC_CLAUDE)
    codex_manifest = manifests.get(BRIC_GPT_OPENAI)
    chunks.extend(claude_chunks(claude_projects, vector_backend, limit_per_source, claude_manifest))
    chunks.extend(claude_app_support_chunks(claude_app_support, vector_backend, limit_per_source, claude_manifest))
    chunks.extend(codex_session_chunks(codex_sessions, vector_backend, limit_per_source, codex_manifest))
    chunks.extend(codex_app_support_chunks(codex_app_support, vector_backend, limit_per_source, codex_manifest))
    chunks.extend(
        web_export_chunks(
            export_dir=web_export_dir,
            provider="gpt",
            source_id="assistant-gpt-web-export",
            source_type="chatgpt_web_export",
            vector_backend=vector_backend,
            limit=limit_per_source,
            bric_manifest=manifests.get(BRIC_GPT_OPENAI),
        )
    )
    chunks.extend(
        web_export_chunks(
            export_dir=web_export_dir,
            provider="claude",
            source_id="assistant-claude-web-export",
            source_type="claude_web_export",
            vector_backend=vector_backend,
            limit=limit_per_source,
            bric_manifest=manifests.get(BRIC_CLAUDE),
        )
    )
    if not assistant_only:
        chunks.extend(twit_chunks(root, vector_backend, limit_per_source))
        chunks.extend(meeting_chunks(root, vector_backend))

    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    for chunk in chunks:
        validate_chunk(chunk)
        original_id = chunk["chunk_id"]
        suffix = 2
        while chunk["chunk_id"] in seen:
            chunk["chunk_id"] = stable_id(str(suffix), original_id)
            suffix += 1
        seen.add(chunk["chunk_id"])
        validated.append(chunk)
    return validated


def assistant_bric_manifests(
    *,
    claude_projects: Path,
    claude_app_support: Path,
    codex_sessions: Path,
    codex_app_support: Path,
    web_export_dir: Path,
) -> dict[str, dict[str, Any]]:
    return {
        BRIC_GPT_OPENAI: new_bric_manifest(BRIC_GPT_OPENAI, [web_export_dir, codex_sessions, codex_app_support]),
        BRIC_CLAUDE: new_bric_manifest(BRIC_CLAUDE, [web_export_dir, claude_projects, claude_app_support]),
    }


def simple_score(query: str, chunk: dict[str, Any]) -> int:
    terms = {term for term in re.split(r"[^a-z0-9]+", query.lower()) if len(term) > 2}
    if not terms:
        return 0
    haystack = f"{chunk['display_summary']} {chunk['embedding_text']} {chunk['source_id']} {chunk['source_type']}".lower()
    return sum(1 for term in terms if term in haystack)


def is_prompt_allowed(chunk: dict[str, Any], consumer: str = CONSUMER) -> bool:
    return (
        chunk.get("prompt_use", {}).get("allowed") is True
        and consumer in set(chunk.get("allowed_consumers") or [])
        and chunk.get("sync_status") != "blocked"
        and chunk.get("exposure") != "blocked_public"
        and chunk.get("privacy") != "secret_candidate"
    )


def query_context_packet(chunks: list[dict[str, Any]], query: str, limit: int = 6) -> dict[str, Any]:
    scored = [(simple_score(query, chunk), chunk) for chunk in chunks]
    matches = [chunk for score, chunk in sorted(scored, key=lambda item: item[0], reverse=True) if score > 0]
    allowed = [chunk for chunk in matches if is_prompt_allowed(chunk)][:limit]
    excluded = [chunk for chunk in matches if not is_prompt_allowed(chunk)]
    return {
        "schema": "palimpsest.hook_context_packet.v1",
        "generated_at": utc_now(),
        "consumer": CONSUMER,
        "query": query,
        "mode": "summary_only",
        "raw_text_included": False,
        "excluded_blocked_or_unapproved_count": len(excluded),
        "items": [
            {
                "chunk_id": chunk["chunk_id"],
                "source_ref": {
                    "source_record_id": chunk["source_record_id"],
                    "source_id": chunk["source_id"],
                    "source_type": chunk["source_type"],
                    "bric_id": chunk["bric_id"],
                    "source_path": chunk["source_path"],
                    "parser_status": chunk["parser_status"],
                    "event_at": chunk["event_at"],
                },
                "summary": chunk["display_summary"],
                "confidence": chunk["confidence"],
                "privacy": chunk["privacy"],
                "exposure": chunk["exposure"],
                "sync_status": chunk["sync_status"],
                "why_matched": "simple metadata/text term match; embedding backend not required for this dry-run",
            }
            for chunk in allowed
        ],
    }


def backend_status() -> dict[str, Any]:
    has_lancedb = importlib.util.find_spec("lancedb") is not None
    return {
        "preferred": "lancedb",
        "active": "lancedb" if has_lancedb else "jsonl_fallback",
        "lancedb_available": has_lancedb,
        "install_attempted": False,
    }


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def source_counts(chunks: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for chunk in chunks:
        counts[chunk["source_id"]] = counts.get(chunk["source_id"], 0) + 1
    return dict(sorted(counts.items()))


def bric_counts(chunks: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for chunk in chunks:
        bric_id = str(chunk.get("bric_id") or "")
        counts[bric_id] = counts.get(bric_id, 0) + 1
    return dict(sorted(counts.items()))


def assistant_timeline_records(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for chunk in chunks:
        if chunk.get("bric_id") not in ASSISTANT_BRIC_IDS:
            continue
        rows.append(
            {
                "record_id": chunk["chunk_id"],
                "event_at": chunk["event_at"],
                "captured_at": chunk["captured_at"],
                "source_id": chunk["source_id"],
                "source_type": chunk["source_type"],
                "bric_id": chunk["bric_id"],
                "source_path": chunk["source_path"],
                "source_record_id": chunk["source_record_id"],
                "parser_status": chunk["parser_status"],
                "title": chunk["display_summary"],
                "summary": chunk["display_summary"],
                "confidence": chunk["confidence"],
                "privacy": chunk["privacy"],
                "exposure": chunk["exposure"],
                "lineage": chunk["lineage"],
                "sync_status": chunk["sync_status"],
                "hash": chunk["hash"],
                "chat_token_count": chunk.get("chat_token_count", 0),
                "input_token_count": chunk.get("input_token_count", 0),
                "output_token_count": chunk.get("output_token_count", 0),
                "tool_token_count": chunk.get("tool_token_count", 0),
                "thinking_token_count": chunk.get("thinking_token_count", 0),
                "other_token_count": chunk.get("other_token_count", 0),
                "chat_word_count": chunk.get("chat_word_count", 0),
                "token_source": chunk.get("token_source", ""),
                "model": chunk.get("model", ""),
                "message_count": chunk.get("message_count", 0),
                "is_archived": bool(chunk.get("is_archived", False)),
            }
        )
    return rows


def build_index(
    *,
    root: Path = ROOT,
    private_root: Path = PRIVATE_ROOT,
    hooks_db: Path = HOOKS_DB,
    claude_projects: Path = CLAUDE_PROJECTS,
    claude_app_support: Path = CLAUDE_APP_SUPPORT,
    codex_sessions: Path = CODEX_SESSIONS,
    codex_app_support: Path = CODEX_APP_SUPPORT,
    web_export_dir: Path = WEB_EXPORT_DIR,
    limit_per_source: int | None = None,
    write_private: bool = False,
    query: str | None = None,
    assistant_only: bool = False,
) -> dict[str, Any]:
    backend = backend_status()
    vector_backend = "lancedb" if backend["lancedb_available"] else "jsonl"
    manifests = assistant_bric_manifests(
        claude_projects=claude_projects,
        claude_app_support=claude_app_support,
        codex_sessions=codex_sessions,
        codex_app_support=codex_app_support,
        web_export_dir=web_export_dir,
    )
    chunks = collect_chunks(
        root=root,
        hooks_db=hooks_db,
        claude_projects=claude_projects,
        claude_app_support=claude_app_support,
        codex_sessions=codex_sessions,
        codex_app_support=codex_app_support,
        web_export_dir=web_export_dir,
        limit_per_source=limit_per_source,
        vector_backend=vector_backend,
        assistant_only=assistant_only,
        bric_manifests=manifests,
    )
    manifests = {bric_id: finalize_bric_manifest(manifest) for bric_id, manifest in manifests.items()}
    packet = query_context_packet(chunks, query) if query else None
    manifest = {
        "schema": "palimpsest.rag_private_index_manifest.v1",
        "generated_at": utc_now(),
        "root": str(root),
        "private_root": str(private_root),
        "write_private": write_private,
        "backend": backend,
        "chunk_count": len(chunks),
        "source_counts": source_counts(chunks),
        "bric_counts": bric_counts(chunks),
        "assistant_only": assistant_only,
        "assistant_bric_manifests": manifests,
        "assistant_contract": {
            "local_brics": [
                "palimpsest-ai-ingest-gpt-openai",
                "palimpsest-ai-ingest-claude",
            ],
            "internal_source_lanes": [
                "assistant-gpt-web-export",
                "codex-session-jsonl",
                "codex-app-support",
                "assistant-claude-web-export",
                "claude-jsonl",
                "claude-desktop-app-support",
            ],
            "later_47_brics": [
                "palimpsest-ai-ingest-47-claude-later",
                "palimpsest-ai-ingest-47-gpt-later",
            ],
            "raw_text_in_git": False,
            "web_exports_dir": str(web_export_dir),
            "codex_app_support_dir": str(codex_app_support),
            "remote_47_policy": "manual export on .47 only; no SSH/SFTP/SCP/rsync or remote probing from this tool",
        },
        "required_fields": sorted(REQUIRED_FIELDS),
        "policy": {
            "tracked_repo_contains_embedding_text": False,
            "prompt_packets_include_raw_text": False,
            "blocked_or_unapproved_sources_excluded": True,
        },
    }
    if packet:
        manifest["query_packet"] = packet
    if write_private:
        write_jsonl(private_root / "chunks" / "retrieval_chunks.jsonl", chunks)
        write_jsonl(private_root / "timeline" / "assistant_ingestion_records.jsonl", assistant_timeline_records(chunks))
        write_json(private_root / "manifests" / "latest.json", manifest)
        write_json(private_root / "manifests" / "assistant-brics" / "latest.json", manifests)
        for bric_id, bric_manifest in manifests.items():
            write_json(private_root / "manifests" / "assistant-brics" / f"{bric_id}.json", bric_manifest)
        if packet:
            write_json(private_root / "context_packets" / "latest.json", packet)
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--private-root", type=Path, default=PRIVATE_ROOT)
    parser.add_argument("--hooks-db", type=Path, default=HOOKS_DB)
    parser.add_argument("--claude-projects", type=Path, default=CLAUDE_PROJECTS)
    parser.add_argument("--claude-app-support", type=Path, default=CLAUDE_APP_SUPPORT)
    parser.add_argument("--codex-sessions", type=Path, default=CODEX_SESSIONS)
    parser.add_argument("--codex-app-support", type=Path, default=CODEX_APP_SUPPORT)
    parser.add_argument("--web-export-dir", type=Path, default=WEB_EXPORT_DIR)
    parser.add_argument("--limit-per-source", type=int, default=None)
    parser.add_argument("--assistant-only", action="store_true")
    parser.add_argument("--query", default="")
    parser.add_argument("--write-private", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print the redacted manifest as JSON.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest = build_index(
        root=args.root,
        private_root=args.private_root,
        hooks_db=args.hooks_db,
        claude_projects=args.claude_projects,
        claude_app_support=args.claude_app_support,
        codex_sessions=args.codex_sessions,
        codex_app_support=args.codex_app_support,
        web_export_dir=args.web_export_dir,
        limit_per_source=args.limit_per_source,
        write_private=args.write_private and not args.dry_run,
        query=args.query or None,
        assistant_only=args.assistant_only,
    )
    if args.json:
        print(json.dumps(manifest, indent=2, sort_keys=True))
    else:
        print(
            "chunks={chunk_count} backend={backend} private_write={private_write}".format(
                chunk_count=manifest["chunk_count"],
                backend=manifest["backend"]["active"],
                private_write=manifest["write_private"],
            )
        )
        if manifest.get("query_packet"):
            packet = manifest["query_packet"]
            print(
                "query_items={items} excluded={excluded} raw_text_included={raw}".format(
                    items=len(packet["items"]),
                    excluded=packet["excluded_blocked_or_unapproved_count"],
                    raw=packet["raw_text_included"],
                )
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
