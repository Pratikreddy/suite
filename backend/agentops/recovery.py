"""Truthful one-time migration from Claude's frozen Agent Ops recovery database."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from .repository import write_agentops_entry


UNKNOWN_EFFECTIVE_AT = "1970-01-01T00:00:00+00:00"
GIT_FIRST_SEEN_EFFECTIVE_AT = "2026-04-06T15:55:20+00:00"
GIT_FIRST_SEEN_COMMIT = "f1208f8268cf11ac1269ea70223f758f36672681"
GIT_DATED_SOURCE_IDS = frozenset(
    {
        "ledger-hub_note-undated-01d2ca1aed13",
        "ledger-hub_note-undated-10e724fd9507",
        "ledger-hub_note-undated-789f7c275a34",
        "ledger-hub_note-undated-c5d5abab9786",
    }
)
ALLOWED_TYPES = frozenset(
    {"task", "note", "incident", "question", "answer", "research", "mistake", "approval"}
)
ALLOWED_STATUSES = frozenset(
    {"draft", "active", "completed", "superseded", "cancelled", "blocked"}
)


class AgentOpsRecoveryError(RuntimeError):
    pass


def _full_summaries(path: Path) -> tuple[dict[str, str], int]:
    summaries: dict[str, str] = {}
    invalid = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            invalid += 1
            continue
        if not isinstance(row, dict) or not row.get("id"):
            continue
        summaries[str(row["id"])] = str(row.get("summary") or "")
    return summaries, invalid


def _mapping(cursor: Any, row: Any) -> dict[str, Any]:
    if isinstance(row, Mapping):
        return dict(row)
    columns = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
    return dict(zip(columns, row, strict=True))


def read_frozen_rows(connection: Any) -> tuple[dict[str, Any], ...]:
    try:
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:  # pragma: no cover
        raise AgentOpsRecoveryError("psycopg2 is required") from exc
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT agentops_id, source_record_id, title, summary, kind, label,
                   source_lane_id, source_system, happened_at, event_at,
                   privacy_level, metadata_json, content_hash,
                   source_artifact_id, source_artifact_path,
                   source_artifact_sha256, source_event_id, sync_status,
                   parse_status, created_at
            FROM agentops
            ORDER BY source_record_id, agentops_id
            """
        )
        rows = tuple(_mapping(cursor, row) for row in cursor.fetchall())
    connection.rollback()
    if len(rows) != 2560:
        raise AgentOpsRecoveryError(f"expected 2,560 frozen rows, found {len(rows):,}")
    if len({str(row["source_record_id"]) for row in rows}) != len(rows):
        raise AgentOpsRecoveryError("frozen source_record_id values are not unique")
    return rows


def _logical_key(source_record_id: str) -> str:
    safe = re.sub(r"[^a-z0-9._:/-]+", "-", source_record_id.lower()).strip("-.")
    prefix = "recovery.agentops."
    if len(prefix + safe) <= 240:
        return prefix + safe
    digest = hashlib.sha256(source_record_id.encode()).hexdigest()[:20]
    return prefix + safe[: 240 - len(prefix) - 21] + "-" + digest


def _owner(value: object) -> str:
    safe = re.sub(r"[^A-Za-z0-9._:@/-]+", "-", str(value or "unknown-agent")).strip("-")
    return (safe or "unknown-agent")[:160]


def _old_metadata(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return dict(parsed) if isinstance(parsed, dict) else {}
    return {}


def _timestamp(row: Mapping[str, Any]) -> tuple[str, str, dict[str, Any]]:
    source_id = str(row["source_record_id"])
    if "-undated-" in source_id:
        if source_id in GIT_DATED_SOURCE_IDS:
            return (
                GIT_FIRST_SEEN_EFFECTIVE_AT,
                "git_first_seen",
                {
                    "git_commit": GIT_FIRST_SEEN_COMMIT,
                    "git_history_rule": "clean tracked source file first-add commit",
                },
            )
        return UNKNOWN_EFFECTIVE_AT, "unknown", {
            "unknown_date_label": "Unknown date",
            "rejected_fallbacks": ["today", "import_time", "file_copy_time"],
        }
    raw = str(row.get("event_at") or row.get("happened_at") or "").strip()
    if not raw:
        compact_date = re.search(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", source_id)
        dashed_date = re.search(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)", source_id)
        if compact_date or dashed_date:
            date_text = (
                "-".join(compact_date.groups()) if compact_date else dashed_date.group(1)
            )
            return date_text + "T00:00:00+00:00", "explicit_record_id", {
                "record_id_date": date_text,
            }
        return UNKNOWN_EFFECTIVE_AT, "unknown", {
            "unknown_date_label": "Unknown date",
            "reason": "frozen row has no event_at or happened_at",
            "rejected_fallbacks": ["today", "import_time", "file_copy_time"],
        }
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AgentOpsRecoveryError(
            f"dated row has an invalid event timestamp: {source_id}"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise AgentOpsRecoveryError(f"dated row has no timezone: {source_id}")
    confidence = "explicit_record_id" if parsed.date().isoformat() in source_id else "recovery_parser"
    return parsed.astimezone(timezone.utc).isoformat(), confidence, {}


def _entry_type(value: object) -> str:
    kind = str(value or "").strip().lower()
    return kind if kind in ALLOWED_TYPES else "note"


def _status(value: object) -> str:
    status = str(value or "").strip().lower()
    if status in ALLOWED_STATUSES:
        return status
    if "block" in status:
        return "blocked"
    if status in {"new", "open", "pending", "in_progress"}:
        return "active"
    return "completed"


def _safe_relative_source(value: object) -> str:
    text = str(value or "").strip().replace("\\", "/")
    if not text or text.startswith(("/", "~", "file:")) or ".." in PurePosixPath(text).parts:
        return ""
    return text


def build_recovery_requests(
    frozen_rows: tuple[dict[str, Any], ...],
    full_summaries: Mapping[str, str],
) -> tuple[dict[str, Any], ...]:
    requests: list[dict[str, Any]] = []
    for row in frozen_rows:
        source_id = str(row["source_record_id"])
        old_meta = _old_metadata(row.get("metadata_json"))
        database_summary = str(row.get("summary") or "")
        fullest = str(full_summaries.get(source_id) or database_summary)
        if not fullest.strip():
            fullest = str(row.get("title") or source_id)
        effective_at, confidence, date_evidence = _timestamp(row)
        original_kind = str(row.get("kind") or "note")
        original_status = str(old_meta.get("status") or row.get("sync_status") or "")
        owner = old_meta.get("owner") or "recovery-migration"
        metadata = {
            "recovery_provenance": {
                "database": "suite_old_backend_20260710",
                "table": "agentops",
                "frozen_agentops_id": str(row.get("agentops_id") or ""),
                "source_record_id": source_id,
                "source_lane_id": str(row.get("source_lane_id") or ""),
                "source_system": str(row.get("source_system") or ""),
                "source_artifact_id": str(row.get("source_artifact_id") or ""),
                "source_artifact_path": _safe_relative_source(row.get("source_artifact_path")),
                "source_artifact_sha256": str(row.get("source_artifact_sha256") or ""),
                "frozen_content_hash": str(row.get("content_hash") or ""),
                "full_text_sha256": hashlib.sha256(fullest.encode()).hexdigest(),
                "full_text_recovered_from_ledger": source_id in full_summaries,
                "database_summary_was_truncated": len(fullest) > len(database_summary),
                "parse_status": str(row.get("parse_status") or ""),
                "sync_status": str(row.get("sync_status") or ""),
            },
            "date_confidence": confidence,
            "date_evidence": date_evidence,
            "original_kind": original_kind,
            "original_status": original_status,
            "original_owner": str(owner),
            "original_label": str(row.get("label") or ""),
        }
        logical_key = _logical_key(source_id)
        requests.append(
            {
                "logical_key": logical_key,
                "idempotency_key": "recover-20260710-" + hashlib.sha256(source_id.encode()).hexdigest(),
                "entry_type": _entry_type(original_kind),
                "title": str(row.get("title") or source_id)[:300],
                "content_markdown": fullest,
                "status": _status(original_status),
                "owner_id": _owner(owner),
                "privacy_level": (
                    str(row.get("privacy_level"))
                    if str(row.get("privacy_level")) in {"private", "internal", "public_safe"}
                    else "internal"
                ),
                "effective_at": effective_at,
                "proofs": [],
                "relationships": [],
                "tags": ["recovery", "agentops-history", f"date-confidence:{confidence}"],
                "metadata": metadata,
            }
        )
    if len(requests) != 2560 or len({row["logical_key"] for row in requests}) != 2560:
        raise AgentOpsRecoveryError("recovery request identities are not exactly 2,560 unique keys")
    return tuple(requests)


def migrate_recovery(
    target_connection: Any,
    requests: tuple[dict[str, Any], ...],
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    selected = requests if limit is None else requests[:limit]
    created = 0
    replayed = 0
    confidence = Counter()
    for request in selected:
        entry, was_created = write_agentops_entry(target_connection, request)
        created += int(was_created)
        replayed += int(not was_created)
        confidence[str(entry.metadata.get("date_confidence") or "")] += 1
    return {
        "requested": len(selected),
        "created": created,
        "idempotent_replays": replayed,
        "date_confidence": dict(sorted(confidence.items())),
    }


def recovery_plan(
    frozen_connection: Any,
    full_ledger_path: Path,
) -> tuple[tuple[dict[str, Any], ...], dict[str, Any]]:
    frozen = read_frozen_rows(frozen_connection)
    full, invalid_lines = _full_summaries(full_ledger_path)
    requests = build_recovery_requests(frozen, full)
    confidence = Counter(str(row["metadata"]["date_confidence"]) for row in requests)
    return requests, {
        "frozen_rows": len(frozen),
        "full_ledger_matches": sum(
            bool(row["metadata"]["recovery_provenance"]["full_text_recovered_from_ledger"])
            for row in requests
        ),
        "invalid_ledger_lines_ignored": invalid_lines,
        "date_confidence": dict(sorted(confidence.items())),
        "unknown_current_context_rows": sum(
            row["effective_at"].startswith("2026-")
            and row["metadata"]["date_confidence"] == "unknown"
            for row in requests
        ),
    }
