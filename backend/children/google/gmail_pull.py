#!/usr/bin/env python3
"""Pull Gmail messages locally for Suite cleanup/tagging analysis.

This is read-only against Gmail. It does not archive, delete, label, or send.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.google.oauth_inventory import refresh_if_needed

OUT_DIR = ROOT / "data" / "children" / "google" / "runtime" / "gmail"
IDS_PATH = OUT_DIR / "gmail-message-ids.jsonl.gz"
MESSAGES_PATH = OUT_DIR / "gmail-messages.jsonl.gz"
STATE_PATH = OUT_DIR / "gmail-pull-state.json"

METADATA_HEADERS = [
    "From",
    "To",
    "Cc",
    "Bcc",
    "Reply-To",
    "Subject",
    "Date",
    "Message-ID",
    "List-ID",
    "List-Unsubscribe",
    "Precedence",
]


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def api_get(token: dict[str, Any], url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token['access_token']}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    os.chmod(path, 0o600)


def append_jsonl_gz(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "at", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    os.chmod(path, 0o600)


def read_done_ids() -> set[str]:
    if not MESSAGES_PATH.exists():
        return set()
    done: set[str] = set()
    try:
        with gzip.open(MESSAGES_PATH, "rt", encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                msg_id = str(row.get("id") or "")
                if msg_id:
                    done.add(msg_id)
    except EOFError:
        return done
    return done


def pull_ids(*, include_spam_trash: bool = False, max_pages: int = 0) -> dict[str, Any]:
    token = refresh_if_needed()
    page_token = ""
    pages = 0
    total_ids = 0
    IDS_PATH.unlink(missing_ok=True)
    while True:
        params = {"maxResults": "500", "includeSpamTrash": str(include_spam_trash).lower()}
        if page_token:
            params["pageToken"] = page_token
        url = "https://gmail.googleapis.com/gmail/v1/users/me/messages?" + urllib.parse.urlencode(params)
        data = api_get(token, url)
        rows = []
        for item in data.get("messages", []) or []:
            rows.append({"id": item.get("id"), "threadId": item.get("threadId")})
        append_jsonl_gz(IDS_PATH, rows)
        total_ids += len(rows)
        pages += 1
        page_token = str(data.get("nextPageToken") or "")
        write_json(
            STATE_PATH,
            {
                "stage": "ids",
                "updated_at": now_iso(),
                "pages": pages,
                "ids": total_ids,
                "has_next_page": bool(page_token),
                "include_spam_trash": include_spam_trash,
            },
        )
        if not page_token or (max_pages and pages >= max_pages):
            break
    return {"pages": pages, "ids": total_ids, "complete": not bool(page_token)}


def iter_ids() -> list[str]:
    ids: list[str] = []
    with gzip.open(IDS_PATH, "rt", encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            msg_id = str(row.get("id") or "")
            if msg_id:
                ids.append(msg_id)
    return ids


def header_map(payload: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in payload.get("headers", []) or []:
        name = str(item.get("name") or "")
        if name:
            out[name.lower()] = str(item.get("value") or "")
    return out


def body_text_from_part(part: dict[str, Any], *, limit: int = 20000) -> str:
    mime = str(part.get("mimeType") or "")
    body = part.get("body") or {}
    data = body.get("data")
    text = ""
    if data and mime in {"text/plain", "text/html"}:
        try:
            text = base64.urlsafe_b64decode(str(data).encode("utf-8")).decode("utf-8", errors="replace")
        except Exception:
            text = ""
    if text:
        return text[:limit]
    chunks = []
    for child in part.get("parts", []) or []:
        child_text = body_text_from_part(child, limit=limit)
        if child_text:
            chunks.append(child_text)
        if sum(len(chunk) for chunk in chunks) >= limit:
            break
    return "\n".join(chunks)[:limit]


def compact_message(raw: dict[str, Any], *, include_body_text: bool) -> dict[str, Any]:
    payload = raw.get("payload") or {}
    headers = header_map(payload)
    attachments = []
    stack = [payload]
    while stack:
        part = stack.pop()
        filename = str(part.get("filename") or "")
        body = part.get("body") or {}
        if filename or body.get("attachmentId"):
            attachments.append(
                {
                    "filename": filename,
                    "mimeType": part.get("mimeType") or "",
                    "size": body.get("size") or 0,
                    "attachmentId_present": bool(body.get("attachmentId")),
                }
            )
        stack.extend(part.get("parts", []) or [])
    row = {
        "schema": "suite_google_gmail_message_v1",
        "id": raw.get("id"),
        "threadId": raw.get("threadId"),
        "labelIds": raw.get("labelIds") or [],
        "snippet": raw.get("snippet") or "",
        "historyId": raw.get("historyId") or "",
        "internalDate": raw.get("internalDate") or "",
        "sizeEstimate": raw.get("sizeEstimate") or 0,
        "headers": {name: headers.get(name.lower(), "") for name in METADATA_HEADERS},
        "attachment_count": len(attachments),
        "attachments": attachments[:20],
    }
    if include_body_text:
        row["body_text_sample"] = body_text_from_part(payload)
    return row


def fetch_compact_message(token: dict[str, Any], msg_id: str, *, include_body_text: bool) -> dict[str, Any]:
    params = {
        "format": "full",
        "metadataHeaders": METADATA_HEADERS,
    }
    url = f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}?" + urllib.parse.urlencode(params, doseq=True)
    raw = api_get(token, url)
    return compact_message(raw, include_body_text=include_body_text)


def pull_messages(
    *,
    limit: int = 0,
    include_body_text: bool = True,
    workers: int = 8,
) -> dict[str, Any]:
    if not IDS_PATH.exists():
        pull_ids()
    token = refresh_if_needed()
    ids = iter_ids()
    done = read_done_ids()
    pending = [msg_id for msg_id in ids if msg_id not in done]
    if limit:
        pending = pending[:limit]
    fetched = 0
    errors = 0
    MESSAGES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(MESSAGES_PATH, "at", encoding="utf-8") as message_fh:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
            futures = {
                executor.submit(fetch_compact_message, token, msg_id, include_body_text=include_body_text): msg_id
                for msg_id in pending
            }
            for future in as_completed(futures):
                msg_id = futures[future]
                try:
                    row = future.result()
                    message_fh.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
                    fetched += 1
                except Exception as exc:
                    append_jsonl_gz(OUT_DIR / "gmail-message-errors.jsonl.gz", [{"id": msg_id, "error": str(exc), "at": now_iso()}])
                    errors += 1
                if (fetched + errors) % 100 == 0:
                    message_fh.flush()
                    write_json(
                        STATE_PATH,
                        {
                            "stage": "messages",
                            "updated_at": now_iso(),
                            "ids_total": len(ids),
                            "done_before_run": len(done),
                            "fetched_this_run": fetched,
                            "errors_this_run": errors,
                            "remaining_estimate": max(0, len(ids) - len(done) - fetched),
                            "messages_path": str(MESSAGES_PATH.relative_to(ROOT)),
                            "workers": workers,
                        },
                    )
    os.chmod(MESSAGES_PATH, 0o600)
    write_json(
        STATE_PATH,
        {
            "stage": "messages",
            "updated_at": now_iso(),
            "ids_total": len(ids),
            "done_after_run": len(done) + fetched,
            "fetched_this_run": fetched,
            "errors_this_run": errors,
            "remaining_estimate": max(0, len(ids) - len(done) - fetched),
            "messages_path": str(MESSAGES_PATH.relative_to(ROOT)),
        },
    )
    return {"ids_total": len(ids), "done_after_run": len(done) + fetched, "fetched_this_run": fetched, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    ids_p = sub.add_parser("ids")
    ids_p.add_argument("--include-spam-trash", action="store_true")
    ids_p.add_argument("--max-pages", type=int, default=0)
    msg_p = sub.add_parser("messages")
    msg_p.add_argument("--limit", type=int, default=0)
    msg_p.add_argument("--no-body-text", action="store_true")
    msg_p.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.command == "ids":
        print(json.dumps(pull_ids(include_spam_trash=args.include_spam_trash, max_pages=args.max_pages), indent=2, sort_keys=True))
    elif args.command == "messages":
        print(json.dumps(pull_messages(limit=args.limit, include_body_text=not args.no_body_text, workers=args.workers), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
