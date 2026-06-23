"""Source adapters for the assistant usage v2 index."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping
import zipfile

from suite.walls.assistant_usage.records import (
    AssistantUsageError,
    DEFAULT_TIMEZONE,
    TokenBreakdown,
    make_usage_row,
    normalize_event_at,
    usage_from_provider,
)


def codex_local_rows(
    root: Path,
    *,
    timezone_name: str = DEFAULT_TIMEZONE,
    paths: Iterable[Path] | None = None,
) -> list[dict[str, Any]]:
    if not root.exists():
        raise AssistantUsageError(f"missing Codex sessions root: {root}")
    rows: list[dict[str, Any]] = []
    file_paths = sorted(Path(path) for path in paths) if paths is not None else sorted(root.rglob("*.jsonl"))
    for path in file_paths:
        if not path.is_file():
            continue
        file_rows = list(_iter_jsonl(path))
        session_meta = _codex_session_meta(file_rows)
        current_model = ""
        conv_messages = conv_input = conv_output = 0
        conv_first_ts: Any = None
        conv_models: list[str] = []
        conv_cwd = ""
        for index, row in enumerate(file_rows):
            payload = row.get("payload") if isinstance(row.get("payload"), Mapping) else {}
            if row.get("type") == "turn_context" and isinstance(payload, Mapping):
                current_model = _model_from_mapping(payload) or current_model
                conv_cwd = conv_cwd or str(payload.get("cwd") or "")
            elif isinstance(payload, Mapping):
                current_model = (
                    _model_from_mapping(payload)
                    or _model_from_mapping(payload.get("collaboration_mode", {}).get("settings", {}) if isinstance(payload.get("collaboration_mode"), Mapping) else {})
                    or current_model
                )
            timestamp = row.get("timestamp") or path.stat().st_mtime
            if row.get("type") == "event_msg" and payload.get("type") == "token_count":
                info = payload.get("info") if isinstance(payload.get("info"), Mapping) else {}
                usage = info.get("last_token_usage") or info.get("total_token_usage") or {}
                if not isinstance(usage, Mapping) or not usage:
                    continue
                rows.append(
                    make_usage_row(
                        source="Codex local",
                        internal_source_type="codex_usage_event",
                        record_kind="token_receipt",
                        event_at=timestamp,
                        source_path=path,
                        source_record_id=f"{path.stem}:usage:{index}",
                        model=current_model,
                        model_source="codex_turn_context" if current_model else "",
                        token_breakdown=usage_from_provider(usage),
                        thread_key=str(path),
                        agent_kind=session_meta["agent_kind"],
                        agent_nickname=session_meta["agent_nickname"],
                        parent_thread_id=session_meta["parent_thread_id"],
                        timezone_name=timezone_name,
                        event_id_parts=(str(index),),
                    )
                )
                continue
            if row.get("type") != "response_item" or not isinstance(payload, Mapping):
                continue
            if payload.get("type") != "message":
                continue
            role = str(payload.get("role") or "")
            if role not in {"user", "assistant"}:
                continue
            rows.append(
                make_usage_row(
                    source="Codex local",
                    internal_source_type="codex_session_jsonl",
                    record_kind="message",
                    event_at=timestamp,
                    source_path=path,
                    source_record_id=f"{path.stem}:{role}:{index}",
                    role=role,
                    model=_model_from_mapping(payload) or current_model,
                    model_source="codex_message_or_turn_context" if (_model_from_mapping(payload) or current_model) else "",
                    message_count=1,
                    input_messages=1 if role == "user" else 0,
                    output_messages=1 if role == "assistant" else 0,
                    thread_key=str(path),
                    agent_kind=session_meta["agent_kind"],
                    agent_nickname=session_meta["agent_nickname"],
                    parent_thread_id=session_meta["parent_thread_id"],
                    token_breakdown=TokenBreakdown(),
                    timezone_name=timezone_name,
                    event_id_parts=(str(index),),
                )
            )
            conv_messages += 1
            conv_input += 1 if role == "user" else 0
            conv_output += 1 if role == "assistant" else 0
            if conv_first_ts is None:
                conv_first_ts = timestamp
            msg_model = _model_from_mapping(payload) or current_model
            if msg_model and msg_model not in conv_models:
                conv_models.append(msg_model)
        # one conversation record per Codex session (grouped by cwd) -> becomes an
        # agent_session in the spine, like the web exports. Local sessions previously
        # produced only message/token_receipt rows and never appeared as conversations.
        if conv_messages:
            rows.append(
                make_usage_row(
                    source="Codex local",
                    internal_source_type="codex_session",
                    record_kind="conversation",
                    event_at=conv_first_ts or path.stat().st_mtime,
                    source_path=path,
                    source_record_id=f"{path.stem}:conversation",
                    model=conv_models[0] if conv_models else "",
                    model_source="codex_turn_context" if conv_models else "",
                    message_count=conv_messages,
                    input_messages=conv_input,
                    output_messages=conv_output,
                    thread_key=str(path),
                    agent_kind=session_meta["agent_kind"],
                    agent_nickname=session_meta["agent_nickname"],
                    parent_thread_id=conv_cwd or session_meta["parent_thread_id"],
                    token_breakdown=TokenBreakdown(),
                    timezone_name=timezone_name,
                    event_id_parts=("conversation",),
                )
            )
    return rows


def claude_local_rows(
    root: Path,
    *,
    timezone_name: str = DEFAULT_TIMEZONE,
    paths: Iterable[Path] | None = None,
) -> list[dict[str, Any]]:
    if not root.exists():
        raise AssistantUsageError(f"missing Claude projects root: {root}")
    rows: list[dict[str, Any]] = []
    file_paths = sorted(Path(path) for path in paths) if paths is not None else sorted(root.rglob("*.jsonl"))
    for path in file_paths:
        if not path.is_file():
            continue
        file_rows = list(_iter_jsonl(path))
        file_meta = _claude_file_agent_meta(path, file_rows)
        for index, row in enumerate(file_rows):
            message = row.get("message") if isinstance(row.get("message"), Mapping) else {}
            role = str(message.get("role") or row.get("type") or row.get("role") or "")
            if role not in {"user", "assistant"}:
                continue
            model = str(message.get("model") or message.get("model_slug") or row.get("model") or row.get("model_slug") or "")
            usage = message.get("usage") if isinstance(message.get("usage"), Mapping) else {}
            source_record_id = str(row.get("uuid") or row.get("id") or f"{path.stem}:{index}")
            rows.append(
                make_usage_row(
                    source="Claude local",
                    internal_source_type="claude_code_jsonl",
                    record_kind="message",
                    event_at=row.get("timestamp") or row.get("created_at") or path.stat().st_mtime,
                    source_path=path,
                    source_record_id=source_record_id,
                    role=role,
                    model=model,
                    model_source="claude_message_model" if model else "",
                    message_count=1,
                    input_messages=1 if role == "user" else 0,
                    output_messages=1 if role == "assistant" else 0,
                    thread_key=str(path),
                    agent_kind="subagent" if file_meta["is_subagent"] or bool(row.get("isSidechain")) else "main",
                    agent_nickname=file_meta["agent_nickname"],
                    parent_thread_id=str(row.get("parentUuid") or file_meta["parent_thread_id"] or ""),
                    token_breakdown=usage_from_provider(usage, synthesize_total=True),
                    timezone_name=timezone_name,
                    event_id_parts=(str(index),),
                )
            )
    return rows


def chatgpt_web_export_rows(
    root: Path,
    *,
    timezone_name: str = DEFAULT_TIMEZONE,
    paths: Iterable[Path] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source_path, payload in _conversation_payloads(root, provider="gpt", paths=paths):
        for index, conversation in enumerate(_conversation_candidates(payload)):
            if not isinstance(conversation, Mapping) or "mapping" not in conversation:
                continue
            messages = _chatgpt_messages(conversation)
            roles = [_message_role(message) for message in messages]
            input_messages = sum(1 for role in roles if role == "user")
            output_messages = sum(1 for role in roles if role == "assistant")
            message_count = input_messages + output_messages
            if message_count == 0:
                continue
            model = _chatgpt_model(conversation, messages)
            conversation_id = str(conversation.get("conversation_id") or conversation.get("id") or f"chatgpt:{index}")
            rows.append(
                make_usage_row(
                    source="ChatGPT web export",
                    internal_source_type="chatgpt_web_export",
                    record_kind="conversation",
                    event_at=_conversation_timestamp(conversation),
                    source_path=source_path,
                    source_record_id=conversation_id,
                    model=model,
                    model_source="chatgpt_export_metadata" if model else "",
                    message_count=message_count,
                    input_messages=input_messages,
                    output_messages=output_messages,
                    thread_key=f"ChatGPT web export:{conversation_id}",
                    token_breakdown=TokenBreakdown(),
                    timezone_name=timezone_name,
                    event_id_parts=(str(index),),
                )
            )
    return rows


def claude_web_export_rows(
    root: Path,
    *,
    timezone_name: str = DEFAULT_TIMEZONE,
    paths: Iterable[Path] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source_path, payload in _conversation_payloads(root, provider="claude", paths=paths):
        for index, conversation in enumerate(_conversation_candidates(payload)):
            if not isinstance(conversation, Mapping) or not (conversation.get("uuid") or conversation.get("chat_messages") is not None):
                continue
            messages = conversation.get("chat_messages") if isinstance(conversation.get("chat_messages"), list) else []
            model = _model_from_messages(messages)
            input_messages = sum(1 for m in messages if isinstance(m, Mapping) and str(m.get("sender") or m.get("role") or "") in {"human", "user"})
            output_messages = sum(1 for m in messages if isinstance(m, Mapping) and str(m.get("sender") or m.get("role") or "") == "assistant")
            conversation_id = str(conversation.get("uuid") or conversation.get("id") or f"claude-web:{index}")
            rows.append(
                make_usage_row(
                    source="Claude web export",
                    internal_source_type="claude_web_export",
                    record_kind="conversation" if messages else "metadata",
                    event_at=conversation.get("updated_at") or conversation.get("created_at"),
                    source_path=source_path,
                    source_record_id=conversation_id,
                    model=model,
                    model_source="claude_web_message_metadata" if model else "",
                    message_count=len(messages),
                    input_messages=input_messages,
                    output_messages=output_messages,
                    thread_key=f"Claude web export:{conversation_id}",
                    token_breakdown=TokenBreakdown(),
                    timezone_name=timezone_name,
                    event_id_parts=(str(index),),
                )
            )
    return rows


def build_all_rows(
    *,
    codex_sessions: Path,
    claude_projects: Path,
    web_export_dir: Path,
    timezone_name: str = DEFAULT_TIMEZONE,
    codex_paths: Iterable[Path] | None = None,
    claude_paths: Iterable[Path] | None = None,
    web_paths: Iterable[Path] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    rows.extend(codex_local_rows(codex_sessions, timezone_name=timezone_name, paths=codex_paths))
    rows.extend(claude_local_rows(claude_projects, timezone_name=timezone_name, paths=claude_paths))
    rows.extend(chatgpt_web_export_rows(web_export_dir, timezone_name=timezone_name, paths=web_paths))
    rows.extend(claude_web_export_rows(web_export_dir, timezone_name=timezone_name, paths=web_paths))
    return rows


def _conversation_payloads(root: Path, *, provider: str, paths: Iterable[Path] | None = None) -> Iterable[tuple[str, Any]]:
    if not root.exists():
        return
    file_paths = sorted(Path(path) for path in paths) if paths is not None else sorted(root.rglob("*"))
    for path in file_paths:
        if path.is_dir():
            continue
        if path.suffix.lower() == ".json":
            if "conversation" not in path.name.lower():
                continue
            payload = _load_json_file(path)
            if payload is not None and _payload_matches(payload, provider):
                yield str(path), payload
        elif path.suffix.lower() == ".zip":
            # Skip a zip whose extracted folder is already present, so the same
            # conversations are not ingested twice (folder + zip) and the large
            # archive is never opened.
            extracted = path.with_suffix("")
            if extracted.is_dir():
                continue
            yield from _zip_payloads(path, provider)


def _zip_payloads(path: Path, provider: str) -> Iterable[tuple[str, Any]]:
    try:
        with zipfile.ZipFile(path) as archive:
            for member in sorted(archive.namelist()):
                name = Path(member).name.lower()
                if "conversation" not in name or not name.endswith(".json"):
                    continue
                info = archive.getinfo(member)
                if info.file_size > 50 * 1024 * 1024:
                    continue
                try:
                    payload = json.loads(archive.read(member).decode("utf-8"))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if _payload_matches(payload, provider):
                    yield f"{path}#{member}", payload
    except (OSError, zipfile.BadZipFile):
        return


def _payload_matches(payload: Any, provider: str) -> bool:
    rows = _conversation_candidates(payload)
    if provider == "gpt":
        return any(isinstance(row, Mapping) and "mapping" in row for row in rows)
    return any(isinstance(row, Mapping) and ("chat_messages" in row or "uuid" in row and "account" in row) for row in rows)


def _conversation_candidates(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping):
        for key in ("conversations", "items", "data"):
            if isinstance(payload.get(key), list):
                return list(payload[key])
        return [payload]
    return []


def _chatgpt_messages(conversation: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    messages: list[Mapping[str, Any]] = []
    mapping = conversation.get("mapping")
    if isinstance(mapping, Mapping):
        for node in mapping.values():
            if isinstance(node, Mapping) and isinstance(node.get("message"), Mapping):
                messages.append(node["message"])
    return messages


def _chatgpt_model(conversation: Mapping[str, Any], messages: list[Mapping[str, Any]]) -> str:
    models = []
    for key in ("default_model_slug", "model", "model_slug"):
        if conversation.get(key):
            models.append(str(conversation[key]))
    for message in messages:
        metadata = message.get("metadata") if isinstance(message.get("metadata"), Mapping) else {}
        for key in ("model_slug", "model", "selected_github_model"):
            if metadata.get(key):
                models.append(str(metadata[key]))
    return ", ".join(dict.fromkeys(model.strip() for model in models if model.strip()))[:180]


def _model_from_messages(messages: list[Any]) -> str:
    models = []
    for message in messages:
        if not isinstance(message, Mapping):
            continue
        for key in ("model", "model_slug"):
            if message.get(key):
                models.append(str(message[key]))
        metadata = message.get("metadata") if isinstance(message.get("metadata"), Mapping) else {}
        for key in ("model", "model_slug"):
            if metadata.get(key):
                models.append(str(metadata[key]))
    return ", ".join(dict.fromkeys(model.strip() for model in models if model.strip()))[:180]


def _message_role(message: Mapping[str, Any]) -> str:
    author = message.get("author") if isinstance(message.get("author"), Mapping) else {}
    return str(author.get("role") or message.get("role") or "").strip()


def _conversation_timestamp(row: Mapping[str, Any]) -> Any:
    for key in ("update_time", "create_time", "updated_at", "created_at", "timestamp"):
        if row.get(key):
            return row[key]
    return None


def _model_from_mapping(value: Any) -> str:
    if not isinstance(value, Mapping):
        return ""
    for key in ("model", "model_slug", "default_model_slug"):
        if value.get(key):
            return str(value[key]).strip()
    return ""


def _codex_session_meta(rows: list[Mapping[str, Any]]) -> dict[str, str]:
    for row in rows:
        if row.get("type") != "session_meta":
            continue
        payload = row.get("payload") if isinstance(row.get("payload"), Mapping) else {}
        source = payload.get("source") if isinstance(payload.get("source"), Mapping) else {}
        is_subagent = payload.get("thread_source") == "subagent" or "subagent" in source
        return {
            "agent_kind": "subagent" if is_subagent else "main",
            "agent_nickname": str(payload.get("agent_nickname") or ""),
            "parent_thread_id": str(payload.get("parent_thread_id") or ""),
        }
    return {"agent_kind": "main", "agent_nickname": "", "parent_thread_id": ""}


def _claude_file_agent_meta(path: Path, rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    is_subagent = "local-agent-mode-sessions" in path.as_posix()
    agent_nickname = ""
    parent_thread_id = ""
    for row in rows[:100]:
        if row.get("isSidechain"):
            is_subagent = True
        if row.get("parentUuid") and not parent_thread_id:
            parent_thread_id = str(row.get("parentUuid") or "")
        if row.get("type") == "agent-name" and row.get("agentName"):
            agent_nickname = str(row.get("agentName") or "")
        if row.get("type") == "custom-title" and not agent_nickname and row.get("customTitle"):
            agent_nickname = str(row.get("customTitle") or "")
    return {"is_subagent": is_subagent, "agent_nickname": agent_nickname[:120], "parent_thread_id": parent_thread_id[:120]}


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def _load_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return None
