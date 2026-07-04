"""Shared config: keys, embedding calls, document building from twit.db."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TWIT_DB = Path("/Users/p/Desktop/suite/data/children/x/runtime/db/twit.db")
GEMINI_SECRET = Path("/Users/p/Desktop/suite/runtime/secrets/google-gemini.json")
# Embedding policy (CEO 2026-07-05, final):
# - TEXT collection: cheapest OpenRouter text embedder. Live price check
#   2026-07-05: qwen/qwen3-embedding-4b = $0.02/M (tied cheapest, newest) ->
#   chosen. 2560d.
# - MEDIA collection: latest Gemini MULTIMODAL embedding model
#   (gemini-embedding-2, 3072d, image input verified). OpenRouter /embeddings
#   is text-only (verified live), so media embeds go through the Google
#   endpoint - the one sanctioned use of the small free key besides
#   annotation/chat fallback.
# - Benchmark planned: same image -> multimodal space vs its annotation text
#   -> text space; compare neighbors. See README "Benchmark" note.
EMBED_MODEL = "gemini-embedding-2"  # media/multimodal space
OPENROUTER_EMBED_MODEL = "qwen/qwen3-embedding-4b"  # text space
TEXT_DIM = 2560
MEDIA_DIM = 3072


def gemini_key_source() -> str:
    if os.getenv("GEMINI_API_KEY"):
        return "env:GEMINI_API_KEY"
    if GEMINI_SECRET.exists():
        return "runtime/secrets/google-gemini.json"
    return "missing"


def gemini_key() -> str:
    key = os.getenv("GEMINI_API_KEY") or ""
    if not key and GEMINI_SECRET.exists():
        key = str(json.loads(GEMINI_SECRET.read_text(encoding="utf-8")).get("api_key") or "")
    if not key:
        sys.exit("Gemini key not found (suite runtime/secrets/google-gemini.json or GEMINI_API_KEY)")
    return key


def openrouter_key() -> str:
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from backend.children._shared.llm_chat import resolve_openrouter_key

    key, _source = resolve_openrouter_key()
    if not key:
        sys.exit("OpenRouter key not found (env, suite secrets, or pratikr .env.local)")
    return key


# kept for callers that still pass a key positionally; the value is ignored by
# embed_texts/embed_image, which resolve their own keys per the policy above.
def openai_key() -> str:
    return openrouter_key()


def _openrouter_embed(texts: list[str], retries: int = 4) -> list[list[float]]:
    import time as _time
    key = openrouter_key()
    body = json.dumps({"model": OPENROUTER_EMBED_MODEL, "input": texts}).encode()
    request_headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for attempt in range(retries):
        request = urllib.request.Request("https://openrouter.ai/api/v1/embeddings", data=body, headers=request_headers)
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                payload = json.load(response)
            rows = sorted(payload.get("data") or [], key=lambda item: item.get("index", 0))
            vectors = [row["embedding"] for row in rows]
            if len(vectors) != len(texts):
                raise RuntimeError(f"openrouter returned {len(vectors)} embeddings for {len(texts)} inputs")
            return vectors
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503) and attempt < retries - 1:
                _time.sleep(6 * (attempt + 1))
                continue
            raise
    raise RuntimeError("unreachable")


def embed_texts(texts: list[str], key: str = "") -> list[list[float]]:
    """Text embeddings via OpenRouter (primary). 64-per-call batches."""
    out: list[list[float]] = []
    for start in range(0, len(texts), 64):
        out.extend(_openrouter_embed([t or " " for t in texts[start : start + 64]]))
    return out


def embed_image(image_bytes: bytes, mime_type: str, key: str = "") -> list[float]:
    """Image embedding. OpenRouter's /embeddings is text-shaped, so images go
    through the Google endpoint (fallback use of the small key, allowed by
    policy). Subject to that key's small daily quota."""
    import base64
    import time as _time
    gkey = key or gemini_key()
    body = json.dumps({"content": {"parts": [
        {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image_bytes).decode()}}
    ]}}).encode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{EMBED_MODEL}:embedContent?key={gkey}"
    for attempt in range(4):
        request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)["embedding"]["values"]
        except urllib.error.HTTPError as error:
            if error.code in (500, 503) and attempt < 3:
                _time.sleep(8 * (attempt + 1))
                continue
            raise
    raise RuntimeError("unreachable")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(TWIT_DB)
    conn.row_factory = sqlite3.Row
    return conn


def build_documents(max_replies: int = 12, max_chars: int = 6000) -> list[dict[str, Any]]:
    """One document per post: latest-version text + quote + media context + top replies."""
    with connect() as conn:
        posts = conn.execute(
            """
            SELECT p.id, p.post_url, p.status_id, p.author_handle, p.author_name,
                   p.latest_post_timestamp, pv.raw_json
            FROM posts p
            LEFT JOIN post_versions pv
              ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
            ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at)
            """
        ).fetchall()
        replies_by_post: dict[int, list[str]] = {}
        for row in conn.execute(
            """
            SELECT c.parent_post_id AS pid, c.author_handle AS handle, cv.text AS text
            FROM comments c
            LEFT JOIN comment_versions cv
              ON cv.comment_id = c.id AND cv.version_hash = c.latest_version_hash
            ORDER BY COALESCE(c.latest_timestamp, c.first_seen_at)
            """
        ):
            bucket = replies_by_post.setdefault(int(row["pid"]), [])
            if len(bucket) < max_replies and row["text"]:
                bucket.append(f"{row['handle'] or ''}: {row['text']}"[:400])

    documents: list[dict[str, Any]] = []
    for post in posts:
        try:
            raw = json.loads(post["raw_json"] or "{}")
        except json.JSONDecodeError:
            raw = {}
        parts = [
            f"Author: {post['author_name'] or ''} {post['author_handle'] or ''}".strip(),
            f"Date: {post['latest_post_timestamp'] or 'unknown'}",
            f"URL: {post['post_url']}",
            "",
            raw.get("text") or "",
        ]
        quoted = raw.get("quoted_post")
        if isinstance(quoted, dict) and quoted.get("text"):
            parts += ["", f"QUOTED ({quoted.get('author_handle') or '?'}): {quoted['text']}"]
        alts = [img.get("alt") for img in raw.get("images") or [] if isinstance(img, dict) and img.get("alt")]
        if alts:
            parts += ["", "IMAGE ALT TEXT: " + " | ".join(alts)]
        if raw.get("community_note"):
            parts += ["", f"COMMUNITY NOTE: {raw['community_note']}"]
        thread = replies_by_post.get(int(post["id"])) or []
        if thread:
            parts += ["", "TOP REPLIES:"] + [f"- {t}" for t in thread]
        text = "\n".join(parts)[:max_chars]

        images = [img.get("src") for img in raw.get("images") or [] if isinstance(img, dict) and img.get("src")]
        videos = [v.get("src") for v in raw.get("videos") or [] if isinstance(v, dict) and v.get("src")]
        documents.append({
            "doc_id": str(post["status_id"] or post["id"]),
            "post_url": post["post_url"],
            "author": f"{post['author_name'] or ''} {post['author_handle'] or ''}".strip(),
            "timestamp": post["latest_post_timestamp"],
            "text": text,
            "image_urls": images,
            "video_urls": videos,
            "reply_count": len(thread),
        })
    return documents
