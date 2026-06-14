"""Metadata-only assistant usage row contract."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


DEFAULT_TIMEZONE = "Asia/Kolkata"
VISIBLE_SOURCES = ("Codex local", "Claude local", "ChatGPT web export", "Claude web export")
RECORD_KINDS = frozenset({"message", "token_receipt", "conversation", "metadata"})
RAW_KEYS = frozenset(
    {"raw_text", "text", "content", "body", "transcript", "messages", "chat_messages", "mapping", "display"}
)
REQUIRED_FIELDS = (
    "event_id",
    "event_at_utc",
    "event_date_local",
    "source",
    "internal_source_type",
    "record_kind",
    "role",
    "model",
    "model_source",
    "source_record_id",
    "source_path_hash",
    "input_tokens",
    "output_tokens",
    "reasoning_tokens",
    "cached_input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "tool_tokens",
    "provider_total_tokens",
    "token_source",
    "message_count",
)


class AssistantUsageError(ValueError):
    """Raised when assistant usage metadata cannot be trusted."""


@dataclass(frozen=True)
class TokenBreakdown:
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cached_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    tool_tokens: int = 0
    provider_total_tokens: int = 0
    token_source: str = "unavailable"
    provider_total_reported: bool = False

    def counted_component_total(self) -> int:
        return self.input_tokens + self.output_tokens + self.tool_tokens


def usage_from_provider(value: Any, *, synthesize_total: bool = False) -> TokenBreakdown:
    usage = value if isinstance(value, Mapping) else {}
    if not usage:
        return TokenBreakdown()
    input_tokens = _int(usage.get("input_tokens") or usage.get("prompt_tokens"))
    output_tokens = _int(usage.get("output_tokens") or usage.get("completion_tokens"))
    reasoning_tokens = _int(usage.get("reasoning_output_tokens"))
    cached_input_tokens = _int(usage.get("cached_input_tokens"))
    cache_creation_input_tokens = _int(usage.get("cache_creation_input_tokens"))
    cache_read_input_tokens = _int(usage.get("cache_read_input_tokens"))
    tool_tokens = _int(usage.get("tool_tokens"))
    if "total_tokens" in usage and usage.get("total_tokens") is not None:
        return TokenBreakdown(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            cached_input_tokens=cached_input_tokens,
            cache_creation_input_tokens=cache_creation_input_tokens,
            cache_read_input_tokens=cache_read_input_tokens,
            tool_tokens=tool_tokens,
            provider_total_tokens=_int(usage.get("total_tokens")),
            token_source="provider_total_tokens",
            provider_total_reported=True,
        )
    if synthesize_total:
        total = (
            input_tokens
            + output_tokens
            + tool_tokens
            + cache_creation_input_tokens
            + cache_read_input_tokens
            + cached_input_tokens
            + reasoning_tokens
        )
        if total:
            return TokenBreakdown(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                cached_input_tokens=cached_input_tokens,
                cache_creation_input_tokens=cache_creation_input_tokens,
                cache_read_input_tokens=cache_read_input_tokens,
                tool_tokens=tool_tokens,
                provider_total_tokens=total,
                token_source="provider_usage_synthesized",
                provider_total_reported=False,
            )
    return TokenBreakdown(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        cached_input_tokens=cached_input_tokens,
        cache_creation_input_tokens=cache_creation_input_tokens,
        cache_read_input_tokens=cache_read_input_tokens,
        tool_tokens=tool_tokens,
        provider_total_tokens=0,
        token_source="provider_usage_details" if any(_int(usage.get(key)) for key in usage) else "unavailable",
        provider_total_reported=False,
    )


def make_usage_row(
    *,
    source: str,
    internal_source_type: str,
    record_kind: str,
    event_at: Any,
    source_path: str | Path,
    source_record_id: str,
    role: str = "",
    model: str = "",
    model_source: str = "",
    message_count: int = 0,
    input_messages: int = 0,
    output_messages: int = 0,
    thread_key: str = "",
    agent_kind: str = "main",
    agent_nickname: str = "",
    parent_thread_id: str = "",
    token_breakdown: TokenBreakdown | None = None,
    timezone_name: str = DEFAULT_TIMEZONE,
    event_id_parts: tuple[str, ...] = (),
) -> dict[str, Any]:
    tokens = token_breakdown or TokenBreakdown()
    event_at_utc = normalize_event_at(event_at)
    source_path_text = str(source_path)
    event_id = stable_id(
        source,
        internal_source_type,
        source_path_text,
        source_record_id,
        event_at_utc,
        *event_id_parts,
    )
    row = {
        "event_id": event_id,
        "event_at_utc": event_at_utc,
        "event_date_local": local_date(event_at_utc, timezone_name),
        "source": source,
        "internal_source_type": internal_source_type,
        "record_kind": record_kind,
        "role": role,
        "model": model,
        "model_source": model_source,
        "source_record_id": source_record_id,
        "source_path_hash": f"sha256:{sha256_text(source_path_text)}",
        "input_tokens": tokens.input_tokens,
        "output_tokens": tokens.output_tokens,
        "reasoning_tokens": tokens.reasoning_tokens,
        "cached_input_tokens": tokens.cached_input_tokens,
        "cache_creation_input_tokens": tokens.cache_creation_input_tokens,
        "cache_read_input_tokens": tokens.cache_read_input_tokens,
        "tool_tokens": tokens.tool_tokens,
        "provider_total_tokens": tokens.provider_total_tokens,
        "token_source": tokens.token_source,
        "message_count": int(message_count or 0),
        "input_messages": int(input_messages or 0),
        "output_messages": int(output_messages or 0),
        "thread_key": f"thread:{sha256_text(thread_key)[:24]}" if thread_key else "",
        "agent_kind": agent_kind if agent_kind in {"main", "subagent"} else "main",
        "agent_nickname": str(agent_nickname or "")[:120],
        "parent_thread_id": str(parent_thread_id or "")[:120],
        "provider_total_reported": tokens.provider_total_reported,
    }
    validate_usage_row(row)
    return row


def validate_usage_row(row: Mapping[str, Any]) -> None:
    _reject_raw_payload(row)
    missing = [field for field in REQUIRED_FIELDS if field not in row]
    if missing:
        raise AssistantUsageError(f"assistant usage row missing fields: {', '.join(missing)}")
    if row["source"] not in VISIBLE_SOURCES:
        raise AssistantUsageError(f"unsupported source: {row['source']}")
    if row["record_kind"] not in RECORD_KINDS:
        raise AssistantUsageError(f"unsupported record_kind: {row['record_kind']}")
    for key in (
        "input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "cached_input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "tool_tokens",
        "provider_total_tokens",
        "message_count",
    ):
        if _int(row.get(key)) < 0:
            raise AssistantUsageError(f"{key} must be non-negative")
    if row.get("provider_total_reported"):
        counted = _int(row.get("input_tokens")) + _int(row.get("output_tokens")) + _int(row.get("tool_tokens"))
        if counted > _int(row.get("provider_total_tokens")):
            raise AssistantUsageError("counted token components exceed provider total")
    try:
        datetime.fromisoformat(str(row["event_at_utc"]).replace("Z", "+00:00"))
    except ValueError as exc:
        raise AssistantUsageError(f"invalid event_at_utc: {row['event_at_utc']}") from exc
    if not str(row["source_path_hash"]).startswith("sha256:"):
        raise AssistantUsageError("source_path_hash must be redacted sha256")


def normalize_event_at(value: Any) -> str:
    if value in (None, ""):
        dt = datetime.now(UTC)
    elif isinstance(value, (int, float)):
        number = float(value)
        if number > 10_000_000_000:
            number /= 1000
        dt = datetime.fromtimestamp(number, UTC)
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            try:
                number = float(text)
            except ValueError as exc:
                raise AssistantUsageError(f"invalid timestamp: {value}") from exc
            if number > 10_000_000_000:
                number /= 1000
            dt = datetime.fromtimestamp(number, UTC)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def local_date(event_at_utc: str, timezone_name: str = DEFAULT_TIMEZONE) -> str:
    dt = datetime.fromisoformat(event_at_utc.replace("Z", "+00:00"))
    return dt.astimezone(ZoneInfo(timezone_name)).date().isoformat()


def stable_id(*parts: str) -> str:
    return "usage_" + sha256_text("|".join(str(part) for part in parts))[:32]


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_KEYS and item not in (None, "", (), [], {}):
                raise AssistantUsageError(f"raw assistant payload field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
