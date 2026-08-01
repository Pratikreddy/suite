"""Append/upsert migration from Claude's frozen mixed AI Chat table.

The frozen table mixed conversations, messages, model summaries, tool calls,
and token receipts. Product truth is rebuilt as normalized message Children and
one searchable conversation Father; operational evidence remains a servant.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from typing import Any, Iterable, Mapping

from backend.db.ids import palimpsest_id, stable_uuid


MESSAGE_ROW_REGISTRY_ID = "09af36fd-96d1-51d4-ba76-280cc30e851e"
CONVERSATION_ROW_REGISTRY_ID = "cbfc2d00-b3d0-5aca-9e2a-a2a26d56c95c"
SOURCE_REGISTRY_IDS = {
    "chatgpt_web": "47a3e278-0224-5381-87db-8bdfc3378f22",
    "claude_web": "88af28e0-40fb-5d81-b6de-d0b0c0b2aa4a",
    "claude_local": "8305cda5-8bc4-5dcf-bdd8-1ed85fb65463",
    "codex_local": "59395a36-447c-5258-bf4f-46d9ec92f55c",
}
ALLOWED_ROLES = {"user", "assistant", "system", "tool", "unknown"}
EXPECTED_SOURCE_ROWS = 516_353
PROVEN_BASELINE_ROWS = 546_511
MAX_MESSAGE_PROJECTION_BYTES = 8_000
MAX_CONVERSATION_PROJECTION_BYTES = 700_000


class AIChatRecoveryError(RuntimeError):
    pass


def _json(value: object):
    from psycopg2.extras import Json

    return Json(value, dumps=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")))


def _dict(row: Any) -> dict[str, Any]:
    return dict(row) if isinstance(row, Mapping) else row


def _canonical_hash(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _bounded_utf8(text: str, maximum_bytes: int, marker: str) -> tuple[str, bool]:
    raw = text.encode("utf-8")
    if len(raw) <= maximum_bytes:
        return text, False
    marker_bytes = marker.encode("utf-8")
    available = maximum_bytes - len(marker_bytes)
    if available < 2:
        raise ValueError("projection byte limit is smaller than its marker")
    head_size = available // 2
    tail_size = available - head_size
    head = raw[:head_size].decode("utf-8", errors="ignore")
    tail = raw[-tail_size:].decode("utf-8", errors="ignore")
    return head + marker + tail, True


def build_conversation_projection(messages: Iterable[Mapping[str, Any]]) -> tuple[str, dict[str, int]]:
    lines: list[str] = []
    source_bytes = 0
    message_compressions = 0
    for row in messages:
        text = str(row.get("content_text") or "").strip()
        if not text:
            continue
        source_bytes += len(text.encode("utf-8"))
        excerpt, compressed = _bounded_utf8(
            text,
            MAX_MESSAGE_PROJECTION_BYTES,
            "\n[message projection compressed; full text remains in Child]\n",
        )
        message_compressions += int(compressed)
        role = str(row.get("role") or "unknown").strip().lower() or "unknown"
        lines.append(f"{role}: {excerpt}")
    joined = "\n\n".join(lines)
    body, conversation_compressed = _bounded_utf8(
        joined,
        MAX_CONVERSATION_PROJECTION_BYTES,
        "\n[conversation projection compressed; all messages remain in Child]\n",
    )
    return body, {
        "source_text_bytes": source_bytes,
        "projected_text_bytes": len(body.encode("utf-8")),
        "compressed_message_count": message_compressions,
        "conversation_projection_compressed": int(conversation_compressed),
    }


def _time(value: object, *, fallback: datetime | None = None) -> datetime:
    text = str(value or "").strip()
    if not text:
        if fallback is None:
            raise AIChatRecoveryError("source row has no trustworthy event timestamp")
        return fallback
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AIChatRecoveryError(f"invalid source timestamp: {text!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise AIChatRecoveryError(f"source timestamp has no timezone: {text!r}")
    return parsed.astimezone(UTC)


def _session(row: Mapping[str, Any]) -> str:
    for key in ("source_chat_id", "source_session_id", "source_conversation_id", "source_record_id"):
        value = str(row.get(key) or "").strip()
        if value:
            return value
    raise AIChatRecoveryError("source row has no conversation/session identity")


def _source_counts(source: Any) -> dict[str, Any]:
    from psycopg2.extras import RealDictCursor

    with source.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT source_lane_id, row_type, count(*)::bigint AS rows
            FROM aichats
            GROUP BY source_lane_id, row_type
            ORDER BY source_lane_id, row_type
            """
        )
        breakdown = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            """
            SELECT count(*)::bigint AS total,
                   count(*) FILTER (WHERE row_type = 'chat')::bigint AS conversations,
                   count(*) FILTER (WHERE row_type = 'message')::bigint AS messages,
                   count(*) FILTER (WHERE row_type = 'tool_call')::bigint AS tool_calls,
                   count(*) FILTER (WHERE row_type = 'token_receipt')::bigint AS token_receipts,
                   count(*) FILTER (WHERE row_type = 'model_usage')::bigint AS model_usage
            FROM aichats
            """
        )
        totals = dict(cursor.fetchone())
    source.rollback()
    totals["by_lane_and_row_type"] = breakdown
    return totals


def inspect_frozen_source(source: Any) -> dict[str, Any]:
    counts = _source_counts(source)
    if int(counts["total"]) != EXPECTED_SOURCE_ROWS:
        raise AIChatRecoveryError(
            f"frozen source changed: expected {EXPECTED_SOURCE_ROWS:,} rows, found {int(counts['total']):,}"
        )
    if int(counts["conversations"]) != 3_473:
        raise AIChatRecoveryError("frozen source no longer contains exactly 3,473 conversation rows")
    if int(counts["messages"]) != 204_161:
        raise AIChatRecoveryError("frozen source no longer contains exactly 204,161 message rows")
    return {
        **counts,
        "proven_baseline_typed_rows": PROVEN_BASELINE_ROWS,
        "typed_row_shortfall": PROVEN_BASELINE_ROWS - EXPECTED_SOURCE_ROWS,
        "baseline_identity_limit": (
            "The surviving baseline proof contains only a total. It has no lane, row-type, "
            "or stable-ID inventory, so the 30,158 missing identities cannot be named from that proof."
        ),
    }


def _conversation_stats(source: Any) -> dict[tuple[str, str], dict[str, Any]]:
    from psycopg2.extras import RealDictCursor

    with source.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            WITH normalized AS (
                SELECT *, coalesce(nullif(source_chat_id, ''), nullif(source_session_id, ''),
                                    nullif(source_conversation_id, ''), source_record_id) AS session_key
                FROM aichats
            )
            SELECT source_lane_id, session_key,
                   max(title) FILTER (WHERE row_type = 'chat') AS title,
                   min(event_at) FILTER (WHERE row_type IN ('chat', 'message')) AS first_event_at,
                   max(event_at) FILTER (WHERE row_type IN ('chat', 'message')) AS last_event_at,
                   max(captured_at) AS captured_at,
                   count(*) FILTER (WHERE row_type = 'message')::bigint AS message_count,
                   array_remove(array_agg(DISTINCT nullif(model, '')), NULL) AS models,
                   coalesce(sum(input_tokens) FILTER (WHERE row_type = 'token_receipt'), 0)::bigint AS receipt_input,
                   coalesce(sum(output_tokens) FILTER (WHERE row_type = 'token_receipt'), 0)::bigint AS receipt_output,
                   coalesce(sum(total_tokens) FILTER (WHERE row_type = 'token_receipt'), 0)::bigint AS receipt_total,
                   coalesce(sum(input_tokens) FILTER (WHERE row_type = 'model_usage'), 0)::bigint AS usage_input,
                   coalesce(sum(output_tokens) FILTER (WHERE row_type = 'model_usage'), 0)::bigint AS usage_output,
                   coalesce(sum(total_tokens) FILTER (WHERE row_type = 'model_usage'), 0)::bigint AS usage_total
            FROM normalized
            GROUP BY source_lane_id, session_key
            HAVING count(*) FILTER (WHERE row_type = 'chat') > 0
            ORDER BY source_lane_id, session_key
            """
        )
        rows = [dict(row) for row in cursor.fetchall()]
    source.rollback()
    result = {(str(row["source_lane_id"]), str(row["session_key"])): row for row in rows}
    if len(result) != 3_473:
        raise AIChatRecoveryError(f"expected 3,473 conversation groups, found {len(result):,}")
    return result


def _latest_messages(target: Any) -> dict[tuple[str, str], tuple[int, str]]:
    from psycopg2.extras import RealDictCursor

    with target.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (source_lane_id, source_record_id)
                   source_lane_id, source_record_id, source_version, content_hash::text
            FROM aichats
            ORDER BY source_lane_id, source_record_id, source_version DESC
            """
        )
        return {
            (str(row["source_lane_id"]), str(row["source_record_id"])):
                (int(row["source_version"]), str(row["content_hash"]))
            for row in cursor.fetchall()
        }


def _upsert_father(
    cursor: Any,
    *,
    lane: str,
    session: str,
    title: str,
    body: str,
    first_at: datetime,
    last_at: datetime,
    captured_at: datetime,
    message_count: int,
    models: list[str],
    tokens: Mapping[str, int],
    compression: Mapping[str, int],
    extra_metadata: Mapping[str, Any] | None = None,
) -> str:
    source_registry = SOURCE_REGISTRY_IDS[lane]
    stable_id = f"{lane}:{session}"
    father_id = palimpsest_id(CONVERSATION_ROW_REGISTRY_ID, source_registry, stable_id)
    summary = next((line.split(": ", 1)[-1] for line in body.splitlines() if line.strip()), "")[:500]
    metadata = {
        "source_lane": lane,
        "session_id": session,
        "message_count": message_count,
        "models": sorted(set(models)),
        "first_message_at": first_at.isoformat(),
        "last_message_at": last_at.isoformat(),
        "input_tokens": int(tokens["input"]),
        "output_tokens": int(tokens["output"]),
        "total_tokens": int(tokens["total"]),
        "projection": "normalized_message_text_only",
        "raw_export_fallback_used": False,
        "compression": dict(compression),
        "full_text_location": "postgresql.aichats Child messages",
        **dict(extra_metadata or {}),
    }
    payload = {
        "title": title,
        "summary": summary,
        "body_text": body,
        "event_at": first_at.isoformat(),
        "metadata": metadata,
    }
    content_hash = _canonical_hash(payload)
    cursor.execute(
        """
        INSERT INTO palimpsest(
            palimpsest_id, row_type_registry_id, source_lane_registry_id,
            type_stable_id, kind, title, summary, body_text, state,
            source_system, source_record_id, event_at, captured_at,
            privacy_level, content_hash, tags, links, metadata
        ) VALUES (
            %s, %s, %s, %s, 'aichat.conversation', %s, %s, %s, 'active',
            'aichats', %s, %s, %s, 'private', %s, %s, '[]'::jsonb, %s
        )
        ON CONFLICT (palimpsest_id) DO UPDATE SET
            title = EXCLUDED.title,
            summary = EXCLUDED.summary,
            body_text = EXCLUDED.body_text,
            state = 'active',
            event_at = EXCLUDED.event_at,
            captured_at = GREATEST(palimpsest.captured_at, EXCLUDED.captured_at),
            content_hash = EXCLUDED.content_hash,
            tags = EXCLUDED.tags,
            metadata = EXCLUDED.metadata,
            updated_at = clock_timestamp()
        """,
        (
            father_id, CONVERSATION_ROW_REGISTRY_ID, source_registry, stable_id,
            title, summary, body, session, first_at, max(captured_at, first_at),
            content_hash, ["aichat", lane], _json(metadata),
        ),
    )
    return str(father_id)


def _message_record(
    row: Mapping[str, Any],
    *,
    father_id: str,
    latest: Mapping[tuple[str, str], tuple[int, str]],
) -> tuple[tuple[Any, ...] | None, str]:
    lane = str(row["source_lane_id"])
    session = _session(row)
    message_id = str(row.get("source_message_id") or row.get("aichat_id") or "").strip()
    if not message_id:
        raise AIChatRecoveryError("message row has no stable message identity")
    stable_id = f"{lane}:{session}:{message_id}"
    role = str(row.get("role") or "unknown").strip().lower() or "unknown"
    if role not in ALLOWED_ROLES:
        role = "unknown"
    event_at = _time(row.get("event_at") or row.get("happened_at"))
    captured_at = max(_time(row.get("captured_at"), fallback=event_at), event_at)
    content_text = str(row.get("content_text") or "")
    input_tokens = int(row.get("input_tokens") or 0)
    output_tokens = int(row.get("output_tokens") or 0)
    total_tokens = max(int(row.get("total_tokens") or 0), input_tokens + output_tokens)
    payload = {
        "session_id": session,
        "message_id": message_id,
        "parent_message_id": str(row.get("source_parent_message_id") or ""),
        "role": role,
        "model": str(row.get("model") or ""),
        "content_text": content_text,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "event_at": event_at.isoformat(),
    }
    content_hash = _canonical_hash(payload)
    previous = latest.get((lane, stable_id))
    if previous and previous[1] == content_hash:
        return None, "unchanged"
    version = (previous[0] + 1) if previous else 1
    child_id = stable_uuid("aichat.message", stable_id, version)
    lineage = {
        "migration": "claude_split_recovery_20260710",
        "frozen_aichat_id": str(row.get("aichat_id") or ""),
        "source_artifact_id": str(row.get("source_artifact_id") or ""),
        "source_artifact_sha256": str(row.get("source_artifact_sha256") or ""),
    }
    original = {
        "source_row_type": "message",
        "source_provider": str(row.get("source_provider") or "unknown"),
        "source_content_hash": str(row.get("content_hash") or ""),
        "raw_export_fallback_used": False,
    }
    return (
        (
            MESSAGE_ROW_REGISTRY_ID, SOURCE_REGISTRY_IDS[lane], father_id, "message", lane,
            stable_id, "aichats", stable_id, version, "private", "active", False,
            event_at, event_at, captured_at, None, str(row.get("aichat_id") or message_id),
            content_hash, _json(lineage), _json(original), child_id,
            session, message_id, role, str(row.get("model") or ""), content_text,
            str(row.get("source_parent_message_id") or ""), input_tokens, output_tokens, total_tokens,
        ),
        "updated" if previous else "inserted",
    )


_MESSAGE_INSERT = """
    INSERT INTO aichats(
        row_type_registry_id, source_lane_registry_id, palimpsest_id,
        row_type, source_lane_id, type_stable_id, source_system,
        source_record_id, source_version, privacy_level, state, is_tombstone,
        event_at, observed_at, captured_at, tombstoned_at, source_cursor,
        content_hash, lineage, original_payload, aichat_id,
        session_id, message_id, role, model, content_text, parent_message_id,
        input_tokens, output_tokens, total_tokens
    ) VALUES %s
"""


def _message_rows(source: Any) -> Iterable[dict[str, Any]]:
    from psycopg2.extras import RealDictCursor

    cursor = source.cursor(name="suite_aichat_recovery_messages", cursor_factory=RealDictCursor)
    cursor.itersize = 1000
    cursor.execute(
        """
        SELECT aichat_id, source_lane_id, source_chat_id, source_session_id,
               source_conversation_id, source_record_id, source_message_id,
               source_parent_message_id, role, model, content_text,
               input_tokens, output_tokens, total_tokens, event_at, happened_at,
               captured_at, source_provider, source_artifact_id,
               source_artifact_sha256, content_hash, source_row_number
        FROM aichats
        WHERE row_type = 'message'
        ORDER BY source_lane_id,
                 coalesce(nullif(source_chat_id, ''), nullif(source_session_id, ''),
                          nullif(source_conversation_id, ''), source_record_id),
                 event_at, source_row_number, source_message_id, aichat_id
        """
    )
    try:
        for row in cursor:
            yield dict(row)
    finally:
        cursor.close()


def _migrate_conversations(source: Any, target: Any) -> dict[str, int]:
    from psycopg2.extras import execute_values

    stats = _conversation_stats(source)
    latest = _latest_messages(target)
    counts: Counter[str] = Counter()
    current_key: tuple[str, str] | None = None
    messages: list[dict[str, Any]] = []
    projected_keys: set[tuple[str, str]] = set()

    def flush() -> None:
        nonlocal messages, current_key
        if current_key is None:
            return
        lane, session = current_key
        info = stats.get(current_key)
        if info is None:
            raise AIChatRecoveryError(f"message group has no conversation row: {lane}/{session}")
        body, compression = build_conversation_projection(messages)
        first_at = _time(info.get("first_event_at"))
        last_at = _time(info.get("last_event_at"), fallback=first_at)
        captured_at = max(_time(info.get("captured_at"), fallback=last_at), last_at)
        receipt_total = int(info.get("receipt_total") or 0)
        prefix = "receipt" if receipt_total > 0 else "usage"
        tokens = {
            "input": int(info.get(f"{prefix}_input") or 0),
            "output": int(info.get(f"{prefix}_output") or 0),
            "total": int(info.get(f"{prefix}_total") or 0),
        }
        tokens["total"] = max(tokens["total"], tokens["input"] + tokens["output"])
        with target.cursor() as cursor:
            father_id = _upsert_father(
                cursor, lane=lane, session=session,
                title=str(info.get("title") or f"{lane} conversation"), body=body,
                first_at=first_at, last_at=last_at, captured_at=captured_at,
                message_count=int(info.get("message_count") or 0),
                models=[str(item) for item in (info.get("models") or []) if item],
                tokens=tokens, compression=compression,
            )
            values = []
            for row in messages:
                value, status = _message_record(row, father_id=father_id, latest=latest)
                counts[f"messages_{status}"] += 1
                if value is not None:
                    values.append(value)
            if values:
                execute_values(cursor, _MESSAGE_INSERT, values, page_size=1000)
        counts["conversations_projected"] += 1
        projected_keys.add(current_key)
        messages = []

    for row in _message_rows(source):
        key = (str(row["source_lane_id"]), _session(row))
        if current_key is not None and key != current_key:
            flush()
        current_key = key
        messages.append(row)
    flush()
    # A real exported conversation may contain no message row. Keep the chat
    # identity and truthful zero count; never invent fallback text.
    for empty_key in sorted(set(stats) - projected_keys):
        current_key = empty_key
        messages = []
        flush()
    source.rollback()
    if counts["conversations_projected"] != 3_473:
        raise AIChatRecoveryError("not all 3,473 conversations received a Father projection")
    if sum(counts[key] for key in ("messages_inserted", "messages_updated", "messages_unchanged")) != 204_161:
        raise AIChatRecoveryError("not all 204,161 messages were accounted for")
    return dict(counts)


def _latest_evidence(target: Any) -> dict[tuple[str, str, str], tuple[int, str, str]]:
    from psycopg2.extras import RealDictCursor

    with target.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (source_lane_id, source_record_id, evidence_kind)
                   evidence_id, source_lane_id, source_record_id,
                   evidence_kind::text, version, content_hash::text
            FROM aichat_import_evidence
            ORDER BY source_lane_id, source_record_id, evidence_kind, version DESC
            """
        )
        return {
            (str(row["source_lane_id"]), str(row["source_record_id"]), str(row["evidence_kind"])):
                (int(row["version"]), str(row["content_hash"]), str(row["evidence_id"]))
            for row in cursor.fetchall()
        }


def _migrate_evidence(source: Any, target: Any) -> dict[str, int]:
    from psycopg2.extras import RealDictCursor, execute_values

    mapping = {"tool_call": "tool_call", "token_receipt": "token_receipt", "model_usage": "summary"}
    latest = _latest_evidence(target)
    counts: Counter[str] = Counter()
    insert_sql = """
        INSERT INTO aichat_import_evidence(
            evidence_id, source_lane_id, session_id, source_record_id,
            evidence_kind, model_label, input_tokens, output_tokens, total_tokens,
            event_at, content_hash, metadata, version, supersedes_evidence_id
        ) VALUES %s
    """
    read = source.cursor(name="suite_aichat_recovery_evidence", cursor_factory=RealDictCursor)
    read.itersize = 2000
    read.execute(
        """
        SELECT aichat_id, row_type, source_lane_id, source_chat_id,
               source_session_id, source_conversation_id, source_record_id,
               model, tool_name, tool_provider, input_tokens, output_tokens,
               reasoning_tokens, cached_input_tokens, cache_creation_input_tokens,
               cache_read_input_tokens, tool_tokens, total_tokens, estimated_cost_usd,
               cost_source, cost_confidence, event_at, happened_at,
               source_provider, source_artifact_id, source_artifact_sha256, content_hash
        FROM aichats
        WHERE row_type IN ('tool_call', 'token_receipt', 'model_usage')
        ORDER BY source_lane_id, aichat_id
        """
    )
    batch: list[tuple[Any, ...]] = []
    try:
        for raw in read:
            row = dict(raw)
            lane = str(row["source_lane_id"])
            session = _session(row)
            source_id = str(row["aichat_id"])
            kind = mapping[str(row["row_type"])]
            input_tokens = int(row.get("input_tokens") or 0)
            output_tokens = int(row.get("output_tokens") or 0)
            total_tokens = max(int(row.get("total_tokens") or 0), input_tokens + output_tokens)
            event_at = _time(row.get("event_at") or row.get("happened_at"))
            metadata = {
                "source_row_type": str(row["row_type"]),
                "source_provider": str(row.get("source_provider") or "unknown"),
                "source_artifact_id": str(row.get("source_artifact_id") or ""),
                "source_artifact_sha256": str(row.get("source_artifact_sha256") or ""),
                "tool_name": str(row.get("tool_name") or ""),
                "tool_provider": str(row.get("tool_provider") or ""),
                "reasoning_tokens": int(row.get("reasoning_tokens") or 0),
                "cached_input_tokens": int(row.get("cached_input_tokens") or 0),
                "cache_creation_input_tokens": int(row.get("cache_creation_input_tokens") or 0),
                "cache_read_input_tokens": int(row.get("cache_read_input_tokens") or 0),
                "tool_tokens": int(row.get("tool_tokens") or 0),
                "estimated_cost_usd": str(row.get("estimated_cost_usd") or ""),
                "cost_source": str(row.get("cost_source") or ""),
                "cost_confidence": str(row.get("cost_confidence") or ""),
                "historic_model_label_not_catalogue_registration": True,
            }
            payload = {
                "session_id": session, "kind": kind, "model": str(row.get("model") or ""),
                "input_tokens": input_tokens, "output_tokens": output_tokens,
                "total_tokens": total_tokens, "event_at": event_at.isoformat(), "metadata": metadata,
            }
            content_hash = _canonical_hash(payload)
            key = (lane, source_id, kind)
            previous = latest.get(key)
            if previous and previous[1] == content_hash:
                counts["evidence_unchanged"] += 1
                continue
            version = previous[0] + 1 if previous else 1
            evidence_id = stable_uuid("aichat.evidence", lane, source_id, kind, version)
            batch.append((
                evidence_id, lane, session, source_id, kind, str(row.get("model") or ""),
                input_tokens, output_tokens, total_tokens, event_at, content_hash,
                _json(metadata), version, previous[2] if previous else None,
            ))
            counts["evidence_updated" if previous else "evidence_inserted"] += 1
            if len(batch) >= 2000:
                with target.cursor() as cursor:
                    execute_values(cursor, insert_sql, batch, page_size=1000)
                batch.clear()
        if batch:
            with target.cursor() as cursor:
                execute_values(cursor, insert_sql, batch, page_size=1000)
    finally:
        read.close()
        source.rollback()
    if sum(counts[key] for key in ("evidence_inserted", "evidence_updated", "evidence_unchanged")) != 308_719:
        raise AIChatRecoveryError("not all 308,719 evidence rows were accounted for")
    return dict(counts)


def migrate_frozen_source(
    source: Any,
    target: Any,
    *,
    idempotency_key: str,
    input_fingerprint: str,
    source_label: str = "frozen-suite-old-backend-20260710",
) -> dict[str, Any]:
    if len(input_fingerprint) != 64:
        raise AIChatRecoveryError("input fingerprint must be a SHA-256 hex digest")
    if any(character not in "0123456789abcdef" for character in input_fingerprint):
        raise AIChatRecoveryError("input fingerprint must be lowercase SHA-256 hex")
    from psycopg2.extras import RealDictCursor

    with target.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """SELECT input_fingerprint::text, counts, baseline_comparison
               FROM aichat_import_receipts WHERE idempotency_key = %s""",
            (idempotency_key,),
        )
        existing = cursor.fetchone()
    if existing:
        target.rollback()
        if str(existing["input_fingerprint"]) != input_fingerprint:
            raise AIChatRecoveryError("idempotency key was already used for a different frozen input")
        return {
            "status": "succeeded", "idempotent_replay": True,
            "counts": dict(existing["counts"]),
            "baseline_comparison": dict(existing["baseline_comparison"]),
        }

    started = datetime.now(UTC)
    plan = inspect_frozen_source(source)
    try:
        with target.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("aichat-recovery",))
        conversation_counts = _migrate_conversations(source, target)
        evidence_counts = _migrate_evidence(source, target)
        counts = {**conversation_counts, **evidence_counts, "source_typed_rows": EXPECTED_SOURCE_ROWS}
        baseline = {
            "proven_typed_rows": PROVEN_BASELINE_ROWS,
            "recovery_typed_rows": EXPECTED_SOURCE_ROWS,
            "typed_row_shortfall": PROVEN_BASELINE_ROWS - EXPECTED_SOURCE_ROWS,
            "missing_stable_ids_available": False,
            "reason": plan["baseline_identity_limit"],
            "recovery_by_lane_and_row_type": plan["by_lane_and_row_type"],
        }
        completed = datetime.now(UTC)
        receipt_id = stable_uuid("aichat.import", idempotency_key)
        with target.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO aichat_import_receipts(
                    import_receipt_id, idempotency_key, input_fingerprint, source_label,
                    status, counts, baseline_comparison, started_at, completed_at, metadata
                ) VALUES (%s, %s, %s, %s, 'succeeded', %s, %s, %s, %s, %s)
                """,
                (
                    receipt_id, idempotency_key, input_fingerprint, source_label,
                    _json(counts), _json(baseline), started, completed,
                    _json({"frozen_database": "suite_old_backend_20260710", "deletion_performed": False}),
                ),
            )
        target.commit()
    except Exception:
        target.rollback()
        raise
    return {
        "status": "succeeded", "idempotent_replay": False,
        "counts": counts, "baseline_comparison": baseline,
    }
