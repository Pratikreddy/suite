#!/usr/bin/env python3
"""Matrix bot wrapper for Palimpsest RAG replies.

This bot is intentionally separate from the Matrix collector. The collector
owns source ingestion and materialization; this file only reads Matrix messages,
retrieves Palimpsest context, and optionally sends a Matrix notice reply.
Actual sends require `--send`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Mapping


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.communications import matrix_collect  # noqa: E402
from backend.children._shared import llm_chat  # noqa: E402
from backend.father.palimpsest_rag_access import search_palimpsest_sections  # noqa: E402


STATE_PATH = matrix_collect.COMM_ROOT / "matrix-rag-bot-state.json"
WHIS_AGENT_EVENTS_INDEX = matrix_collect.COMM_ROOT / "whis-agent-events.jsonl"
WHIS_SECRET_PATH = ROOT / "runtime" / "secrets" / "matrix-whis.json"
DEFAULT_TRIGGERS = ("!whis", "whis:", "!palimpsest", "!rag", "palimpsest:", "rag:")
DEFAULT_ADDRESS_KEYWORDS = ("whis", "rag", "palimpsest")
DEFAULT_REPLY_LIMIT = 3
DEFAULT_RAG_KIND = "tweet"
DEFAULT_REPLY_NAME = "Whis"
BOT_REPLY_MARKER = "suite.whis_rag_reply"
MAIN_THREAD_ID = "main"
DEFAULT_RAG_MODE = "auto"
KNOWN_RAG_MODES = ("auto", "always", "off")
DEFAULT_DEBOUNCE_SECONDS = 8.0
PENDING_LIMIT = 12


def whis_credentials(args: argparse.Namespace) -> tuple[str, str, str, str]:
    """(homeserver, username, password, user_id) for the DEDICATED @whis account.

    Whis must never send as the human account — that is the self-chat bug.
    Credentials live in runtime/secrets/matrix-whis.json (registered
    2026-07-04 on the local Synapse).
    """
    homeserver = str(getattr(args, "homeserver", "") or "").strip() or matrix_collect.credentials(args)[0]
    if not WHIS_SECRET_PATH.exists():
        raise RuntimeError(f"missing {WHIS_SECRET_PATH} - register the @whis account first")
    payload = json.loads(WHIS_SECRET_PATH.read_text(encoding="utf-8"))
    return homeserver, str(payload["username"]), str(payload["password"]), str(payload.get("user_id") or "")


def whis_token(homeserver: str, username: str, password: str, state: dict[str, Any]) -> str:
    """Token cached in the BOT's own state file - never the collector's."""
    token = str(state.get("whis_access_token") or "")
    if token:
        return token
    token = matrix_collect.login(homeserver, username, password)
    state["whis_access_token"] = token
    state["whis_access_token_created_at"] = now_iso()
    write_state(state)
    return token


SearchFunc = Callable[..., dict[str, Any]]


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _short_hash(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:20]


def record_whis_agent_event(
    *,
    source_event: Mapping[str, Any],
    reply: Mapping[str, Any],
    row_type: str,
    send_result: Mapping[str, Any] | None,
    reply_name: str,
) -> None:
    """Persist Whis activity as a communications child source, not a loose bot log."""
    created_at = now_iso()
    trigger_event_id = str(source_event.get("event_id") or reply.get("event_id") or "")
    send_event_id = str((send_result or {}).get("event_id") or (send_result or {}).get("id") or "")
    room_id = str(source_event.get("room_id") or reply.get("room_id") or "")
    llm = reply.get("llm") if isinstance(reply.get("llm"), Mapping) else {}
    row = {
        "schema_version": "suite-whis-agent-event-v1",
        "id": f"whis:{_short_hash([trigger_event_id, send_event_id, room_id, created_at])}",
        "row_type": row_type,
        "source_lane_id": "whis",
        "source_tool": "matrix_whis_rag",
        "reply_name": reply_name,
        "room_id": room_id,
        "conversation_id": str(reply.get("conversation_id") or room_id),
        "thread_id": str(reply.get("thread_id") or MAIN_THREAD_ID),
        "trigger_event_id": trigger_event_id,
        "trigger_event_ids": list(reply.get("trigger_event_ids") or ([trigger_event_id] if trigger_event_id else []))[:PENDING_LIMIT],
        "coalesced_message_count": int(reply.get("coalesced_message_count") or 1),
        "send_event_id": send_event_id,
        "sender": reply_name,
        "message_type": "m.text",
        "query": str(reply.get("query") or reply.get("command") or matrix_message_body(source_event) or ""),
        "reply_body": str(reply.get("reply_body") or ""),
        "reply_html": str(reply.get("reply_html") or ""),
        "retrieval": reply.get("retrieval") if isinstance(reply.get("retrieval"), Mapping) else {},
        "rag_mode": str(reply.get("rag_mode") or ""),
        "rag_used": bool(reply.get("rag_used")),
        "llm": {key: llm.get(key) for key in ("ok", "provider", "model", "key_source", "latency_ms", "fallback_used")},
        "provider": str(llm.get("provider") or ("local" if not llm else "")),
        "model": str(llm.get("model") or ""),
        "latency_ms": int(float(llm.get("latency_ms") or 0)) if str(llm.get("latency_ms") or "").replace(".", "", 1).isdigit() else 0,
        "send_result": dict(send_result or {}),
        "created_at": created_at,
        "sent_at": created_at,
    }
    matrix_collect.append_jsonl(WHIS_AGENT_EVENTS_INDEX, [row])


def load_state(path: Path = STATE_PATH) -> dict[str, Any]:
    return matrix_collect.load_json(path, {})


def write_state(payload: Mapping[str, Any], path: Path = STATE_PATH) -> None:
    matrix_collect.write_json(path, dict(payload))


def matrix_message_body(event: Mapping[str, Any]) -> str:
    if str(event.get("type") or "") != "m.room.message":
        return ""
    content = event.get("content") if isinstance(event.get("content"), Mapping) else {}
    if content.get(BOT_REPLY_MARKER):
        return ""
    msgtype = str(content.get("msgtype") or "")
    if msgtype != "m.text":
        return ""
    return str(content.get("body") or "").strip()


def _contains_address_keyword(body: str, keywords: tuple[str, ...] = DEFAULT_ADDRESS_KEYWORDS) -> bool:
    lowered = f" {str(body or '').lower()} "
    normalized = "".join(ch if ch.isalnum() else " " for ch in lowered)
    padded = f" {normalized} "
    return any(f" {keyword.lower()} " in padded for keyword in keywords)


def extract_rag_query(
    body: str,
    triggers: tuple[str, ...] = DEFAULT_TRIGGERS,
    *,
    allow_plain: bool = False,
    address_keywords: tuple[str, ...] = DEFAULT_ADDRESS_KEYWORDS,
) -> str:
    stripped = str(body or "").strip()
    lowered = stripped.lower()
    for trigger in triggers:
        marker = trigger.lower()
        if lowered.startswith(marker):
            query = stripped[len(trigger) :].strip()
            return query or stripped
    if allow_plain or _contains_address_keyword(stripped, address_keywords):
        return stripped
    return ""


CHAT_CONFIG_DEFAULTS = {
    "provider": "auto",
    "model": "",
    "kind": DEFAULT_RAG_KIND,
    "k": DEFAULT_REPLY_LIMIT,
    "rag_mode": DEFAULT_RAG_MODE,
}
KNOWN_KINDS = ("tweet", "meeting", "email", "chat", "media", "all")


def chat_config(state: Mapping[str, Any]) -> dict[str, Any]:
    saved = state.get("chat_config") if isinstance(state.get("chat_config"), Mapping) else {}
    config = {**CHAT_CONFIG_DEFAULTS, **{k: saved[k] for k in CHAT_CONFIG_DEFAULTS if k in saved}}
    try:
        current_k = int(config.get("k") or DEFAULT_REPLY_LIMIT)
    except (TypeError, ValueError):
        current_k = DEFAULT_REPLY_LIMIT
    if current_k == 4:
        config["k"] = DEFAULT_REPLY_LIMIT
    if str(config.get("provider") or "") == "gemini":
        config["provider"] = "auto"
    if str(config.get("rag_mode") or "") not in KNOWN_RAG_MODES:
        config["rag_mode"] = DEFAULT_RAG_MODE
    return config


def _command_word(body: str) -> str:
    lowered = str(body or "").strip().lower()
    return lowered.split()[0].lstrip("/!").rstrip(":") if lowered.split() else ""


def _clean_thread_title(value: str) -> str:
    title = " ".join(str(value or "").split())
    return title[:80] or "Untitled thread"


def _thread_id_for(title: str) -> str:
    seed = [title, now_iso()]
    return f"thr_{_short_hash(seed)[:10]}"


def _room_thread_state(state: dict[str, Any], room_id: str) -> dict[str, Any]:
    room_threads = state.setdefault("room_threads", {})
    room_key = str(room_id or "default")
    entry = room_threads.setdefault(room_key, {})
    threads = entry.setdefault("threads", {})
    if MAIN_THREAD_ID not in threads:
        threads[MAIN_THREAD_ID] = {
            "thread_id": MAIN_THREAD_ID,
            "title": "Main chat",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
    entry.setdefault("active_thread_id", MAIN_THREAD_ID)
    return entry


def active_thread_id(state: Mapping[str, Any], room_id: str) -> str:
    room_threads = state.get("room_threads") if isinstance(state.get("room_threads"), Mapping) else {}
    entry = room_threads.get(str(room_id or "default")) if isinstance(room_threads, Mapping) else {}
    active = str((entry or {}).get("active_thread_id") or MAIN_THREAD_ID)
    threads = (entry or {}).get("threads") if isinstance((entry or {}).get("threads"), Mapping) else {}
    return active if active in threads else MAIN_THREAD_ID


def conversation_key_for_thread(room_id: str, thread_id: str) -> str:
    return str(room_id or "default") if thread_id == MAIN_THREAD_ID else f"{room_id}::thread::{thread_id}"


def conversation_key(state: Mapping[str, Any], room_id: str) -> str:
    return conversation_key_for_thread(room_id, active_thread_id(state, room_id))


def thread_summary(state: dict[str, Any], room_id: str) -> str:
    entry = _room_thread_state(state, room_id)
    active = str(entry.get("active_thread_id") or MAIN_THREAD_ID)
    threads = entry.get("threads") if isinstance(entry.get("threads"), Mapping) else {}
    rows = sorted(
        [t for t in threads.values() if isinstance(t, Mapping)],
        key=lambda t: str(t.get("updated_at") or t.get("created_at") or ""),
        reverse=True,
    )[:8]
    lines = [f"active: {active}"]
    for thread in rows:
        thread_id = str(thread.get("thread_id") or "")
        title = str(thread.get("title") or thread_id)
        marker = "*" if thread_id == active else "-"
        lines.append(f"{marker} {thread_id}: {title}")
    return "\n".join(lines)


def handle_thread_command(word0: str, parts: list[str], state: dict[str, Any], room_id: str) -> str:
    entry = _room_thread_state(state, room_id)
    threads = entry.setdefault("threads", {})
    now = now_iso()
    action = parts[1].lower() if word0 == "thread" and len(parts) > 1 else ""
    if word0 == "threads" or (word0 == "thread" and action in {"", "list", "ls"}):
        return "Whis threads:\n" + thread_summary(state, room_id)
    if word0 in {"main"} or (word0 == "thread" and action == "main"):
        entry["active_thread_id"] = MAIN_THREAD_ID
        threads[MAIN_THREAD_ID]["updated_at"] = now
        write_state(state)
        return "thread set: main"
    if word0 == "new" or (word0 == "thread" and action == "new"):
        raw_title = " ".join(parts[1:] if word0 == "new" else parts[2:])
        title = _clean_thread_title(raw_title or "New thread")
        thread_id = _thread_id_for(title)
        threads[thread_id] = {"thread_id": thread_id, "title": title, "created_at": now, "updated_at": now}
        entry["active_thread_id"] = thread_id
        write_state(state)
        return f"thread created: {thread_id} · {title}"
    if word0 == "thread" and action in {"use", "switch"}:
        if len(parts) < 3:
            return "use: /thread use <thread_id>"
        thread_id = parts[2]
        if thread_id not in threads:
            return f"unknown thread '{thread_id}'. Use /threads"
        entry["active_thread_id"] = thread_id
        threads[thread_id]["updated_at"] = now
        write_state(state)
        return f"thread set: {thread_id} · {threads[thread_id].get('title', '')}"
    if word0 == "thread" and action == "rename":
        active = str(entry.get("active_thread_id") or MAIN_THREAD_ID)
        title = _clean_thread_title(" ".join(parts[2:]))
        threads.setdefault(active, {"thread_id": active, "created_at": now})
        threads[active]["title"] = title
        threads[active]["updated_at"] = now
        write_state(state)
        return f"thread renamed: {active} · {title}"
    return "thread commands: /new <title>, /threads, /thread use <id>, /thread main, /thread rename <title>"


def handle_command(body: str, state: dict[str, Any], room_id: str = "") -> str | None:
    """In-chat config: returns a confirmation body if the message was a command.

    /model auto|openrouter [model-id]          pin provider (+optional model)
    /filter tweet|meeting|email|chat|media|all what RAG searches when it runs
    /rag auto|always|off                        dynamic RAG mode
    /new <title>, /threads, /thread use <id>     logical Matrix-side threads
    /k N                                       packets per answer
    /status                                    current config + collection counts
    /help                                      this list
    Also accepts !model, model:, etc.
    """
    stripped = str(body or "").strip()
    word0 = _command_word(stripped)
    command_words = {
        "model", "provider", "filter", "kind", "rag", "k", "status", "help", "config",
        "thread", "threads", "new", "main",
    }
    if word0 not in command_words:
        return None
    parts = stripped.split()
    config = chat_config(state)
    if word0 == "help":
        return ("Whis commands:\n"
                "/model auto|openrouter [model-id] - pin provider (auto = Suite OpenRouter policy)\n"
                "/filter tweet|meeting|email|chat|media|all - what RAG searches when it runs\n"
                "/rag auto|always|off - dynamic retrieval mode\n"
                "/new <title> - start a logical thread in this Matrix room\n"
                "/threads - list threads; /thread use <id>; /thread main; /thread rename <title>\n"
                "/k N - packets per answer\n"
                "/status - current config\n"
                "Anything else = normal question.")
    if word0 in {"thread", "threads", "new", "main"}:
        return handle_thread_command(word0, parts, state, room_id)
    if word0 == "status":
        try:
            from backend.father.palimpsest_rag_access import collection_counts  # type: ignore
            counts = collection_counts()
        except Exception:  # noqa: BLE001 - status must never crash
            counts = {}
        thread_line = thread_summary(state, room_id) if room_id else "active: main"
        return ("Whis config:\n"
                f"provider: {config['provider']}{f' · model: {config.get('model')}' if config.get('model') else ''} "
                f"(auto = Suite OpenRouter policy, default {llm_chat.openrouter_model()})\n"
                f"rag: mode={config['rag_mode']} · kind={config['kind']} · k={config['k']}\n"
                f"{thread_line}\n"
                + (f"collections: {json.dumps(counts)}" if counts else "collections: (counts unavailable)"))
    if word0 in {"model", "provider"}:
        if len(parts) < 2:
            return f"current provider: {config['provider']}{f' · model {config.get('model')}' if config.get('model') else ''}. Use /model auto|openrouter [model-id]"
        provider = parts[1].lower()
        if provider not in {"auto", "openrouter"}:
            return f"unknown provider '{parts[1]}' - use auto or openrouter"
        config["provider"] = provider
        config["model"] = parts[2] if len(parts) > 2 else ""
        state["chat_config"] = config
        write_state(state)
        return f"provider set: {provider}{f' · model {config['model']}' if config['model'] else ''}"
    if word0 in {"filter", "kind"}:
        if len(parts) < 2 or parts[1].lower() not in KNOWN_KINDS:
            return f"rag filter is kind={config['kind']}. Use /filter {'|'.join(KNOWN_KINDS)}"
        config["kind"] = parts[1].lower()
        state["chat_config"] = config
        write_state(state)
        return f"rag filter set: kind={config['kind']} (all = no kind restriction)"
    if word0 == "rag":
        if len(parts) < 2 or parts[1].lower() not in KNOWN_RAG_MODES:
            return f"rag mode is {config['rag_mode']}. Use /rag {'|'.join(KNOWN_RAG_MODES)}"
        config["rag_mode"] = parts[1].lower()
        state["chat_config"] = config
        write_state(state)
        return f"rag mode set: {config['rag_mode']}"
    if word0 == "k":
        try:
            config["k"] = max(1, min(int(parts[1]), 10))
        except (IndexError, ValueError):
            return f"k is {config['k']}. Use /k N (1-10)"
        state["chat_config"] = config
        write_state(state)
        return f"k set: {config['k']} packets per answer"
    return None


def _result_items(payload: Mapping[str, Any], max_results: int) -> list[Mapping[str, Any]]:
    return [item for item in (payload.get("results") or []) if isinstance(item, Mapping)][:max_results]


def _retrieval_sections(payload: Mapping[str, Any], max_results: int) -> list[dict[str, Any]]:
    raw_sections = payload.get("sections") if isinstance(payload.get("sections"), list) else []
    sections: list[dict[str, Any]] = []
    for raw in raw_sections:
        if not isinstance(raw, Mapping):
            continue
        items = [item for item in (raw.get("results") or []) if isinstance(item, Mapping)][:max_results]
        sections.append({**dict(raw), "results": items})
    if sections:
        return sections
    items = _result_items(payload, max_results)
    return [{"id": "palimpsest_text", "label": "Palimpsest text", "lane": "text", "results": items}] if items else []


def _source_tag(section: Mapping[str, Any], index: int) -> str:
    lane = str(section.get("lane") or "").lower()
    prefix = "M" if lane in {"media", "multimodal"} else "T"
    return f"{prefix}{index}"


HISTORY_LIMIT = 16


def room_history(state: Mapping[str, Any], room_id: str) -> list[dict[str, str]]:
    conversations = state.get("conversations") if isinstance(state.get("conversations"), Mapping) else {}
    key = conversation_key(state, room_id)
    turns = conversations.get(key) if isinstance(conversations, Mapping) else []
    if key != room_id and not turns:
        turns = conversations.get(room_id) if isinstance(conversations, Mapping) else []
    return [t for t in (turns or []) if isinstance(t, dict)][-HISTORY_LIMIT:]


def remember_turn(state: dict[str, Any], room_id: str, role: str, text: str) -> None:
    conversations = state.setdefault("conversations", {})
    key = conversation_key(state, room_id)
    turns = conversations.setdefault(key, [])
    turns.append({"role": role, "text": str(text)[:1200], "at": now_iso()})
    conversations[key] = turns[-HISTORY_LIMIT:]
    entry = _room_thread_state(state, room_id)
    active = str(entry.get("active_thread_id") or MAIN_THREAD_ID)
    thread = entry.setdefault("threads", {}).setdefault(active, {"thread_id": active, "title": active, "created_at": now_iso()})
    thread["updated_at"] = now_iso()


CASUAL_TOKENS = {
    "hi", "hey", "hello", "yo", "sup", "bro", "brother", "broski", "brethren",
    "ok", "okay", "thanks", "thank", "lol", "lmao", "haha", "hm", "hmm",
    "what", "whats", "s", "up", "good", "checking", "in",
}
RAG_HINTS = {
    "search", "find", "lookup", "look", "pull", "fetch", "show", "where", "when",
    "which", "who", "what", "why", "how", "tweet", "tweets", "x", "twitter",
    "palimpsest", "suite", "memory", "remember", "rag", "source", "sources",
    "meeting", "meetings", "gmail", "email", "mail", "finance", "finances",
    "annotation", "model", "models", "wallet", "thread", "threads", "chat",
    "history", "proof", "screenshot", "media", "notes", "agent", "agents",
    "whis", "matrix", "bot", "bots", "father", "packet", "packets",
}
PERSONAL_CONTEXT_HINTS = {"i", "me", "my", "mine", "we", "our", "us", "pratik"}


def _word_tokens(text: str) -> list[str]:
    normalized = "".join(ch.lower() if ch.isalnum() else " " for ch in str(text or ""))
    return [token for token in normalized.split() if token]


def should_use_rag(query: str, *, mode: str = DEFAULT_RAG_MODE) -> bool:
    """Cheap default: skip retrieval for pure chat, use it for memory/search asks."""
    if mode == "always":
        return True
    if mode == "off":
        return False
    text = str(query or "").strip()
    if not text:
        return False
    tokens = _word_tokens(text)
    if len(tokens) <= 4 and tokens and all(token in CASUAL_TOKENS for token in tokens):
        return False
    token_set = set(tokens)
    if token_set & RAG_HINTS:
        return True
    if "?" in text and (token_set & PERSONAL_CONTEXT_HINTS):
        return True
    if "http://" in text.lower() or "https://" in text.lower():
        return True
    return len(tokens) >= 18


def skipped_retrieval_payload(query: str, *, mode: str, reason: str = "auto_chat") -> dict[str, Any]:
    return {
        "status": "skipped",
        "access_method": "rag_skipped",
        "rag_decision": reason,
        "rag_mode": mode,
        "query": query,
        "q": query,
        "results": [],
        "sections": [],
        "error": "",
    }


def compose_answer(query: str, retrieval: Mapping[str, Any], *, max_results: int = DEFAULT_REPLY_LIMIT,
                   llm_prefer: str = "auto", llm_model: str = "",
                   history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """LLM answer grounded in retrieved packets + conversation memory."""
    sections = _retrieval_sections(retrieval, max_results)
    items = [item for section in sections for item in (section.get("results") or []) if isinstance(item, Mapping)]
    context_blocks = []
    for section in sections:
        section_lines = [str(section.get("label") or section.get("id") or "Sources")]
        for index, item in enumerate(section.get("results") or [], start=1):
            if not isinstance(item, Mapping):
                continue
            tag = _source_tag(section, index)
            title = str(item.get("title") or item.get("packet_id") or "packet")
            snippet = str(item.get("summary") or item.get("snippet") or "").strip()[:700]
            source = str(item.get("source_url") or item.get("source_record_id") or item.get("media_path") or "")
            section_lines.append(f"[{tag}] {title} ({source})\n{snippet}")
        if len(section_lines) > 1:
            context_blocks.append("\n".join(section_lines))
    system = (
        "You are Whis, Pratik's personal Suite agent chatting on Matrix. Reply like a sharp "
        "colleague: direct, helpful, brief by default (1-4 sentences unless asked for depth). "
        "You DO have conversation memory - it is in the transcript below; use it naturally. "
        "When source context is provided, ground your answer in it and cite tags like [T1] or [M1] where useful. "
        "NEVER mention packets, retrieval, quotas, or missing context in your answer - "
        "source provenance is appended automatically in the message footer. Never invent sources."
    )
    transcript = "\n".join(f"{'Pratik' if t.get('role') == 'user' else 'Whis'}: {t.get('text')}" for t in (history or []))
    parts = []
    if transcript:
        parts.append(f"Conversation so far:\n{transcript}")
    if context_blocks:
        parts.append("Source context:\n" + "\n\n".join(context_blocks))
    parts.append(f"Pratik's new message:\n{query}")
    llm = llm_chat.chat_answer("\n\n".join(parts), system=system, prefer=llm_prefer, model_override=llm_model)
    return {"llm": llm, "items": items, "sections": sections}


def matrix_reply_bodies(
    query: str,
    retrieval: Mapping[str, Any],
    composed: Mapping[str, Any],
    *,
    reply_name: str = DEFAULT_REPLY_NAME,
) -> tuple[str, str]:
    """(plain_body, html_body): the answer, then a tight provenance footer."""
    import html as html_mod

    llm = composed.get("llm") if isinstance(composed.get("llm"), Mapping) else {}
    sections = composed.get("sections") if isinstance(composed.get("sections"), list) else []
    items = [item for section in sections for item in (section.get("results") or []) if isinstance(item, Mapping)]
    answer = str(llm.get("text") or "").strip()
    if not llm.get("ok"):
        chain = "; ".join(f"{c.get('provider')}: {c.get('error')}" for c in (llm.get("chain") or []))
        answer = f"(no model reachable - {chain or 'no providers configured'})"

    retrieval_err = str(retrieval.get("error") or "")
    if "OpenRouter key" in retrieval_err:
        retrieval_err = "Suite OpenRouter key missing"
    rag_note = ""
    if items:
        rag_note = f"rag: sqlite-vec · {len(items)} source hit(s)"
    elif retrieval_err:
        rag_note = f"rag: unavailable ({retrieval_err[:80]})"
    provider_note = (
        f"model: {llm.get('model')} · provider: {llm.get('provider')}"
        + (" (fallback)" if llm.get("fallback_used") and llm.get("ok") else "")
        + f" · key: {str(llm.get('key_source') or '').split(':', 1)[0] or '-'} · {llm.get('latency_ms')}ms"
        if llm.get("ok") else "model: none"
    )

    plain_lines = [answer, "", "----------", f"{reply_name} · {provider_note}"]
    if rag_note:
        plain_lines.append(rag_note)
    html_sources = []
    if items:
        plain_lines.append("Sources used")
    for section in sections:
        if not isinstance(section, Mapping):
            continue
        section_items = [item for item in (section.get("results") or []) if isinstance(item, Mapping)]
        if not section_items:
            continue
        label = str(section.get("label") or section.get("id") or "Sources")
        plain_lines.append(label)
        html_section = [f"<b>{html_mod.escape(label)}</b>"]
        for index, item in enumerate(section_items, start=1):
            tag = _source_tag(section, index)
            title_text = str(item.get("title") or item.get("packet_id") or "packet")
            title = html_mod.escape(title_text)[:120]
            url = str(item.get("source_url") or "")
            media_path = str(item.get("media_path") or "")
            score = float(item.get("score") or 0.0)
            locator = url or media_path or str(item.get("source_record_id") or "")
            media_kind = str(item.get("media_kind") or item.get("embedding_type") or "")
            extra = f" · {media_kind}" if media_kind and str(section.get("lane") or "") == "multimodal" else ""
            plain_lines.append(f"[{tag}] {title_text[:90]}{extra} · {locator} · {score:.2f}")
            link = f'<a href="{html_mod.escape(url)}">{title}</a>' if url.startswith("http") else title
            html_section.append(f"[{tag}] {link}{html_mod.escape(extra)} <code>{score:.2f}</code>")
        html_sources.extend(html_section)
    html_body = (
        f"<p>{html_mod.escape(answer).replace(chr(10), '<br/>')}</p><hr/>"
        f"<p><sub><b>{html_mod.escape(reply_name)}</b> · {html_mod.escape(provider_note)}"
        + (f"<br/>{html_mod.escape(rag_note)}" if rag_note else "")
        + ("<br/>" + "<br/>".join(html_sources) if html_sources else "")
        + "</sub></p>"
    )
    return "\n".join(plain_lines)[:3500], html_body[:6000]


def build_reply_for_event(
    event: Mapping[str, Any],
    *,
    k: int = DEFAULT_REPLY_LIMIT,
    kind: str = DEFAULT_RAG_KIND,
    offline: bool = False,
    triggers: tuple[str, ...] = DEFAULT_TRIGGERS,
    allow_plain: bool = False,
    address_keywords: tuple[str, ...] = DEFAULT_ADDRESS_KEYWORDS,
    reply_name: str = DEFAULT_REPLY_NAME,
    search_func: SearchFunc = search_palimpsest_sections,
    llm_prefer: str = "auto",
    llm_model: str = "",
    history: list[dict[str, str]] | None = None,
    rag_mode: str = DEFAULT_RAG_MODE,
    thread_id: str = MAIN_THREAD_ID,
    conversation_id: str = "",
    trigger_event_ids: list[str] | None = None,
    coalesced_message_count: int = 1,
) -> dict[str, Any] | None:
    body = matrix_message_body(event)
    query = extract_rag_query(body, triggers, allow_plain=allow_plain, address_keywords=address_keywords)
    if not query:
        return None
    mode = rag_mode if rag_mode in KNOWN_RAG_MODES else DEFAULT_RAG_MODE
    rag_used = should_use_rag(query, mode=mode)
    if rag_used:
        try:
            payload = search_func(query, k=k, kind=kind, offline=offline)
        except TypeError:
            payload = search_func(query, k=k, offline=offline)
    else:
        payload = skipped_retrieval_payload(query, mode=mode)
    composed = compose_answer(query, payload, max_results=k, llm_prefer=llm_prefer, llm_model=llm_model, history=history)
    plain_body, html_body = matrix_reply_bodies(query, payload, composed, reply_name=reply_name)
    llm = composed.get("llm") or {}
    room_id = str(event.get("room_id") or "")
    return {
        "event_id": str(event.get("event_id") or ""),
        "room_id": room_id,
        "conversation_id": conversation_id or conversation_key_for_thread(room_id, thread_id),
        "thread_id": thread_id,
        "trigger_event_ids": trigger_event_ids or [str(event.get("event_id") or "")],
        "coalesced_message_count": max(1, int(coalesced_message_count or 1)),
        "query": query,
        "kind": kind,
        "rag_mode": mode,
        "rag_used": rag_used,
        "retrieval": payload,
        "llm": {key: llm.get(key) for key in ("ok", "provider", "model", "key_source", "latency_ms", "fallback_used", "chain")},
        "reply_body": plain_body,
        "reply_html": html_body,
    }


def _stable_txn_id(*parts: str) -> str:
    seed = "\n".join(str(part or "") for part in parts)
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]
    return f"palimpsest-rag-{digest}"


def send_room_message(
    homeserver: str,
    token: str,
    room_id: str,
    body: str,
    html_body: str = "",
    *,
    txn_key: str = "",
) -> dict[str, Any]:
    room_part = urllib.parse.quote(room_id, safe="")
    txn_id = urllib.parse.quote(_stable_txn_id(room_id, txn_key) if txn_key else f"palimpsest-rag-{int(time.time() * 1000)}", safe="")
    # m.text (not m.notice): Whis is a real conversation partner from its own
    # account now, and notices render greyed-out in most clients.
    payload: dict[str, Any] = {"msgtype": "m.text", "body": body, BOT_REPLY_MARKER: True}
    if html_body:
        payload["format"] = "org.matrix.custom.html"
        payload["formatted_body"] = html_body
    return matrix_collect.request_json(
        "PUT",
        f"{homeserver}/_matrix/client/v3/rooms/{room_part}/send/m.room.message/{txn_id}",
        token=token,
        payload=payload,
        timeout=20,
    )


def _sync_payload(homeserver: str, token: str, since: str, *, limit: int) -> dict[str, Any]:
    params = {
        "timeout": "0",
        "filter": json.dumps({"room": {"timeline": {"limit": limit}}}, separators=(",", ":")),
    }
    if since:
        params["since"] = since
    url = f"{homeserver}/_matrix/client/v3/sync?{urllib.parse.urlencode(params)}"
    return matrix_collect.request_json("GET", url, token=token, timeout=60)


def _current_sync_token(homeserver: str, token: str) -> str:
    payload = _sync_payload(homeserver, token, "", limit=0)
    return str(payload.get("next_batch") or "")


def _iter_joined_events(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    joined = ((payload.get("rooms") or {}).get("join") or {}) if isinstance(payload.get("rooms"), Mapping) else {}
    for room_id, room_payload in joined.items():
        timeline = ((room_payload or {}).get("timeline") or {}).get("events") or []
        for event in timeline:
            if not isinstance(event, dict):
                continue
            event["room_id"] = str(room_id)
            rows.append(event)
    return rows


def _split_room_ids(values: list[str] | tuple[str, ...] | str | None) -> set[str]:
    if values is None:
        return set()
    if isinstance(values, str):
        candidates = [values]
    else:
        candidates = list(values)
    rooms: set[str] = set()
    for value in candidates:
        for part in str(value or "").split(","):
            room_id = part.strip()
            if room_id:
                rooms.add(room_id)
    return rooms


def _known_matrix_room_ids() -> set[str]:
    if not matrix_collect.EVENTS_INDEX.exists():
        return set()
    rooms: set[str] = set()
    try:
        lines = matrix_collect.EVENTS_INDEX.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        room_id = str(row.get("room_id") or "").strip()
        if room_id:
            rooms.add(room_id)
    return rooms


def _plain_room_ids(args: argparse.Namespace) -> set[str]:
    explicit = _split_room_ids(getattr(args, "room_id", [])) | _split_room_ids(os.environ.get("MATRIX_WHIS_RAG_ROOM_IDS"))
    if explicit:
        return explicit
    known = _known_matrix_room_ids()
    if len(known) == 1:
        return known
    return set()


def _address_keywords(args: argparse.Namespace) -> tuple[str, ...]:
    explicit = tuple(sorted(_split_room_ids(getattr(args, "address_keyword", [])) | _split_room_ids(os.environ.get("MATRIX_WHIS_RAG_ADDRESS_KEYWORDS"))))
    return explicit or DEFAULT_ADDRESS_KEYWORDS


def _room_allows_plain(event: Mapping[str, Any], args: argparse.Namespace, plain_room_ids: set[str]) -> bool:
    mode = str(getattr(args, "reply_mode", "addressed") or "addressed")
    if mode == "plain":
        return True
    if mode == "trigger":
        return False
    room_id = str(event.get("room_id") or "")
    return bool(room_id and room_id in plain_room_ids)


def prime_start_from_now(args: argparse.Namespace) -> dict[str, Any]:
    homeserver, username, password, _whis_user_id = whis_credentials(args)
    state = load_state()
    token = whis_token(homeserver, username, password, state)
    sync_token = _current_sync_token(homeserver, token)
    if not sync_token:
        raise RuntimeError("Matrix sync did not return a current token")
    state["since"] = sync_token
    state["last_start_from_now_at"] = now_iso()
    state["last_reply_count"] = 0
    state["reply_mode"] = str(getattr(args, "reply_mode", "addressed") or "addressed")
    state["plain_room_ids"] = sorted(_plain_room_ids(args))
    state["pending_replies"] = {}
    write_state(state)
    return {
        "schema_version": "suite-matrix-palimpsest-rag-bot-start-v1",
        "started_from_now": True,
        "since": sync_token,
        "reply_mode": state["reply_mode"],
        "plain_room_ids": state["plain_room_ids"],
        "at": state["last_start_from_now_at"],
    }


def prime_start_from_now_with_retry(args: argparse.Namespace, *, attempts: int = 8, delay: float = 3.0) -> dict[str, Any]:
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            result = prime_start_from_now(args)
            result["prime_attempt"] = attempt
            return result
        except Exception as error:  # noqa: BLE001 - watch startup must survive Matrix restart races
            last_error = str(error)
            print(
                json.dumps(
                    {
                        "event": "prime_retry",
                        "attempt": attempt,
                        "max_attempts": attempts,
                        "error": last_error[:240],
                        "at": now_iso(),
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            if attempt < attempts:
                time.sleep(max(0.5, delay))
    raise RuntimeError(f"Matrix start-from-now prime failed after {attempts} attempts: {last_error}")


def event_ts(event: Mapping[str, Any]) -> float:
    raw = event.get("origin_server_ts")
    try:
        value = float(raw)
        return value / 1000.0 if value > 10_000_000_000 else value
    except (TypeError, ValueError):
        return time.time()


def pending_replies(state: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    raw = state.get("pending_replies") if isinstance(state.get("pending_replies"), Mapping) else {}
    cleaned: dict[str, list[dict[str, Any]]] = {}
    for room_id, rows in raw.items():
        if not isinstance(rows, list):
            continue
        messages = [dict(row) for row in rows if isinstance(row, Mapping) and row.get("event_id")]
        if messages:
            cleaned[str(room_id)] = messages[-PENDING_LIMIT:]
    state["pending_replies"] = cleaned
    return cleaned


def coalesced_query(messages: list[Mapping[str, Any]]) -> str:
    texts = [str(msg.get("query") or msg.get("body") or "").strip() for msg in messages]
    texts = [text for text in texts if text]
    if len(texts) <= 1:
        return texts[0] if texts else ""
    return "Quick messages from Pratik:\n" + "\n".join(f"- {text}" for text in texts[-PENDING_LIMIT:])


def coalesced_event(room_id: str, messages: list[Mapping[str, Any]]) -> dict[str, Any]:
    last = messages[-1]
    return {
        "type": "m.room.message",
        "event_id": str(last.get("event_id") or ""),
        "room_id": room_id,
        "sender": str(last.get("sender") or ""),
        "origin_server_ts": last.get("origin_server_ts"),
        "content": {"msgtype": "m.text", "body": coalesced_query(messages)},
    }


def add_pending_reply(
    pending: dict[str, list[dict[str, Any]]],
    *,
    event: Mapping[str, Any],
    body: str,
    query: str,
) -> None:
    room_id = str(event.get("room_id") or "")
    if not room_id:
        return
    rows = pending.setdefault(room_id, [])
    event_id = str(event.get("event_id") or "")
    if any(str(row.get("event_id") or "") == event_id for row in rows):
        return
    rows.append(
        {
            "event_id": event_id,
            "room_id": room_id,
            "sender": str(event.get("sender") or ""),
            "body": str(body or "")[:1200],
            "query": str(query or "")[:1200],
            "origin_server_ts": event.get("origin_server_ts"),
            "queued_at": now_iso(),
        }
    )
    pending[room_id] = rows[-PENDING_LIMIT:]


def reply_once(args: argparse.Namespace) -> dict[str, Any]:
    # The managed orchestrator is the sole Whis responder. A second file-lock
    # runner would reintroduce the competing-runtime split this cutover removes.
    return _reply_once_locked(args)


def _reply_once_locked(args: argparse.Namespace) -> dict[str, Any]:
    homeserver, username, password, whis_user_id = whis_credentials(args)
    state = load_state()
    token = whis_token(homeserver, username, password, state)
    payload = _sync_payload(homeserver, token, str(state.get("since") or ""), limit=args.limit)
    next_batch = str(payload.get("next_batch") or state.get("since") or "")
    replied = set(state.get("replied_event_ids") or [])
    own_user_id = str(args.own_user_id or os.environ.get("MATRIX_BOT_USER_ID") or whis_user_id)
    plain_room_ids = _plain_room_ids(args)
    address_keywords = _address_keywords(args)
    replies: list[dict[str, Any]] = []
    config = chat_config(state)
    pending = pending_replies(state)
    debounce_seconds = max(0.0, float(getattr(args, "debounce_seconds", DEFAULT_DEBOUNCE_SECONDS) or 0.0))
    for event in _iter_joined_events(payload):
        event_id = str(event.get("event_id") or "")
        if not event_id or event_id in replied:
            continue
        if own_user_id and str(event.get("sender") or "") == own_user_id:
            continue
        body = matrix_message_body(event)
        room_id = str(event.get("room_id") or "")
        confirmation = handle_command(body, state, room_id) if body else None
        if confirmation is not None:
            config = chat_config(state)
            command_reply: dict[str, Any] = {"event_id": event_id, "room_id": str(event.get("room_id") or ""), "command": body, "reply_body": confirmation}
            if args.send:
                command_reply["send_result"] = send_room_message(
                    homeserver,
                    token,
                    str(event.get("room_id") or ""),
                    confirmation,
                    txn_key=event_id,
                )
                record_whis_agent_event(
                    source_event=event,
                    reply=command_reply,
                    row_type="whis_command",
                    send_result=command_reply.get("send_result") if isinstance(command_reply.get("send_result"), Mapping) else {},
                    reply_name=args.name,
                )
            if args.send or args.update_state:
                replied.add(event_id)
            replies.append(command_reply)
            continue
        query = extract_rag_query(
            body,
            allow_plain=_room_allows_plain(event, args, plain_room_ids),
            address_keywords=address_keywords,
        )
        if not query:
            continue
        add_pending_reply(pending, event=event, body=body, query=query)
    now_ts = time.time()
    for room_id, messages in list(pending.items()):
        clean_messages = [msg for msg in messages if isinstance(msg, Mapping) and msg.get("event_id")]
        if not clean_messages:
            pending.pop(room_id, None)
            continue
        last_ts = max(event_ts(msg) for msg in clean_messages)
        if debounce_seconds and now_ts - last_ts < debounce_seconds:
            continue
        event = coalesced_event(room_id, clean_messages)
        event_ids = [str(msg.get("event_id") or "") for msg in clean_messages if msg.get("event_id")]
        active_thread = active_thread_id(state, room_id)
        reply = build_reply_for_event(
            event,
            k=int(config["k"]),
            kind=("" if config["kind"] == "all" else str(config["kind"])),
            offline=args.offline,
            allow_plain=True,
            address_keywords=address_keywords,
            reply_name=args.name,
            llm_prefer=str(config["provider"]),
            llm_model=str(config["model"]),
            history=room_history(state, room_id),
            rag_mode=str(config["rag_mode"]),
            thread_id=active_thread,
            conversation_id=conversation_key_for_thread(room_id, active_thread),
            trigger_event_ids=event_ids,
            coalesced_message_count=len(clean_messages),
        )
        if not reply:
            pending.pop(room_id, None)
            continue
        reply["coalesced"] = len(clean_messages) > 1
        if args.send:
            send_result = send_room_message(
                homeserver,
                token,
                str(reply["room_id"]),
                str(reply["reply_body"]),
                str(reply.get("reply_html") or ""),
                txn_key="|".join(event_ids),
            )
            reply["send_result"] = send_result
            record_whis_agent_event(
                source_event=event,
                reply=reply,
                row_type="whis_reply",
                send_result=send_result,
                reply_name=args.name,
            )
        if args.send or args.update_state:
            replied.update(event_ids)
            pending.pop(room_id, None)
            room_key = str(reply["room_id"])
            remember_turn(state, room_key, "user", str(reply.get("query") or body))
            answer_only = str(reply.get("reply_body") or "").split("\n----------", 1)[0]
            remember_turn(state, room_key, "assistant", answer_only)
        replies.append(reply)
    if args.send or args.update_state:
        state["since"] = next_batch
        state["last_bot_sync_at"] = now_iso()
        state["last_reply_count"] = len(replies)
        state["reply_mode"] = str(args.reply_mode)
        state["plain_room_ids"] = sorted(plain_room_ids)
        state["address_keywords"] = list(address_keywords)
        state["debounce_seconds"] = debounce_seconds
        state["pending_replies"] = pending
        state["replied_event_ids"] = sorted(replied)[-5000:]
        write_state(state)
    return {
        "schema_version": "suite-matrix-palimpsest-rag-bot-once-v1",
        "dry_run": not args.send,
        "send_enabled": bool(args.send),
        "offline_retrieval": bool(args.offline),
        "kind": args.kind,
        "reply_name": args.name,
        "reply_mode": str(args.reply_mode),
        "plain_room_ids": sorted(plain_room_ids),
        "address_keywords": list(address_keywords),
        "debounce_seconds": debounce_seconds,
        "pending_reply_rooms": sorted(pending),
        "reply_count": len(replies),
        "next_batch_seen": next_batch,
        "state_updated": bool(args.send or args.update_state),
        "replies": replies,
    }


def render_message(args: argparse.Namespace) -> dict[str, Any]:
    event = {
        "type": "m.room.message",
        "event_id": "$local-render",
        "room_id": "!local:matrix",
        "sender": "@local:matrix",
        "content": {"msgtype": "m.text", "body": args.message},
    }
    reply = build_reply_for_event(
        event,
        k=args.k,
        kind=args.kind,
        offline=args.offline,
        allow_plain=bool(args.allow_plain),
        address_keywords=_address_keywords(args),
        reply_name=args.name,
        rag_mode=str(getattr(args, "rag_mode", DEFAULT_RAG_MODE)),
    )
    return {
        "schema_version": "suite-matrix-palimpsest-rag-render-v1",
        "matched": bool(reply),
        "reply": reply,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Matrix Palimpsest RAG bot")
    parser.add_argument("--homeserver", default="")
    parser.add_argument("--username", default="")
    parser.add_argument("--password", default="")
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="local function-level reply rendering; no Matrix IO")
    render.add_argument("--message", required=True)
    render.add_argument("-k", "--k", type=int, default=DEFAULT_REPLY_LIMIT)
    render.add_argument("--kind", default=DEFAULT_RAG_KIND)
    render.add_argument("--name", default=DEFAULT_REPLY_NAME)
    render.add_argument("--offline", action="store_true", help="use local collection keyword retrieval only")
    render.add_argument("--allow-plain", action="store_true", help="render plain text as an addressed Whis query")
    render.add_argument("--address-keyword", action="append", default=[])
    render.add_argument("--rag-mode", choices=KNOWN_RAG_MODES, default=os.environ.get("MATRIX_WHIS_RAG_MODE", DEFAULT_RAG_MODE))

    once = sub.add_parser("once", help="sync once and optionally reply; defaults to dry-run")
    once.add_argument("-k", "--k", type=int, default=DEFAULT_REPLY_LIMIT)
    once.add_argument("--kind", default=DEFAULT_RAG_KIND)
    once.add_argument("--name", default=DEFAULT_REPLY_NAME)
    once.add_argument("--limit", type=int, default=20)
    once.add_argument("--offline", action="store_true")
    once.add_argument("--send", action="store_true", help="actually send Matrix notice replies")
    once.add_argument("--update-state", action="store_true", help="advance bot state even in dry-run")
    once.add_argument("--own-user-id", default="")
    once.add_argument("--reply-mode", choices=["trigger", "addressed", "plain"], default=os.environ.get("MATRIX_WHIS_RAG_REPLY_MODE", "plain"))
    once.add_argument("--room-id", action="append", default=[], help="room where normal m.text messages are addressed to Whis; repeatable or comma-separated")
    once.add_argument("--address-keyword", action="append", default=[])
    once.add_argument("--start-from-now", action="store_true", help="advance cursor to the current Matrix sync token before reading")
    once.add_argument("--debounce-seconds", type=float, default=float(os.environ.get("MATRIX_WHIS_RAG_DEBOUNCE_SECONDS", DEFAULT_DEBOUNCE_SECONDS)))

    args = parser.parse_args(argv)
    if args.command == "render":
        print(json.dumps(render_message(args), indent=2, sort_keys=True))
        return 0
    if args.command == "once":
        try:
            if args.start_from_now:
                print(json.dumps(prime_start_from_now(args), indent=2, sort_keys=True))
            print(json.dumps(reply_once(args), indent=2, sort_keys=True))
            return 0
        except urllib.error.URLError as error:
            print(json.dumps({"error": str(error), "send_enabled": bool(args.send)}, indent=2, sort_keys=True))
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
