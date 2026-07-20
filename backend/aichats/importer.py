"""Bounded append/upsert importer for the four approved AI Chat source lanes.

Raw exports are read from server-side configured roots. Normal messages become
Child rows, one compact searchable Father is refreshed per conversation, and
tool/token facts remain small servant evidence rather than UI message rows.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

from psycopg2.extras import RealDictCursor, execute_values

from backend.db.ids import palimpsest_id, stable_uuid

from .config import configured_import_sources
from .recovery import (
    ALLOWED_ROLES,
    CONVERSATION_ROW_REGISTRY_ID,
    MESSAGE_ROW_REGISTRY_ID,
    SOURCE_REGISTRY_IDS,
    _MESSAGE_INSERT,
    _canonical_hash,
    _json,
    _upsert_father,
    build_conversation_projection,
)


LANES = ("codex_local", "claude_local", "chatgpt_web", "claude_web")
UNKNOWN_EVENT_AT = datetime(1970, 1, 1, tzinfo=UTC)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return "\n".join(part for item in value if (part := _text(item)))
    if isinstance(value, Mapping):
        if isinstance(value.get("parts"), list):
            return _text(value["parts"])
        for key in ("text", "content", "message", "result", "output", "name"):
            if value.get(key) not in (None, ""):
                return _text(value[key])
        return ""
    return str(value)


def _role(value: Any) -> str:
    role = str(value or "unknown").lower()
    if role == "human":
        return "user"
    return role if role in ALLOWED_ROLES else "unknown"


def _time(value: Any, fallback: datetime) -> datetime:
    try:
        if value in (None, ""):
            return fallback
        if isinstance(value, (int, float)):
            number = float(value)
            if number > 10_000_000_000:
                number /= 1000
            return datetime.fromtimestamp(number, UTC)
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return (parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed).astimezone(UTC)
    except (ValueError, TypeError, OSError):
        return fallback


def _mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC)


def _sha256(path: Path, heartbeat: Callable[[], None] | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for index, chunk in enumerate(iter(lambda: handle.read(1024 * 1024), b""), start=1):
            digest.update(chunk)
            if heartbeat is not None and index % 16 == 0:
                heartbeat()
    return digest.hexdigest()


def _jsonl(path: Path) -> Iterator[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def _array_values(handle: io.TextIOBase) -> Iterator[Any]:
    """Stream a top-level JSON array without loading a many-hundred-MB export."""

    decoder = json.JSONDecoder()
    buffer = ""
    position = 0
    started = False
    eof = False
    while True:
        if position > 1024 * 1024:
            buffer = buffer[position:]
            position = 0
        while position >= len(buffer) and not eof:
            chunk = handle.read(1024 * 1024)
            if chunk:
                buffer += chunk
            else:
                eof = True
        while position < len(buffer) and buffer[position].isspace():
            position += 1
        if not started:
            if position >= len(buffer) and eof:
                return
            if buffer[position] != "[":
                raise ValueError("expected a top-level JSON array")
            started = True
            position += 1
            continue
        while position < len(buffer) and (buffer[position].isspace() or buffer[position] == ","):
            position += 1
        if position < len(buffer) and buffer[position] == "]":
            return
        if position >= len(buffer) and eof:
            return
        try:
            value, end = decoder.raw_decode(buffer, position)
        except json.JSONDecodeError:
            if eof:
                raise
            chunk = handle.read(1024 * 1024)
            if chunk:
                buffer += chunk
            else:
                eof = True
            continue
        position = end
        yield value


def _conversation_payloads(
    root: Path,
    heartbeat: Callable[[], None] | None = None,
    known_artifact_hashes: set[str] | None = None,
    totals: Counter[str] | None = None,
) -> Iterator[tuple[Path, str, Mapping[str, Any], str]]:
    if not root.exists():
        return
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.name.lower()
        if path.suffix.lower() == ".json" and "conversation" in name:
            artifact_hash = _sha256(path, heartbeat)
            if known_artifact_hashes is not None and artifact_hash in known_artifact_hashes:
                if totals is not None:
                    totals["source_files_unchanged"] = int(totals.get("source_files_unchanged", 0)) + 1
                continue
            try:
                with path.open(encoding="utf-8", errors="ignore") as handle:
                    for row in _array_values(handle):
                        if isinstance(row, Mapping):
                            yield path, path.name, row, artifact_hash
            except (OSError, ValueError, json.JSONDecodeError):
                continue
        elif path.suffix.lower() == ".zip":
            artifact_hash = _sha256(path, heartbeat)
            if known_artifact_hashes is not None and artifact_hash in known_artifact_hashes:
                if totals is not None:
                    totals["source_files_unchanged"] = int(totals.get("source_files_unchanged", 0)) + 1
                continue
            try:
                with zipfile.ZipFile(path) as archive:
                    for member in sorted(archive.namelist()):
                        if "conversation" not in Path(member).name.lower() or not member.endswith(".json"):
                            continue
                        info = archive.getinfo(member)
                        if info.file_size > 2_000_000_000:
                            continue
                        with archive.open(member) as raw, io.TextIOWrapper(raw, encoding="utf-8", errors="ignore") as handle:
                            for row in _array_values(handle):
                                if isinstance(row, Mapping):
                                    yield path, member, row, artifact_hash
            except (OSError, zipfile.BadZipFile, ValueError, json.JSONDecodeError):
                continue


def _message(
    lane: str,
    session: str,
    message_id: str,
    *,
    role: str,
    model: str,
    text: str,
    event_at: datetime,
    parent_id: str = "",
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int = 0,
) -> dict[str, Any]:
    return {
        "source_lane_id": lane,
        "source_chat_id": session,
        "source_message_id": message_id,
        "source_parent_message_id": parent_id,
        "role": _role(role),
        "model": model,
        "content_text": text,
        "input_tokens": max(0, int(input_tokens or 0)),
        "output_tokens": max(0, int(output_tokens or 0)),
        "total_tokens": max(0, int(total_tokens or 0)),
        "event_at": event_at,
        "captured_at": event_at,
        "source_provider": lane,
    }


def _codex_session_identity(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve Codex's supplied parent/subagent identity without inference.

    Guardian approval reviewers and spawned worker/explorer agents are distinct
    conversations belonging to a parent task.  Older files do not always carry
    the richer source block; those remain honestly unclassified.
    """

    source = payload.get("source") if isinstance(payload.get("source"), Mapping) else {}
    subagent = source.get("subagent") if isinstance(source.get("subagent"), Mapping) else {}
    spawn = subagent.get("thread_spawn") if isinstance(subagent.get("thread_spawn"), Mapping) else {}
    other = str(subagent.get("other") or "").strip()
    parent_thread_id = str(
        spawn.get("parent_thread_id") or payload.get("parent_thread_id") or ""
    ).strip()
    thread_source = str(payload.get("thread_source") or "unknown")
    identity = {
        "thread_source": thread_source,
        "product_chat": thread_source in {"user", "unknown", ""},
        "originator": str(payload.get("originator") or ""),
        "parent_thread_id": parent_thread_id,
    }
    if other:
        identity.update({
            "subagent_kind": other,
            "subagent_role": "approval_reviewer" if other == "guardian" else other,
        })
    elif spawn:
        try:
            depth = max(0, int(spawn.get("depth") or 0))
        except (TypeError, ValueError):
            depth = 0
        identity.update({
            "subagent_kind": "thread_spawn",
            "subagent_nickname": str(spawn.get("agent_nickname") or ""),
            "subagent_role": str(spawn.get("agent_role") or ""),
            "subagent_depth": depth,
        })
    return identity


def _codex_identity_record(
    path: Path, heartbeat: Callable[[], None] | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """Read only Codex's own session identity record, never message bodies."""
    for index, row in enumerate(_jsonl(path)):
        if heartbeat is not None and index % 100 == 0:
            heartbeat()
        if str(row.get("type") or "") != "session_meta":
            continue
        payload = row.get("payload") if isinstance(row.get("payload"), Mapping) else {}
        session = str(payload.get("id") or path.stem).strip()
        return (session, _codex_session_identity(payload)) if session else None
    return None


def refresh_codex_session_identities(
    connection: Any,
    roots: Iterable[Path],
    heartbeat: Callable[[], None] | None = None,
) -> Counter[str]:
    """Refresh Father identity metadata without reimporting or altering messages.

    The source JSONL is authoritative only for fields it actually supplies.  A
    missing parent remains unknown, while a previously stored supplied value is
    never erased by an older, less-detailed export.
    """
    counts: Counter[str] = Counter()
    seen_paths: set[Path] = set()
    identities: dict[str, dict[str, Any]] = {}
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.jsonl")):
            resolved = path.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            counts["identity_files_scanned"] += 1
            record = _codex_identity_record(path, heartbeat)
            if record is None:
                counts["identity_session_meta_missing"] += 1
                continue
            session, identity = record
            identities[session] = identity
            counts["identity_session_meta_found"] += 1

    if not identities:
        connection.rollback()
        return counts

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, source_record_id, title, summary, body_text,
                   event_at, metadata
            FROM palimpsest
            WHERE kind = 'aichat.conversation'
              AND state = 'active'
              AND metadata ->> 'source_lane' = 'codex_local'
              AND source_record_id = ANY(%s)
            """,
            (list(identities),),
        )
        fathers = {str(row["source_record_id"]): dict(row) for row in cursor.fetchall()}

    values: list[tuple[str, str, str]] = []
    optional_keys = (
        "originator", "parent_thread_id", "subagent_kind",
        "subagent_nickname", "subagent_role", "subagent_depth",
    )
    for session, identity in identities.items():
        father = fathers.get(session)
        if father is None:
            counts["identity_father_missing"] += 1
            continue
        old_metadata = dict(father.get("metadata") or {})
        merged = dict(old_metadata)
        merged["thread_source"] = str(identity.get("thread_source") or "unknown")
        merged["product_chat"] = bool(identity.get("product_chat", True))
        for key in optional_keys:
            value = identity.get(key)
            if value not in (None, ""):
                merged[key] = value
        if merged == old_metadata:
            counts["identity_father_unchanged"] += 1
            continue
        payload = {
            "title": str(father["title"]),
            "summary": str(father["summary"]),
            "body_text": str(father["body_text"]),
            "event_at": father["event_at"].isoformat(),
            "metadata": merged,
        }
        values.append((str(father["palimpsest_id"]), _json(merged), _canonical_hash(payload)))

    if values:
        with connection.cursor() as cursor:
            execute_values(
                cursor,
                """
                UPDATE palimpsest AS p
                SET metadata = v.metadata::jsonb,
                    content_hash = v.content_hash::suite_sha256,
                    updated_at = clock_timestamp()
                FROM (VALUES %s) AS v(palimpsest_id, metadata, content_hash)
                WHERE p.palimpsest_id = v.palimpsest_id::uuid
                """,
                values,
                page_size=500,
            )
        counts["identity_father_updated"] += len(values)
        connection.commit()
    else:
        connection.rollback()
    return counts


def _codex_conversations(
    roots: Iterable[Path], heartbeat: Callable[[], None] | None = None,
    known_artifact_hashes: set[str] | None = None, totals: Counter[str] | None = None,
) -> Iterator[dict[str, Any]]:
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.jsonl")):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            artifact_hash = _sha256(path, heartbeat)
            if known_artifact_hashes is not None and artifact_hash in known_artifact_hashes:
                if totals is not None:
                    totals["source_files_unchanged"] = int(totals.get("source_files_unchanged", 0)) + 1
                continue
            fallback = UNKNOWN_EVENT_AT
            session = path.stem
            session_metadata: dict[str, Any] = {
                "thread_source": "unknown",
                "product_chat": True,
                "originator": "",
            }
            messages: list[dict[str, Any]] = []
            evidence: list[dict[str, Any]] = []
            model = ""
            row_count = 0
            for index, row in enumerate(_jsonl(path)):
                if heartbeat is not None and index % 5000 == 0:
                    heartbeat()
                row_count += 1
                payload = row.get("payload") if isinstance(row.get("payload"), Mapping) else {}
                row_type = str(row.get("type") or "")
                payload_type = str(payload.get("type") or "")
                at = _time(row.get("timestamp") or payload.get("timestamp"), fallback)
                if row_type == "session_meta":
                    session = str(payload.get("id") or session)
                    session_metadata = _codex_session_identity(payload)
                if row_type in {"turn_context", "event_msg"} and payload_type == "turn_context":
                    model = str(payload.get("model") or payload.get("model_slug") or model)
                if row_type == "response_item" and payload_type in {"message", "agent_message", "user_message"}:
                    role = _role(payload.get("role") or ("assistant" if "agent" in payload_type else "user"))
                    content = _text(payload.get("content") or payload.get("text"))
                    if not content:
                        continue
                    message_id = str(payload.get("id") or f"{session}:{index}")
                    msg_model = str(payload.get("model") or payload.get("model_slug") or model)
                    messages.append(_message("codex_local", session, message_id, role=role, model=msg_model, text=content, event_at=at))
                elif row_type == "event_msg" and payload_type == "token_count":
                    info = payload.get("info") if isinstance(payload.get("info"), Mapping) else {}
                    usage = info.get("last_token_usage") if isinstance(info.get("last_token_usage"), Mapping) else info.get("total_token_usage") or {}
                    if isinstance(usage, Mapping):
                        evidence.append(_token_evidence(session, f"{session}:token:{index}", model, at, usage))
                elif row_type == "response_item" and payload_type and payload_type not in {"message", "agent_message", "user_message", "reasoning", "agent_reasoning"}:
                    evidence.append(_tool_evidence(session, str(payload.get("call_id") or payload.get("id") or f"{session}:tool:{index}"), model, at, str(payload.get("name") or payload.get("tool_name") or payload_type)))
            if row_count or messages:
                for message in messages:
                    message["source_chat_id"] = session
                for item in evidence:
                    item["session"] = session
                title = next((_text(m["content_text"]).replace("\n", " ")[:180] for m in messages if m["role"] == "user"), f"Codex session {session[:36]}")
                yield _conversation("codex_local", session, title, messages, evidence, path, fallback, artifact_hash, metadata=session_metadata)


def _claude_conversations(
    roots: Iterable[Path], heartbeat: Callable[[], None] | None = None,
    known_artifact_hashes: set[str] | None = None, totals: Counter[str] | None = None,
) -> Iterator[dict[str, Any]]:
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.jsonl")):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            artifact_hash = _sha256(path, heartbeat)
            if known_artifact_hashes is not None and artifact_hash in known_artifact_hashes:
                if totals is not None:
                    totals["source_files_unchanged"] = int(totals.get("source_files_unchanged", 0)) + 1
                continue
            fallback = UNKNOWN_EVENT_AT
            session = path.stem
            messages: list[dict[str, Any]] = []
            evidence: list[dict[str, Any]] = []
            row_count = 0
            for index, row in enumerate(_jsonl(path)):
                if heartbeat is not None and index % 5000 == 0:
                    heartbeat()
                row_count += 1
                if row.get("sessionId"):
                    session = str(row["sessionId"])
                raw = row.get("message") if isinstance(row.get("message"), Mapping) else {}
                role = _role(raw.get("role") or row.get("type"))
                if role not in {"user", "assistant"}:
                    continue
                at = _time(row.get("timestamp") or row.get("created_at"), fallback)
                model = str(raw.get("model") or raw.get("model_slug") or "")
                message_id = str(row.get("uuid") or raw.get("id") or f"{session}:{index}")
                content = _text(raw.get("content"))
                if content:
                    messages.append(_message("claude_local", session, message_id, role=role, model=model, text=content, event_at=at, parent_id=str(row.get("parentUuid") or "")))
                usage = raw.get("usage") if isinstance(raw.get("usage"), Mapping) else {}
                if usage:
                    evidence.append(_token_evidence(session, f"{message_id}:usage", model, at, usage))
                for child_index, item in enumerate(raw.get("content") if isinstance(raw.get("content"), list) else []):
                    if isinstance(item, Mapping) and str(item.get("type") or "").startswith("tool"):
                        evidence.append(_tool_evidence(session, str(item.get("id") or f"{message_id}:tool:{child_index}"), model, at, str(item.get("name") or item.get("type") or "tool")))
            if row_count:
                for message in messages:
                    message["source_chat_id"] = session
                for item in evidence:
                    item["session"] = session
                title = next((_text(m["content_text"]).replace("\n", " ")[:180] for m in messages if m["role"] == "user"), f"Claude session {session[:36]}")
                yield _conversation("claude_local", session, title, messages, evidence, path, fallback, artifact_hash)


def _web_conversations(
    root: Path,
    heartbeat: Callable[[], None] | None = None,
    known_artifact_hashes: set[str] | None = None,
    totals: Counter[str] | None = None,
) -> Iterator[dict[str, Any]]:
    for path, member, conversation, artifact_hash in _conversation_payloads(
        root, heartbeat, known_artifact_hashes, totals
    ):
        if heartbeat is not None:
            heartbeat()
        fallback = UNKNOWN_EVENT_AT
        mapping = conversation.get("mapping")
        if isinstance(mapping, Mapping):
            session = str(conversation.get("conversation_id") or conversation.get("id") or stable_uuid("aichat.web", path.name, member))
            messages: list[dict[str, Any]] = []
            evidence: list[dict[str, Any]] = []
            for index, (node_id, node) in enumerate(mapping.items()):
                if not isinstance(node, Mapping) or not isinstance(node.get("message"), Mapping):
                    continue
                raw = node["message"]
                author = raw.get("author") if isinstance(raw.get("author"), Mapping) else {}
                role = _role(author.get("role") or raw.get("role"))
                metadata = raw.get("metadata") if isinstance(raw.get("metadata"), Mapping) else {}
                model = str(metadata.get("model_slug") or conversation.get("default_model_slug") or "")
                at = _time(raw.get("create_time") or raw.get("update_time"), fallback)
                message_id = str(raw.get("id") or node_id or f"{session}:{index}")
                content = _text(raw.get("content"))
                if content:
                    messages.append(_message("chatgpt_web", session, message_id, role=role, model=model, text=content, event_at=at, parent_id=str(node.get("parent") or "")))
                if role == "tool":
                    evidence.append(_tool_evidence(session, message_id, model, at, str(author.get("name") or metadata.get("recipient") or "chatgpt_tool")))
            title = str(conversation.get("title") or next((_text(m["content_text"])[:180] for m in messages if m["role"] == "user"), f"ChatGPT {session[:24]}"))[:180]
            yield _conversation("chatgpt_web", session, title, messages, evidence, path, fallback, artifact_hash)
            continue
        chat_messages = conversation.get("chat_messages")
        if isinstance(chat_messages, list) or conversation.get("uuid"):
            session = str(conversation.get("uuid") or conversation.get("id") or stable_uuid("aichat.web", path.name, member))
            messages = []
            for index, raw in enumerate(chat_messages if isinstance(chat_messages, list) else []):
                if not isinstance(raw, Mapping):
                    continue
                at = _time(raw.get("created_at") or raw.get("updated_at"), fallback)
                message_id = str(raw.get("uuid") or f"{session}:{index}")
                content = _text(raw.get("text") or raw.get("content"))
                if content:
                    messages.append(_message("claude_web", session, message_id, role=_role(raw.get("sender") or raw.get("role")), model="", text=content, event_at=at, parent_id=str(raw.get("parent_message_uuid") or "")))
            title = str(conversation.get("name") or next((_text(m["content_text"])[:180] for m in messages if m["role"] == "user"), f"Claude web {session[:24]}"))[:180]
            yield _conversation("claude_web", session, title, messages, [], path, fallback, artifact_hash)


def _token_evidence(session: str, source_id: str, model: str, at: datetime, usage: Mapping[str, Any]) -> dict[str, Any]:
    input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    total_tokens = max(int(usage.get("total_tokens") or 0), input_tokens + output_tokens)
    return {"kind": "token_receipt", "session": session, "source_id": source_id, "model": model, "event_at": at, "input_tokens": input_tokens, "output_tokens": output_tokens, "total_tokens": total_tokens, "metadata": {"token_source": "provider"}}


def _tool_evidence(session: str, source_id: str, model: str, at: datetime, tool: str) -> dict[str, Any]:
    return {"kind": "tool_call", "session": session, "source_id": source_id, "model": model, "event_at": at, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "metadata": {"tool_name": tool[:240], "payload_retained": False}}


def _conversation(lane: str, session: str, title: str, messages: list[dict[str, Any]], evidence: list[dict[str, Any]], path: Path, fallback: datetime, artifact_hash: str = "", metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {"lane": lane, "session": session, "title": title or f"{lane} conversation", "messages": messages, "evidence": evidence, "captured_at": datetime.now(UTC), "fallback": fallback, "artifact_hash": artifact_hash or _sha256(path), "metadata": dict(metadata or {})}


def _known_artifact_hashes(connection: Any) -> set[str]:
    """Hashes already persisted on Chat Children.

    Repeating a pull must stay append/upsert-only, but it must not parse every
    unchanged source artifact again. Hashes are held only in the Child lineage
    already used for provenance; no path is stored or exposed.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT DISTINCT lineage->>'source_artifact_sha256'
            FROM aichats
            WHERE coalesce(lineage->>'source_artifact_sha256','') <> ''
            """
        )
        hashes = {str(row[0]) for row in cursor.fetchall() if row[0]}
    # JobContext heartbeats require an idle connection. This is a read-only
    # lookup, so close its transaction before the first source-file heartbeat.
    connection.commit()
    return hashes


def _latest_messages(connection: Any, father_id: str) -> dict[tuple[str, str], tuple[int, str]]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""SELECT DISTINCT ON (source_lane_id,type_stable_id) source_lane_id,type_stable_id,source_version,content_hash::text FROM aichats WHERE palimpsest_id=%s ORDER BY source_lane_id,type_stable_id,source_version DESC""", (father_id,))
        return {(str(row["source_lane_id"]), str(row["type_stable_id"])): (int(row["source_version"]), str(row["content_hash"])) for row in cursor.fetchall()}


def _message_value(row: Mapping[str, Any], father_id: str, latest: Mapping[tuple[str, str], tuple[int, str]], artifact_hash: str) -> tuple[tuple[Any, ...] | None, str]:
    lane = str(row["source_lane_id"])
    session = str(row["source_chat_id"])
    message_id = str(row["source_message_id"])
    stable_id = f"{lane}:{session}:{message_id}"
    input_tokens = int(row.get("input_tokens") or 0)
    output_tokens = int(row.get("output_tokens") or 0)
    total_tokens = max(int(row.get("total_tokens") or 0), input_tokens + output_tokens)
    payload = {"session_id": session, "message_id": message_id, "parent_message_id": str(row.get("source_parent_message_id") or ""), "role": _role(row.get("role")), "model": str(row.get("model") or ""), "content_text": str(row.get("content_text") or ""), "input_tokens": input_tokens, "output_tokens": output_tokens, "total_tokens": total_tokens, "event_at": row["event_at"].isoformat()}
    content_hash = _canonical_hash(payload)
    previous = latest.get((lane, stable_id))
    if previous and previous[1] == content_hash:
        return None, "unchanged"
    version = previous[0] + 1 if previous else 1
    child_id = stable_uuid("aichat.message", stable_id, version)
    return ((MESSAGE_ROW_REGISTRY_ID, SOURCE_REGISTRY_IDS[lane], father_id, "message", lane, stable_id, "aichats", stable_id, version, "private", "active", False, row["event_at"], row["event_at"], row["event_at"], None, message_id, content_hash, _json({"importer": "aichat_historical_v2", "source_artifact_sha256": artifact_hash}), _json({"source_row_type": "message", "source_provider": lane, "raw_export_fallback_used": False}), child_id, session, message_id, payload["role"], payload["model"], payload["content_text"], payload["parent_message_id"], input_tokens, output_tokens, total_tokens), "updated" if previous else "inserted")


def _upsert_evidence(
    connection: Any, lane: str, rows: list[dict[str, Any]], artifact_hash: str,
    heartbeat: Callable[[], None] | None = None,
) -> Counter[str]:
    counts: Counter[str] = Counter()
    if not rows:
        return counts
    session = str(rows[0]["session"])
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""SELECT DISTINCT ON(source_record_id,evidence_kind) source_record_id,evidence_kind::text,version,content_hash::text,evidence_id,metadata FROM aichat_import_evidence WHERE source_lane_id=%s AND session_id=%s ORDER BY source_record_id,evidence_kind,version DESC""", (lane, session))
        latest = {
            (str(row["source_record_id"]), str(row["evidence_kind"])): (
                int(row["version"]), str(row["content_hash"]), str(row["evidence_id"]),
                dict(row.get("metadata") or {}),
            )
            for row in cursor.fetchall()
        }
    values = []
    for row in rows:
        source_id = f"{lane}:{session}:{row['source_id']}"
        kind = str(row["kind"])
        fact_metadata = dict(row.get("metadata") or {})
        metadata = {**fact_metadata, "source_artifact_sha256": artifact_hash, "historic_model_label_not_catalogue_registration": True}
        payload = {"session": session, "kind": kind, "model": str(row.get("model") or ""), "input_tokens": int(row.get("input_tokens") or 0), "output_tokens": int(row.get("output_tokens") or 0), "total_tokens": int(row.get("total_tokens") or 0), "event_at": row["event_at"].isoformat(), "metadata": fact_metadata}
        content_hash = _canonical_hash(payload)
        previous = latest.get((source_id, kind))
        legacy_hash = _canonical_hash({**payload, "metadata": previous[3]}) if previous else ""
        if previous and previous[1] in {content_hash, legacy_hash}:
            counts["unchanged"] += 1
            continue
        version = previous[0] + 1 if previous else 1
        evidence_id = stable_uuid("aichat.evidence", lane, source_id, kind, version)
        values.append((evidence_id, lane, session, source_id, kind, payload["model"], payload["input_tokens"], payload["output_tokens"], max(payload["total_tokens"], payload["input_tokens"] + payload["output_tokens"]), row["event_at"], content_hash, _json(metadata), version, previous[2] if previous else None))
        latest[(source_id, kind)] = (version, content_hash, str(evidence_id), metadata)
        counts["updated" if previous else "inserted"] += 1
    if values:
        with connection.cursor() as cursor:
            for offset in range(0, len(values), 500):
                execute_values(cursor, """INSERT INTO aichat_import_evidence(evidence_id,source_lane_id,session_id,source_record_id,evidence_kind,model_label,input_tokens,output_tokens,total_tokens,event_at,content_hash,metadata,version,supersedes_evidence_id) VALUES %s""", values[offset:offset + 500], page_size=500)
                if heartbeat is not None:
                    connection.commit()
                    heartbeat()
    return counts


def _import_conversation(
    connection: Any, conversation: Mapping[str, Any],
    heartbeat: Callable[[], None] | None = None,
) -> tuple[Counter[str], str]:
    lane = str(conversation["lane"])
    session = str(conversation["session"])
    messages = sorted(conversation["messages"], key=lambda row: (row["event_at"], row["source_message_id"]))
    stable_id = f"{lane}:{session}"
    father_id = str(palimpsest_id(CONVERSATION_ROW_REGISTRY_ID, SOURCE_REGISTRY_IDS[lane], stable_id))
    fallback = conversation["fallback"]
    first_at = min((row["event_at"] for row in messages), default=fallback)
    last_at = max((row["event_at"] for row in messages), default=first_at)
    body, compression = build_conversation_projection(messages)
    models = sorted({str(row.get("model") or "") for row in messages if str(row.get("model") or "")})
    tokens = {"input": sum(int(row.get("input_tokens") or 0) for row in conversation["evidence"] if row["kind"] == "token_receipt"), "output": sum(int(row.get("output_tokens") or 0) for row in conversation["evidence"] if row["kind"] == "token_receipt"), "total": sum(int(row.get("total_tokens") or 0) for row in conversation["evidence"] if row["kind"] == "token_receipt")}
    tokens["total"] = max(tokens["total"], tokens["input"] + tokens["output"])
    # Father must exist before any chunk commit because Child rows enforce the
    # identity link.  The projection is already complete from the source
    # conversation, so publishing it first is truthful and retry-safe.
    with connection.cursor() as cursor:
        _upsert_father(cursor, lane=lane, session=session, title=str(conversation["title"]), body=body, first_at=first_at, last_at=last_at, captured_at=max(conversation["captured_at"], last_at), message_count=len(messages), models=models, tokens=tokens, compression=compression, extra_metadata=conversation.get("metadata"))
    connection.commit()
    if heartbeat is not None:
        heartbeat()
    latest = _latest_messages(connection, father_id)
    counts: Counter[str] = Counter()
    values = []
    for row in messages:
        value, status = _message_value(row, father_id, latest, str(conversation["artifact_hash"]))
        counts[f"messages_{status}"] += 1
        if value is not None:
            values.append(value)
            latest[(lane, str(value[5]))] = (int(value[8]), str(value[17]))
    if values:
        with connection.cursor() as cursor:
            for offset in range(0, len(values), 500):
                execute_values(cursor, _MESSAGE_INSERT, values[offset:offset + 500], page_size=500)
                if heartbeat is not None:
                    connection.commit()
                    heartbeat()
    evidence_counts = _upsert_evidence(connection, lane, list(conversation["evidence"]), str(conversation["artifact_hash"]), heartbeat)
    counts.update({f"evidence_{key}": value for key, value in evidence_counts.items()})
    counts["conversations"] += 1
    # Close read-only transactions too (for example metadata-only sessions
    # where no message/evidence INSERT occurred) before the next heartbeat.
    connection.commit()
    return counts, father_id


def run_historical_import(connection: Any, source_label: str, context: Any) -> dict[str, Any]:
    sources = configured_import_sources()
    config = sources.get(source_label)
    if config is None:
        raise ValueError("AI Chat import source is not configured")
    last_heartbeat = 0.0

    def heartbeat() -> None:
        nonlocal last_heartbeat
        now = time.monotonic()
        if now - last_heartbeat >= 10:
            context.raise_if_cancelled()
            last_heartbeat = now

    totals: Counter[str] = Counter()
    totals.update(refresh_codex_session_identities(connection, config["codex_roots"], heartbeat))
    known_artifacts = _known_artifact_hashes(connection)
    streams: tuple[Iterable[dict[str, Any]], ...] = (
        _codex_conversations(config["codex_roots"], heartbeat, known_artifacts, totals),
        _claude_conversations(config["claude_roots"], heartbeat, known_artifacts, totals),
        _web_conversations(config["web_export_root"], heartbeat, known_artifacts, totals),
    )
    father_ids: list[str] = []
    since_heartbeat = 0
    for stream in streams:
        for conversation in stream:
            try:
                counts, father_id = _import_conversation(connection, conversation, heartbeat)
            except Exception as exc:
                lane = str(conversation.get("lane") or "unknown")
                session_hash = hashlib.sha256(str(conversation.get("session") or "").encode()).hexdigest()[:12]
                raise RuntimeError(
                    f"AI Chat import failed for lane={lane} session_hash={session_hash}: {exc}"
                ) from exc
            totals.update(counts)
            father_ids.append(father_id)
            since_heartbeat += 1
            if since_heartbeat >= 10:
                connection.commit()
                context.raise_if_cancelled()
                since_heartbeat = 0
    connection.commit()
    context.raise_if_cancelled()
    return {
        "ok": True,
        "source_label": source_label,
        "mode": "append_upsert",
        "counts": dict(totals),
        "father_ids": list(dict.fromkeys(father_ids)),
        "cache_namespace": "aichats",
        "raw_tool_payloads_stored": False,
    }
