#!/usr/bin/env python3
"""Matrix bot wrapper for Palimpsest RAG replies.

This bot is intentionally separate from the Matrix collector. The collector
owns source ingestion and materialization; this file only reads Matrix messages,
retrieves Palimpsest context, and optionally sends a Matrix notice reply.
Actual sends require `--send`.
"""
from __future__ import annotations

import argparse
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
from backend.father.palimpsest_rag_access import search_palimpsest  # noqa: E402


STATE_PATH = matrix_collect.COMM_ROOT / "matrix-rag-bot-state.json"
WHIS_SECRET_PATH = ROOT / "runtime" / "secrets" / "matrix-whis.json"
DEFAULT_TRIGGERS = ("!whis", "whis:", "!palimpsest", "!rag", "palimpsest:", "rag:")
DEFAULT_ADDRESS_KEYWORDS = ("whis", "rag", "palimpsest")
DEFAULT_REPLY_LIMIT = 4
DEFAULT_RAG_KIND = "tweet"
DEFAULT_REPLY_NAME = "Whis"
BOT_REPLY_MARKER = "suite.whis_rag_reply"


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


CHAT_CONFIG_DEFAULTS = {"provider": "auto", "model": "", "kind": DEFAULT_RAG_KIND, "k": DEFAULT_REPLY_LIMIT}
KNOWN_KINDS = ("tweet", "meeting", "email", "chat", "media", "all")


def chat_config(state: Mapping[str, Any]) -> dict[str, Any]:
    saved = state.get("chat_config") if isinstance(state.get("chat_config"), Mapping) else {}
    return {**CHAT_CONFIG_DEFAULTS, **{k: saved[k] for k in CHAT_CONFIG_DEFAULTS if k in saved}}


def handle_command(body: str, state: dict[str, Any]) -> str | None:
    """In-chat config: returns a confirmation body if the message was a command.

    /model auto|gemini|openrouter [model-id]   pin provider (+optional model)
    /filter tweet|meeting|email|chat|media|all what RAG searches
    /k N                                       packets per answer
    /status                                    current config + collection counts
    /help                                      this list
    Also accepts !model, model:, etc.
    """
    stripped = str(body or "").strip()
    lowered = stripped.lower()
    word0 = lowered.split()[0].lstrip("/!").rstrip(":") if lowered.split() else ""
    if word0 not in {"model", "provider", "filter", "kind", "k", "status", "help", "config"}:
        return None
    parts = stripped.split()
    config = chat_config(state)
    if word0 == "help":
        return ("Whis commands:\n"
                "/model auto|gemini|openrouter [model-id] - pin provider (auto = gemini free key first, openrouter fallback)\n"
                "/filter tweet|meeting|email|chat|media|all - what RAG searches\n"
                "/k N - packets per answer\n"
                "/status - current config\n"
                "Anything else = normal question.")
    if word0 == "status":
        try:
            from backend.father.palimpsest_rag_access import collection_counts  # type: ignore
            counts = collection_counts()
        except Exception:  # noqa: BLE001 - status must never crash
            counts = {}
        return ("Whis config:\n"
                f"provider: {config['provider']}{f' · model: {config.get('model')}' if config.get('model') else ''} "
                f"(auto = gemini-2.5-flash free key -> openrouter {llm_chat.openrouter_model()})\n"
                f"rag filter: kind={config['kind']} · k={config['k']}\n"
                + (f"collections: {json.dumps(counts)}" if counts else "collections: (counts unavailable)"))
    if word0 in {"model", "provider"}:
        if len(parts) < 2:
            return f"current provider: {config['provider']}{f' · model {config.get('model')}' if config.get('model') else ''}. Use /model auto|gemini|openrouter [model-id]"
        provider = parts[1].lower()
        if provider not in {"auto", "gemini", "openrouter"}:
            return f"unknown provider '{parts[1]}' - use auto, gemini, or openrouter"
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


HISTORY_LIMIT = 16


def room_history(state: Mapping[str, Any], room_id: str) -> list[dict[str, str]]:
    conversations = state.get("conversations") if isinstance(state.get("conversations"), Mapping) else {}
    turns = conversations.get(room_id) if isinstance(conversations, Mapping) else []
    return [t for t in (turns or []) if isinstance(t, dict)][-HISTORY_LIMIT:]


def remember_turn(state: dict[str, Any], room_id: str, role: str, text: str) -> None:
    conversations = state.setdefault("conversations", {})
    turns = conversations.setdefault(room_id, [])
    turns.append({"role": role, "text": str(text)[:1200], "at": now_iso()})
    conversations[room_id] = turns[-HISTORY_LIMIT:]


def compose_answer(query: str, retrieval: Mapping[str, Any], *, max_results: int = DEFAULT_REPLY_LIMIT,
                   llm_prefer: str = "auto", llm_model: str = "",
                   history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """LLM answer grounded in retrieved packets + conversation memory."""
    items = _result_items(retrieval, max_results)
    context_blocks = []
    for index, item in enumerate(items, start=1):
        title = str(item.get("title") or item.get("packet_id") or "packet")
        snippet = str(item.get("summary") or item.get("snippet") or "").strip()[:700]
        source = str(item.get("source_url") or item.get("source_record_id") or "")
        context_blocks.append(f"[{index}] {title} ({source})\n{snippet}")
    system = (
        "You are Whis, Pratik's personal Suite agent chatting on Matrix. Reply like a sharp "
        "colleague: direct, helpful, brief by default (1-4 sentences unless asked for depth). "
        "You DO have conversation memory - it is in the transcript below; use it naturally. "
        "When packet context is provided, ground your answer in it and cite [1], [2]... "
        "NEVER mention packets, retrieval, quotas, or missing context in your answer - "
        "source provenance is appended automatically in the message footer. Never invent sources."
    )
    transcript = "\n".join(f"{'Pratik' if t.get('role') == 'user' else 'Whis'}: {t.get('text')}" for t in (history or []))
    parts = []
    if transcript:
        parts.append(f"Conversation so far:\n{transcript}")
    if context_blocks:
        parts.append("Packet context:\n" + "\n\n".join(context_blocks))
    parts.append(f"Pratik's new message:\n{query}")
    llm = llm_chat.chat_answer("\n\n".join(parts), system=system, prefer=llm_prefer, model_override=llm_model)
    return {"llm": llm, "items": items}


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
    items = composed.get("items") or []
    answer = str(llm.get("text") or "").strip()
    if not llm.get("ok"):
        chain = "; ".join(f"{c.get('provider')}: {c.get('error')}" for c in (llm.get("chain") or []))
        answer = f"(no model reachable - {chain or 'no providers configured'})"

    retrieval_err = str(retrieval.get("error") or "")
    rag_note = (
        f"rag: sqlite-vec · {len(items)} packet(s)"
        if items else (f"rag: unavailable ({retrieval_err[:80]})" if retrieval_err else "rag: 0 packets")
    )
    provider_note = (
        f"model: {llm.get('model')} · provider: {llm.get('provider')}"
        + (" (fallback)" if llm.get("fallback_used") and llm.get("ok") else "")
        + f" · key: {str(llm.get('key_source') or '').split(':', 1)[0] or '-'} · {llm.get('latency_ms')}ms"
        if llm.get("ok") else "model: none"
    )

    plain_lines = [answer, "", "----------", f"{reply_name} · {provider_note}", rag_note]
    html_sources = []
    for index, item in enumerate(items, start=1):
        title = html_mod.escape(str(item.get("title") or item.get("packet_id") or "packet"))[:120]
        url = str(item.get("source_url") or "")
        score = float(item.get("score") or 0.0)
        plain_lines.append(f"[{index}] {str(item.get('title') or '')[:90]} · {url} · {score:.2f}")
        link = f'<a href="{html_mod.escape(url)}">{title}</a>' if url.startswith("http") else title
        html_sources.append(f"[{index}] {link} <code>{score:.2f}</code>")
    html_body = (
        f"<p>{html_mod.escape(answer).replace(chr(10), '<br/>')}</p><hr/>"
        f"<p><sub><b>{html_mod.escape(reply_name)}</b> · {html_mod.escape(provider_note)}<br/>"
        f"{html_mod.escape(rag_note)}"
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
    search_func: SearchFunc = search_palimpsest,
    llm_prefer: str = "auto",
    llm_model: str = "",
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any] | None:
    body = matrix_message_body(event)
    query = extract_rag_query(body, triggers, allow_plain=allow_plain, address_keywords=address_keywords)
    if not query:
        return None
    try:
        payload = search_func(query, k=k, kind=kind, offline=offline)
    except TypeError:
        payload = search_func(query, k=k, offline=offline)
    composed = compose_answer(query, payload, max_results=k, llm_prefer=llm_prefer, llm_model=llm_model, history=history)
    plain_body, html_body = matrix_reply_bodies(query, payload, composed, reply_name=reply_name)
    llm = composed.get("llm") or {}
    return {
        "event_id": str(event.get("event_id") or ""),
        "room_id": str(event.get("room_id") or ""),
        "query": query,
        "kind": kind,
        "retrieval": payload,
        "llm": {key: llm.get(key) for key in ("ok", "provider", "model", "key_source", "latency_ms", "fallback_used", "chain")},
        "reply_body": plain_body,
        "reply_html": html_body,
    }


def send_room_message(homeserver: str, token: str, room_id: str, body: str, html_body: str = "") -> dict[str, Any]:
    room_part = urllib.parse.quote(room_id, safe="")
    txn_id = urllib.parse.quote(f"palimpsest-rag-{int(time.time() * 1000)}", safe="")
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
    write_state(state)
    return {
        "schema_version": "suite-matrix-palimpsest-rag-bot-start-v1",
        "started_from_now": True,
        "since": sync_token,
        "reply_mode": state["reply_mode"],
        "plain_room_ids": state["plain_room_ids"],
        "at": state["last_start_from_now_at"],
    }


def reply_once(args: argparse.Namespace) -> dict[str, Any]:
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
    for event in _iter_joined_events(payload):
        event_id = str(event.get("event_id") or "")
        if not event_id or event_id in replied:
            continue
        if own_user_id and str(event.get("sender") or "") == own_user_id:
            continue
        body = matrix_message_body(event)
        confirmation = handle_command(body, state) if body else None
        if confirmation is not None:
            config = chat_config(state)
            if args.send:
                send_room_message(homeserver, token, str(event.get("room_id") or ""), confirmation)
                replied.add(event_id)
            replies.append({"event_id": event_id, "room_id": str(event.get("room_id") or ""), "command": body, "reply_body": confirmation})
            continue
        reply = build_reply_for_event(
            event,
            k=int(config["k"]),
            kind=("" if config["kind"] == "all" else str(config["kind"])),
            offline=args.offline,
            allow_plain=_room_allows_plain(event, args, plain_room_ids),
            address_keywords=address_keywords,
            reply_name=args.name,
            llm_prefer=str(config["provider"]),
            llm_model=str(config["model"]),
            history=room_history(state, str(event.get("room_id") or "")),
        )
        if not reply:
            continue
        if args.send:
            send_result = send_room_message(homeserver, token, str(reply["room_id"]), str(reply["reply_body"]), str(reply.get("reply_html") or ""))
            reply["send_result"] = send_result
            replied.add(event_id)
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

    watch = sub.add_parser("watch", help="poll Matrix and reply; actual sends still require --send")
    watch.add_argument("-k", "--k", type=int, default=DEFAULT_REPLY_LIMIT)
    watch.add_argument("--kind", default=DEFAULT_RAG_KIND)
    watch.add_argument("--name", default=DEFAULT_REPLY_NAME)
    watch.add_argument("--limit", type=int, default=20)
    watch.add_argument("--interval", type=float, default=10.0)
    watch.add_argument("--offline", action="store_true")
    watch.add_argument("--send", action="store_true")
    watch.add_argument("--update-state", action="store_true")
    watch.add_argument("--own-user-id", default="")
    watch.add_argument("--reply-mode", choices=["trigger", "addressed", "plain"], default=os.environ.get("MATRIX_WHIS_RAG_REPLY_MODE", "plain"))
    watch.add_argument("--room-id", action="append", default=[], help="room where normal m.text messages are addressed to Whis; repeatable or comma-separated")
    watch.add_argument("--address-keyword", action="append", default=[])
    watch.add_argument("--start-from-now", action="store_true", help="advance cursor to the current Matrix sync token before watch loop")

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
    if args.start_from_now:
        print(json.dumps(prime_start_from_now(args), sort_keys=True), flush=True)
    while True:
        try:
            print(json.dumps(reply_once(args), sort_keys=True), flush=True)
        except Exception as error:  # noqa: BLE001 - watch mode should keep reporting failures
            print(json.dumps({"error": str(error), "at": now_iso(), "send_enabled": bool(args.send)}, sort_keys=True), flush=True)
        time.sleep(max(1.0, float(args.interval or 10.0)))


if __name__ == "__main__":
    raise SystemExit(main())
