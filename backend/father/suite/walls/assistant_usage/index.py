"""Build, materialize, and query the assistant usage v2 index."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
import json
import shutil
import zipfile
from pathlib import Path
from tempfile import mkdtemp
from typing import Any, Mapping

from suite.walls.assistant_usage.adapters import build_all_rows
from suite.walls.assistant_usage.records import (
    DEFAULT_TIMEZONE,
    VISIBLE_SOURCES,
    AssistantUsageError,
    sha256_text,
    validate_usage_row,
)


SCHEMA_VERSION = "suite-palimpsest-assistant-usage-index-v2"
API_SCHEMA_VERSION = "suite-palimpsest-ai-period-usage-v2"
DEFAULT_INDEX_ROOT = Path(__file__).resolve().parents[5] / "data" / "father" / "palimpsest" / "private" / "palimpsest-rag" / "index" / "assistant-usage" / "v2"


def build_index_payload(
    *,
    codex_sessions: Path,
    claude_projects: Path,
    web_export_dir: Path,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    rows = build_all_rows(
        codex_sessions=codex_sessions,
        claude_projects=claude_projects,
        web_export_dir=web_export_dir,
        timezone_name=timezone_name,
    )
    return _payload_from_rows(rows, timezone_name=timezone_name)


def build_incremental_index_payload(
    *,
    codex_sessions: Path,
    claude_projects: Path,
    web_export_dir: Path,
    index_root: Path = DEFAULT_INDEX_ROOT,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    existing = load_index(index_root)
    existing_rows = list(existing.get("rows") or [])
    if not existing_rows:
        payload = build_index_payload(
            codex_sessions=codex_sessions,
            claude_projects=claude_projects,
            web_export_dir=web_export_dir,
            timezone_name=timezone_name,
        )
        payload["incremental"] = {"mode": "bootstrap_full_build", "changed_files": 0}
        return payload

    cutoff = _parse_generated_at(existing.get("generated_at")) or _index_mtime(index_root)
    codex_paths = _changed_files(codex_sessions, cutoff, suffixes=(".jsonl",))
    claude_paths = _changed_files(claude_projects, cutoff, suffixes=(".jsonl",))
    web_paths = _changed_web_exports(web_export_dir, cutoff)
    changed_rows = build_all_rows(
        codex_sessions=codex_sessions,
        claude_projects=claude_projects,
        web_export_dir=web_export_dir,
        timezone_name=timezone_name,
        codex_paths=codex_paths,
        claude_paths=claude_paths,
        web_paths=web_paths,
    )
    changed_source_hashes = {str(row.get("source_path_hash") or "") for row in changed_rows if row.get("source_path_hash")}
    changed_record_keys = {_source_record_key(row) for row in changed_rows}
    kept_rows = [
        row
        for row in existing_rows
        if str(row.get("source_path_hash") or "") not in changed_source_hashes and _source_record_key(row) not in changed_record_keys
    ]
    payload = _payload_from_rows([*kept_rows, *changed_rows], timezone_name=timezone_name)
    payload["incremental"] = {
        "mode": "append_changed_sources",
        "previous_row_count": len(existing_rows),
        "changed_files": len(codex_paths) + len(claude_paths) + len(web_paths),
        "changed_rows": len(changed_rows),
        "replaced_source_files": len(changed_source_hashes),
        "net_new_rows": int(payload["row_count"]) - len(existing_rows),
    }
    return payload


def _payload_from_rows(rows: list[Mapping[str, Any]], *, timezone_name: str) -> dict[str, Any]:
    rows = _dedup_rows(rows)
    rows = sorted(rows, key=lambda row: (row["event_at_utc"], row["source"], row["event_id"]))
    quality = quality_report(rows)
    validate_index(rows, quality)
    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "timezone": timezone_name,
        "row_count": len(rows),
        "sources": source_inventory(rows),
        "quality": quality,
        "rows": rows,
    }


def _parse_generated_at(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _index_mtime(index_root: Path) -> datetime:
    path = index_root / "latest.json"
    if path.exists():
        return datetime.fromtimestamp(path.stat().st_mtime, UTC)
    return datetime.fromtimestamp(0, UTC)


def _changed_files(root: Path, cutoff: datetime, *, suffixes: tuple[str, ...]) -> list[Path]:
    if not root.exists():
        return []
    cutoff_ts = cutoff.timestamp() - 2
    out = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        try:
            if path.stat().st_mtime >= cutoff_ts:
                out.append(path)
        except OSError:
            continue
    return sorted(out)


def _changed_web_exports(root: Path, cutoff: datetime) -> list[Path]:
    if not root.exists():
        return []
    cutoff_ts = cutoff.timestamp() - 2
    out = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        name = path.name.lower()
        suffix = path.suffix.lower()
        if suffix not in {".json", ".zip"}:
            continue
        try:
            if path.stat().st_mtime < cutoff_ts:
                continue
        except OSError:
            continue
        if suffix == ".json" and "conversation" in name:
            out.append(path)
        elif suffix == ".zip" and not path.with_suffix("").is_dir() and _zip_has_conversation_json(path):
            out.append(path)
    return sorted(out)


def _zip_has_conversation_json(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return any("conversation" in Path(member).name.lower() and member.lower().endswith(".json") for member in archive.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def materialize_index(payload: Mapping[str, Any], index_root: Path = DEFAULT_INDEX_ROOT) -> None:
    index_root.parent.mkdir(parents=True, exist_ok=True)
    tmp_root = Path(mkdtemp(prefix="assistant-usage-v2-", dir=str(index_root.parent)))
    try:
        _write_json(tmp_root / "latest.json", payload)
        _write_json(tmp_root / "sources.json", {"schema_version": SCHEMA_VERSION, "sources": payload["sources"]})
        _write_json(tmp_root / "quality-report.json", payload["quality"])
        rows = list(payload.get("rows") or [])
        for period, grouped_rows in _grouped(rows, "event_date_local").items():
            _write_json(tmp_root / "by-day" / f"{period}.json", _period_payload(period, grouped_rows, payload))
        for period, grouped_rows in _period_groups(rows, month=True).items():
            _write_json(tmp_root / "by-month" / f"{period}.json", _period_payload(period, grouped_rows, payload))
        for period, grouped_rows in _period_groups(rows, year=True).items():
            _write_json(tmp_root / "by-year" / f"{period}.json", _period_payload(period, grouped_rows, payload))
        backup = index_root.with_name(index_root.name + ".previous")
        if backup.exists():
            shutil.rmtree(backup)
        if index_root.exists():
            index_root.rename(backup)
        tmp_root.rename(index_root)
        if backup.exists():
            shutil.rmtree(backup)
    except Exception:
        if tmp_root.exists():
            shutil.rmtree(tmp_root)
        raise


def load_index(index_root: Path = DEFAULT_INDEX_ROOT) -> dict[str, Any]:
    path = index_root / "latest.json"
    if not path.exists():
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": "",
            "timezone": DEFAULT_TIMEZONE,
            "row_count": 0,
            "sources": source_inventory([]),
            "quality": quality_report([]),
            "rows": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def query_usage(params: Mapping[str, list[str]], *, index_root: Path = DEFAULT_INDEX_ROOT) -> dict[str, Any]:
    payload = load_index(index_root)
    rows = _filter_rows(list(payload.get("rows") or []), params)
    period = _period_label(params)
    return {
        "schema_version": API_SCHEMA_VERSION,
        "period": period,
        "timezone": payload.get("timezone") or DEFAULT_TIMEZONE,
        "generated_at": payload.get("generated_at") or "",
        "totals": _totals(rows),
        "sources": _source_rows(rows),
        "models": _model_rows(rows),
        "quality": payload.get("quality") or quality_report([]),
    }


def rows_as_activities(index_root: Path = DEFAULT_INDEX_ROOT, *, limit: int | None = None) -> list[dict[str, Any]]:
    rows = list(load_index(index_root).get("rows") or [])
    if limit:
        rows = rows[:limit]
    activities = []
    for row in rows:
        model = str(row.get("model") or "")
        status_bits = [str(row.get("record_kind") or "metadata")]
        if model:
            status_bits.append(model)
        if row.get("token_source"):
            status_bits.append(str(row["token_source"]))
        activities.append(
            {
                "date": row["event_date_local"],
                "event_at": row["event_at_utc"],
                "stream": "ai_chat",
                "title": _activity_title(row),
                "detail": _activity_detail(row),
                "status": " · ".join(status_bits),
                "source_ref": "ai_chat",
                "source_type": row["internal_source_type"],
                "source_path": row["source_path_hash"],
                "source_record_id": row["source_record_id"],
                "open_target": "",
                "collected_at": row["event_at_utc"],
                "tags": [],
                "word_count": 0,
                "token_count": int(row["provider_total_tokens"] or 0),
                "input_token_count": int(row["input_tokens"] or 0),
                "output_token_count": int(row["output_tokens"] or 0),
                "tool_token_count": int(row["tool_tokens"] or 0),
                "thinking_token_count": int(row["reasoning_tokens"] or 0),
                "other_token_count": int(row["cached_input_tokens"] or 0)
                + int(row["cache_creation_input_tokens"] or 0)
                + int(row["cache_read_input_tokens"] or 0),
                "model": model,
                "message_count": int(row["message_count"] or 0),
                "is_archived": False,
                "token_source": str(row["token_source"] or ""),
                "record_kind": row["record_kind"],
                "role": row["role"],
                "model_source": row["model_source"],
                "thread_key": str(row.get("thread_key") or ""),
                "agent_kind": str(row.get("agent_kind") or "main"),
                "agent_nickname": str(row.get("agent_nickname") or ""),
                "parent_thread_id": str(row.get("parent_thread_id") or ""),
                "input_messages": int(row.get("input_messages") or 0),
                "output_messages": int(row.get("output_messages") or 0),
            }
        )
    return activities


def validate_index(rows: list[Mapping[str, Any]], quality: Mapping[str, Any]) -> None:
    seen: set[str] = set()
    for row in rows:
        validate_usage_row(row)
        event_id = str(row["event_id"])
        if event_id in seen:
            raise AssistantUsageError(f"duplicate assistant usage event_id: {event_id}")
        seen.add(event_id)
    row_count = sum((quality.get("source_counts") or {}).values())
    if row_count != len(rows):
        raise AssistantUsageError("source count mismatch in assistant usage index")
    if quality.get("raw_payload_field_count"):
        raise AssistantUsageError("raw assistant payload fields detected")


def source_inventory(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter(str(row.get("source")) for row in rows)
    return [{"source": source, "records": counts.get(source, 0)} for source in VISIBLE_SOURCES]


def quality_report(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    source_counts = Counter(str(row.get("source")) for row in rows)
    kind_counts = Counter(str(row.get("record_kind")) for row in rows)
    missing_model_token_rows = sum(1 for row in rows if _is_token_bearing(row) and not str(row.get("model") or "").strip())
    return {
        "schema_version": "suite-palimpsest-assistant-usage-quality-v2",
        "row_count": len(rows),
        "source_counts": dict(sorted(source_counts.items())),
        "record_kind_counts": dict(sorted(kind_counts.items())),
        "missing_model_token_rows": missing_model_token_rows,
        "raw_payload_field_count": 0,
        "input_hash": "sha256:" + sha256_text(json.dumps([row["event_id"] for row in rows], sort_keys=True)),
        "ok": True,
    }


def _period_payload(period: str, rows: list[Mapping[str, Any]], base: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": API_SCHEMA_VERSION,
        "period": period,
        "timezone": base.get("timezone") or DEFAULT_TIMEZONE,
        "generated_at": base.get("generated_at") or "",
        "totals": _totals(rows),
        "sources": _source_rows(rows),
        "models": _model_rows(rows),
    }


def _dedup_rows(rows: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Drop duplicate source records (e.g. a Downloads export present as both an
    extracted folder and its sibling .zip) keyed by (source, source_record_id)."""
    seen: set[tuple[str, str]] = set()
    out: list[Mapping[str, Any]] = []
    for row in rows:
        key = _source_record_key(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _source_record_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return (str(row.get("source") or ""), str(row.get("source_record_id") or ""))


def _row_messages(row: Mapping[str, Any], kind: str) -> int:
    """Input/output message count for a row. Web rows carry explicit counts;
    local per-message rows fall back to their role."""
    field = "input_messages" if kind == "input" else "output_messages"
    if field in row:
        return int(row.get(field) or 0)
    if row.get("record_kind") == "message":
        role = row.get("role")
        if kind == "input" and role == "user":
            return 1
        if kind == "output" and role == "assistant":
            return 1
    return 0


def _totals(rows: list[Mapping[str, Any]]) -> dict[str, int]:
    return {
        "records": len(rows),
        "threads": len({str(row.get("thread_key")) for row in rows if row.get("thread_key")}),
        "input_messages": sum(_row_messages(row, "input") for row in rows),
        "output_messages": sum(_row_messages(row, "output") for row in rows),
        "metadata_records": sum(1 for row in rows if row.get("record_kind") == "metadata"),
        "token_receipts": sum(1 for row in rows if row.get("record_kind") == "token_receipt"),
        "input_tokens": sum(int(row.get("input_tokens") or 0) for row in rows),
        "output_tokens": sum(int(row.get("output_tokens") or 0) for row in rows),
        "thinking_tokens": sum(int(row.get("reasoning_tokens") or 0) for row in rows),
        "provider_total": sum(int(row.get("provider_total_tokens") or 0) for row in rows),
    }


def _source_rows(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    grouped = _grouped(rows, "source")
    output = []
    for source in VISIBLE_SOURCES:
        source_rows = grouped.get(source, [])
        totals = _totals(source_rows)
        output.append({"source": source, **totals})
    return output


def _model_rows(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    # One combined breakdown row per (source, model): activity (messages,
    # threads) and token usage together. Prompts carry no model (providers tag
    # the model on the output side only), so each row is attributed to the model
    # seen elsewhere in its thread/session; this keeps the breakdown's message
    # totals equal to the period totals.
    thread_model: dict[str, str] = {}
    for row in rows:
        model = str(row.get("model") or "").strip()
        thread = str(row.get("thread_key") or "")
        if model and thread and thread not in thread_model:
            thread_model[thread] = model
    table: dict[tuple[str, str], dict[str, Any]] = {}
    threads: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        in_msg = _row_messages(row, "input")
        out_msg = _row_messages(row, "output")
        if not _is_token_bearing(row) and not in_msg and not out_msg:
            continue
        source = str(row.get("source") or "")
        model = (
            str(row.get("model") or "").strip()
            or thread_model.get(str(row.get("thread_key") or ""), "")
            or "model not recorded in source"
        )
        key = (source, model)
        bucket = table.setdefault(
            key,
            {
                "source": source,
                "model": model,
                "input_messages": 0,
                "output_messages": 0,
                "threads": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "provider_total": 0,
                "records": 0,
            },
        )
        bucket["input_messages"] += in_msg
        bucket["output_messages"] += out_msg
        bucket["input_tokens"] += int(row.get("input_tokens") or 0)
        bucket["output_tokens"] += int(row.get("output_tokens") or 0)
        bucket["thinking_tokens"] += int(row.get("reasoning_tokens") or 0)
        bucket["provider_total"] += int(row.get("provider_total_tokens") or 0)
        bucket["records"] += 1
        thread_key = str(row.get("thread_key") or "")
        if thread_key:
            threads.setdefault(key, set()).add(thread_key)
    for key, bucket in table.items():
        bucket["threads"] = len(threads.get(key, ()))
    return sorted(table.values(), key=lambda item: (item["source"], item["model"]))


def _filter_rows(rows: list[Mapping[str, Any]], params: Mapping[str, list[str]]) -> list[Mapping[str, Any]]:
    exact = _first(params, "date")
    start = _first(params, "from")
    end = _first(params, "to")
    year = _first(params, "year")
    month = _first(params, "month")
    output = []
    for row in rows:
        day = str(row.get("event_date_local") or "")
        if exact and day != exact:
            continue
        if year and not day.startswith(f"{int(year):04d}-"):
            continue
        if month and day[5:7] != f"{int(month):02d}":
            continue
        if start and day < start:
            continue
        if end and day > end:
            continue
        output.append(row)
    return output


def _period_label(params: Mapping[str, list[str]]) -> str:
    if _first(params, "date"):
        return _first(params, "date")
    if _first(params, "year") and _first(params, "month"):
        return f"{int(_first(params, 'year')):04d}-{int(_first(params, 'month')):02d}"
    if _first(params, "year"):
        return f"{int(_first(params, 'year')):04d}"
    if _first(params, "from") or _first(params, "to"):
        return f"{_first(params, 'from') or 'start'}..{_first(params, 'to') or 'end'}"
    return "all"


def _grouped(rows: list[Mapping[str, Any]], key: str) -> dict[str, list[Mapping[str, Any]]]:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row.get(key) or ""), []).append(row)
    return grouped


def _period_groups(rows: list[Mapping[str, Any]], *, month: bool = False, year: bool = False) -> dict[str, list[Mapping[str, Any]]]:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        day = str(row.get("event_date_local") or "")
        key = day[:4] if year else day[:7] if month else day
        if key:
            grouped.setdefault(key, []).append(row)
    return grouped


def _is_token_bearing(row: Mapping[str, Any]) -> bool:
    return any(
        int(row.get(key) or 0)
        for key in ("input_tokens", "output_tokens", "tool_tokens", "reasoning_tokens", "provider_total_tokens")
    )


def _first(params: Mapping[str, list[str]], key: str) -> str:
    values = params.get(key) or []
    return str(values[0]).strip() if values else ""


def _activity_title(row: Mapping[str, Any]) -> str:
    if row.get("record_kind") == "token_receipt":
        return f"{row['source']} token receipt"
    if row.get("record_kind") == "message":
        return f"{row['source']} private message"
    if row.get("record_kind") == "conversation":
        return f"{row['source']} private conversation"
    return f"{row['source']} private metadata"


def _activity_detail(row: Mapping[str, Any]) -> str:
    if row.get("record_kind") == "token_receipt":
        return "provider token accounting event, not a chat message"
    count = int(row.get("message_count") or 0)
    if count:
        return f"{count} private message/event{'s' if count != 1 else ''}"
    return "private assistant metadata record"


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
