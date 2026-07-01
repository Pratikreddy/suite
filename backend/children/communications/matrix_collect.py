#!/usr/bin/env python3
"""Collect Matrix/Element messages into the Suite communications source.

Flow:
  Matrix homeserver -> data/children/communications/runtime/matrix-events.jsonl
  attachments -> data/children/communications/runtime/media + data/children/media/runtime/media-index.jsonl
  targeted materialization -> palimpsest + communications/media satellites

This intentionally does not read Synapse's private database. Matrix remains the
source system; Suite receives normalized source rows and materializes from those.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import mimetypes
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
MATRIX_ENV = ROOT / "data" / "children" / "communications" / "matrix" / ".env"
COMM_ROOT = ROOT / "data" / "children" / "communications" / "runtime"
EVENTS_INDEX = COMM_ROOT / "matrix-events.jsonl"
STATE_PATH = COMM_ROOT / "matrix-collector-state.json"
ATTACHMENT_ROOT = COMM_ROOT / "media"
MEDIA_ROOT = ROOT / "data" / "children" / "media" / "runtime"
MEDIA_INDEX = MEDIA_ROOT / "media-index.jsonl"
TRANSCRIPTS_ROOT = COMM_ROOT / "transcripts"
WATCH_LOCK_PATH = COMM_ROOT / "matrix-collector.watch.lock"
WHISPER_CLI = Path("/Library/Frameworks/Python.framework/Versions/3.11/bin/whisper")
DEFAULT_HOMESERVER = "http://100.81.48.106:8008"
SOURCE_REF_ID = "source_palimpsest_matrix_element_001"
SOURCE_SYSTEM = "matrix_element"


def load_env(path: Path = MATRIX_ENV) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def request_json(method: str, url: str, *, token: str = "", payload: Any = None, timeout: int = 20) -> Any:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    return json.loads(body.decode("utf-8")) if body else {}


def request_bytes(url: str, *, token: str = "", timeout: int = 60) -> tuple[bytes, str]:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.headers.get("Content-Type", "").split(";", 1)[0]


def homeserver_url(value: str) -> str:
    return value.rstrip("/")


def login(homeserver: str, username: str, password: str) -> str:
    payload = {
        "type": "m.login.password",
        "identifier": {"type": "m.id.user", "user": username},
        "password": password,
    }
    response = request_json("POST", f"{homeserver}/_matrix/client/v3/login", payload=payload)
    token = str(response.get("access_token") or "")
    if not token:
        raise RuntimeError("Matrix login did not return an access token")
    return token


def token_for(homeserver: str, username: str, password: str, state: dict[str, Any]) -> str:
    token = str(state.get("access_token") or "")
    if token:
        return token
    token = login(homeserver, username, password)
    state["access_token"] = token
    state["access_token_created_at"] = now_iso()
    write_json(STATE_PATH, state)
    return token


def ensure_room(homeserver: str, token: str, state: dict[str, Any], room_name: str) -> str:
    rooms = state.setdefault("rooms", {})
    if isinstance(rooms, dict):
        for room_id, info in rooms.items():
            if isinstance(info, dict) and info.get("name") == room_name:
                return str(room_id)
    payload = {
        "name": room_name,
        "topic": "Suite Palimpsest private communications inbox",
        "visibility": "private",
        "preset": "private_chat",
        "creation_content": {},
        "initial_state": [
            {
                "type": "m.room.history_visibility",
                "state_key": "",
                "content": {"history_visibility": "joined"},
            }
        ],
    }
    response = request_json("POST", f"{homeserver}/_matrix/client/v3/createRoom", token=token, payload=payload)
    room_id = str(response.get("room_id") or "")
    if not room_id:
        raise RuntimeError("Matrix createRoom did not return room_id")
    rooms[room_id] = {"name": room_name, "created_at": now_iso()}
    write_json(STATE_PATH, state)
    return room_id


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def ts_iso(ms: Any) -> str:
    try:
        value = int(ms)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return datetime.fromtimestamp(value / 1000, UTC).isoformat()


def existing_event_ids() -> set[str]:
    ids: set[str] = set()
    if not EVENTS_INDEX.exists():
        return ids
    for line in EVENTS_INDEX.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        event_id = str(row.get("event_id") or row.get("id") or "")
        if event_id:
            ids.add(event_id)
    return ids


def existing_media_ids() -> set[str]:
    ids: set[str] = set()
    if not MEDIA_INDEX.exists():
        return ids
    for line in MEDIA_INDEX.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        media_id = str(row.get("id") or "")
        if media_id:
            ids.add(media_id)
    return ids


def append_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def rewrite_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows)
    path.write_text(body + ("\n" if body else ""), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def safe_suffix(name: str, mime_type: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix and len(suffix) <= 12:
        return suffix
    guessed = mimetypes.guess_extension(mime_type or "")
    return guessed or ".bin"


def media_kind(msgtype: str, mime_type: str) -> str:
    if msgtype == "m.image" or mime_type.startswith("image/"):
        return "image"
    if msgtype == "m.video" or mime_type.startswith("video/"):
        return "video"
    if msgtype == "m.audio" or mime_type.startswith("audio/"):
        return "audio"
    return "file"


def is_transcribable_message(row: dict[str, Any]) -> bool:
    msgtype = str(row.get("message_type") or "")
    if msgtype in {"m.audio", "audio", "voice", "voice_note", "m.video", "video"}:
        return True
    for item in row.get("media_items") or []:
        if isinstance(item, dict) and str(item.get("media_type") or "") in {"audio", "video"}:
            return True
    return False


def mxc_download_url(homeserver: str, mxc_url: str) -> str:
    if not mxc_url.startswith("mxc://"):
        return ""
    server_media = mxc_url.removeprefix("mxc://")
    if "/" not in server_media:
        return ""
    server, media_id = server_media.split("/", 1)
    return f"{homeserver}/_matrix/media/v3/download/{urllib.parse.quote(server)}/{urllib.parse.quote(media_id)}"


def local_mxc_path(mxc_url: str) -> Path | None:
    """Return Synapse's local media-store path for local mxc:// media."""
    if not mxc_url.startswith("mxc://"):
        return None
    server_media = mxc_url.removeprefix("mxc://")
    if "/" not in server_media:
        return None
    _server, media_id = server_media.split("/", 1)
    if len(media_id) < 4 or "/" in media_id:
        return None
    path = MATRIX_ENV.parent / "synapse-data" / "media_store" / "local_content" / media_id[:2] / media_id[2:4] / media_id[4:]
    return path if path.exists() else None


def download_attachment(
    homeserver: str,
    token: str,
    event_id: str,
    content: dict[str, Any],
    happened_at: str,
    captured_at: str,
    known_media: set[str],
) -> dict[str, Any] | None:
    mxc_url = str(content.get("url") or "")
    if not mxc_url:
        return None
    url = mxc_download_url(homeserver, mxc_url)
    if not url:
        return None
    try:
        raw, response_mime = request_bytes(url, token=token)
    except (urllib.error.HTTPError, urllib.error.URLError):
        local_path = local_mxc_path(mxc_url)
        if local_path is None:
            raise
        raw = local_path.read_bytes()
        response_mime = mimetypes.guess_type(local_path.name)[0] or ""
    sha = hashlib.sha256(raw).hexdigest()
    media_id = sha[:16]
    info = content.get("info") if isinstance(content.get("info"), dict) else {}
    mime_type = str(info.get("mimetype") or response_mime or "application/octet-stream")
    title = str(content.get("body") or event_id)
    suffix = safe_suffix(title, mime_type)
    ATTACHMENT_ROOT.mkdir(parents=True, exist_ok=True)
    stored = ATTACHMENT_ROOT / f"{media_id}{suffix}"
    if not stored.exists():
        stored.write_bytes(raw)
        try:
            stored.chmod(0o600)
        except OSError:
            pass
    entry = {
        "id": media_id,
        "title": title,
        "original_path": str(stored),
        "stored_path": str(stored),
        "media_type": media_kind(str(content.get("msgtype") or ""), mime_type),
        "mime_type": mime_type,
        "image_sha256": sha,
        "image_width": int(info.get("w") or 0),
        "image_height": int(info.get("h") or 0),
        "original_size_bytes": int(info.get("size") or len(raw)),
        "stored_size_bytes": int(stored.stat().st_size),
        "compressed": 0,
        "happened_at": happened_at,
        "captured_at": captured_at,
        "source_ref_id": SOURCE_REF_ID,
        "source_system": SOURCE_SYSTEM,
        "source_event_id": event_id,
        "mxc_url": mxc_url,
    }
    if media_id not in known_media:
        append_jsonl(MEDIA_INDEX, [entry])
        known_media.add(media_id)
    return entry


def matrix_event(homeserver: str, token: str, room_id: str, event_id: str) -> dict[str, Any]:
    room_part = urllib.parse.quote(room_id, safe="")
    event_part = urllib.parse.quote(event_id, safe="")
    return request_json("GET", f"{homeserver}/_matrix/client/v3/rooms/{room_part}/event/{event_part}", token=token, timeout=20)


def repair_missing_media(homeserver: str, token: str) -> dict[str, int]:
    """Backfill media URLs for already-collected Matrix media messages.

    Early communications rows sometimes captured an m.image/m.video/m.file event
    before the attachment was stored. Keep the source event row, fetch the raw
    Matrix event by id, and fill media_items so the Suite chat viewer can render it.
    """
    if not EVENTS_INDEX.exists():
        return {"media_repaired": 0, "media_repair_failed": 0}
    rows: list[dict[str, Any]] = []
    known_media = existing_media_ids()
    changed = False
    repaired = 0
    failed = 0
    media_types = {"m.image", "m.video", "m.audio", "m.file", "image", "video", "audio", "file"}
    for line in EVENTS_INDEX.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        msgtype = str(row.get("message_type") or "")
        if msgtype in media_types and not row.get("media_items"):
            room_id = str(row.get("room_id") or "")
            event_id = str(row.get("event_id") or row.get("id") or "")
            try:
                raw_event = matrix_event(homeserver, token, room_id, event_id)
                content = raw_event.get("content") if isinstance(raw_event.get("content"), dict) else {}
                item = download_attachment(
                    homeserver,
                    token,
                    event_id,
                    content,
                    str(row.get("happened_at") or ""),
                    now_iso(),
                    known_media,
                )
                if item and item.get("id"):
                    row["media_items"] = [item]
                    row["media_count"] = 1
                    row["has_media"] = 1
                    row["media_repaired_at"] = now_iso()
                    row.pop("media_repair_error", None)
                    repaired += 1
                    changed = True
            except Exception as exc:
                row["media_repair_error"] = str(exc)[:240]
                failed += 1
                changed = True
        rows.append(row)
    if changed:
        rewrite_jsonl(EVENTS_INDEX, rows)
    return {"media_repaired": repaired, "media_repair_failed": failed}


def transcribe_pending_events() -> dict[str, Any]:
    if not EVENTS_INDEX.exists():
        return {"transcribed": 0, "failed": 0}
    rows: list[dict[str, Any]] = []
    changed = False
    transcribed = 0
    failed = 0
    for line in EVENTS_INDEX.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("transcription_status") == "pending" and is_transcribable_message(row):
            changed = transcribe_event(row) or changed
            transcribed += 1 if row.get("transcription_status") == "complete" else 0
            failed += 1 if row.get("transcription_status") == "failed" else 0
        rows.append(row)
    if changed:
        rewrite_jsonl(EVENTS_INDEX, rows)
    return {"transcribed": transcribed, "failed": failed}


def transcribe_event(row: dict[str, Any]) -> bool:
    media = next(
        (
            item
            for item in row.get("media_items") or []
            if isinstance(item, dict) and str(item.get("media_type") or "") in {"audio", "video"}
        ),
        None,
    )
    if not media:
        row["transcription_status"] = "failed"
        row["voice_note_status"] = "failed"
        row["transcription_error"] = "no local audio/video media item"
        return True
    media_path = Path(str(media.get("stored_path") or ""))
    if not media_path.exists():
        row["transcription_status"] = "failed"
        row["voice_note_status"] = "failed"
        row["transcription_error"] = f"media missing: {media_path}"
        return True
    if not WHISPER_CLI.exists():
        row["transcription_status"] = "failed"
        row["voice_note_status"] = "failed"
        row["transcription_error"] = f"missing whisper cli: {WHISPER_CLI}"
        return True
    TRANSCRIPTS_ROOT.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(WHISPER_CLI),
        str(media_path),
        "--model",
        "base",
        "--model_dir",
        str(Path.home() / ".cache" / "whisper"),
        "--language",
        "en",
        "--output_format",
        "all",
        "--output_dir",
        str(TRANSCRIPTS_ROOT),
        "--fp16",
        "False",
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), text=True, capture_output=True, timeout=600)
    txt_path = TRANSCRIPTS_ROOT / f"{media_path.stem}.txt"
    json_path = TRANSCRIPTS_ROOT / f"{media_path.stem}.json"
    if proc.returncode != 0 or not txt_path.exists():
        row["transcription_status"] = "failed"
        row["voice_note_status"] = "failed"
        row["transcription_error"] = (proc.stderr or proc.stdout or "whisper failed")[-2000:]
        return True
    transcript = txt_path.read_text(encoding="utf-8", errors="ignore").strip()
    row["transcription_status"] = "complete"
    row["voice_note_status"] = "complete"
    row["transcript_text"] = transcript
    row["transcript_path"] = str(txt_path)
    row["transcript_json_path"] = str(json_path) if json_path.exists() else ""
    row["transcribed_at"] = now_iso()
    row.pop("transcription_error", None)
    media["transcription_status"] = "complete"
    media["transcript_path"] = row["transcript_path"]
    return True


def normalize_event(homeserver: str, token: str, room_id: str, event: dict[str, Any], known_media: set[str]) -> dict[str, Any] | None:
    event_id = str(event.get("event_id") or "")
    event_type = str(event.get("type") or "")
    if not event_id:
        return None
    happened_at = ts_iso(event.get("origin_server_ts"))
    captured_at = now_iso()
    if event_type == "m.room.encrypted":
        return {
            "id": event_id,
            "event_id": event_id,
            "room_id": room_id,
            "sender": str(event.get("sender") or ""),
            "event_type": event_type,
            "message_type": "m.room.encrypted",
            "body": "",
            "happened_at": happened_at,
            "captured_at": captured_at,
            "source_ref_id": SOURCE_REF_ID,
            "source_system": SOURCE_SYSTEM,
            "collection_status": "blocked_encrypted",
            "transcription_status": "blocked_encrypted",
            "voice_note_status": "blocked_encrypted",
            "media_count": 0,
            "media_items": [],
        }
    if event_type != "m.room.message":
        return None
    content = event.get("content") if isinstance(event.get("content"), dict) else {}
    msgtype = str(content.get("msgtype") or event_type)
    media_item = None
    if content.get("url"):
        try:
            media_item = download_attachment(homeserver, token, event_id, content, happened_at, captured_at, known_media)
        except (OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
            media_item = {"error": str(exc), "mxc_url": str(content.get("url") or "")}
    media_items = [media_item] if isinstance(media_item, dict) and media_item.get("id") else []
    is_voice = msgtype in {"m.audio", "audio", "voice", "voice_note"}
    is_transcribable = is_voice or msgtype in {"m.video", "video"}
    return {
        "id": event_id,
        "event_id": event_id,
        "room_id": room_id,
        "sender": str(event.get("sender") or ""),
        "event_type": event_type,
        "message_type": msgtype,
        "body": str(content.get("body") or ""),
        "formatted_body": str(content.get("formatted_body") or ""),
        "body_format": str(content.get("format") or "plain"),
        "happened_at": happened_at,
        "origin_server_ts": event.get("origin_server_ts"),
        "captured_at": captured_at,
        "source_ref_id": SOURCE_REF_ID,
        "source_system": SOURCE_SYSTEM,
        "source_tool": "matrix_element",
        "collection_status": "collected",
        "media_count": len(media_items),
        "media_items": media_items,
        "transcription_status": "pending" if is_transcribable else "not_applicable",
        "voice_note_status": "pending" if is_voice else "not_applicable",
    }


def sync_once(homeserver: str, token: str, *, ensure_room_name: str = "", limit: int = 50) -> dict[str, Any]:
    COMM_ROOT.mkdir(parents=True, exist_ok=True)
    state = load_json(STATE_PATH, {})
    if ensure_room_name:
        ensure_room(homeserver, token, state, ensure_room_name)
    params = {
        "timeout": "0",
        "filter": json.dumps({"room": {"timeline": {"limit": limit}}}, separators=(",", ":")),
    }
    if state.get("since"):
        params["since"] = str(state["since"])
    url = f"{homeserver}/_matrix/client/v3/sync?{urllib.parse.urlencode(params)}"
    payload = request_json("GET", url, token=token, timeout=60)
    known_events = existing_event_ids()
    known_media = existing_media_ids()
    rows: list[dict[str, Any]] = []
    joined = ((payload.get("rooms") or {}).get("join") or {})
    for room_id, room_payload in joined.items():
        timeline = (room_payload.get("timeline") or {}).get("events") or []
        for event in timeline:
            if not isinstance(event, dict):
                continue
            event_id = str(event.get("event_id") or "")
            if not event_id or event_id in known_events:
                continue
            row = normalize_event(homeserver, token, str(room_id), event, known_media)
            if row:
                rows.append(row)
                known_events.add(event_id)
    append_jsonl(EVENTS_INDEX, rows)
    state["since"] = str(payload.get("next_batch") or state.get("since") or "")
    state["last_sync_at"] = now_iso()
    state["last_collected"] = len(rows)
    write_json(STATE_PATH, state)
    return {"collected": len(rows), "since": state["since"], "events_index": str(EVENTS_INDEX)}


def materialize() -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "runtime" / "services"))
    from backend.sync import manager as suite_data_sync

    return {
        "materialized": True,
        "sync": {
            "media": suite_data_sync.sync_table("media", dry_run=False),
            "communications": suite_data_sync.sync_table("communications", dry_run=False),
        },
    }


def credentials(args: argparse.Namespace) -> tuple[str, str, str]:
    env = load_env()
    homeserver = homeserver_url(args.homeserver or os.environ.get("MATRIX_HOMESERVER") or DEFAULT_HOMESERVER)
    username = args.username or os.environ.get("MATRIX_USERNAME") or "pratik"
    password = args.password or os.environ.get("MATRIX_PASSWORD") or env.get("ADMIN_PASSWORD") or ""
    if not password:
        raise RuntimeError("Matrix password missing; set MATRIX_PASSWORD or keep ADMIN_PASSWORD in data/children/communications/matrix/.env")
    return homeserver, username, password


def run_once(args: argparse.Namespace) -> dict[str, Any]:
    homeserver, username, password = credentials(args)
    state = load_json(STATE_PATH, {})
    token = token_for(homeserver, username, password, state)
    try:
        result = sync_once(homeserver, token, ensure_room_name=args.ensure_room or "", limit=args.limit)
    except urllib.error.HTTPError as exc:
        if exc.code not in {401, 403}:
            raise
        state.pop("access_token", None)
        token = token_for(homeserver, username, password, state)
        result = sync_once(homeserver, token, ensure_room_name=args.ensure_room or "", limit=args.limit)
    result.update(repair_missing_media(homeserver, token))
    if args.transcribe:
        result.update(transcribe_pending_events())
    if args.materialize:
        result.update(materialize())
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["once", "watch", "ensure-room"], nargs="?", default="once")
    parser.add_argument("--homeserver", default="")
    parser.add_argument("--username", default="")
    parser.add_argument("--password", default="")
    parser.add_argument("--ensure-room", default="")
    parser.add_argument("--interval", type=float, default=10.0)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--materialize", action="store_true")
    parser.add_argument("--transcribe", action="store_true")
    args = parser.parse_args()
    if args.command == "ensure-room" and not args.ensure_room:
        args.ensure_room = "Palimpsest Inbox"
    if args.command == "ensure-room":
        homeserver, username, password = credentials(args)
        state = load_json(STATE_PATH, {})
        token = token_for(homeserver, username, password, state)
        room_id = ensure_room(homeserver, token, state, args.ensure_room)
        print(json.dumps({"room_id": room_id, "room_name": args.ensure_room}, indent=2))
        return 0
    if args.command == "watch":
        COMM_ROOT.mkdir(parents=True, exist_ok=True)
        with WATCH_LOCK_PATH.open("w", encoding="utf-8") as lock_fh:
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(
                    json.dumps(
                        {
                            "error": "matrix collector watch already running",
                            "lock": str(WATCH_LOCK_PATH),
                            "at": now_iso(),
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
                return 75
            lock_fh.write(f"{os.getpid()}\n")
            lock_fh.flush()
            while True:
                try:
                    print(json.dumps(run_once(args), sort_keys=True), flush=True)
                except Exception as exc:
                    print(json.dumps({"error": str(exc), "at": now_iso()}, sort_keys=True), flush=True)
                time.sleep(max(args.interval, 1.0))
    print(json.dumps(run_once(args), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
