"""Shared config: keys, embedding calls, document building from twit.db."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
import base64
from pathlib import Path
from typing import Any

TWIT_DB = Path("/Users/p/Desktop/suite/data/children/x/runtime/db/twit.db")
# Embedding policy (CEO 2026-07-05):
# - Suite AI usage is OpenRouter-only. Direct Gemini/Google is not used here.
# - TEXT/English layer: Qwen3-Embedding-8B via OpenRouter. It is a specialized
#   retrieval model with 32k context and 4096 dimensions, not merely the cheapest.
# - MULTIMODAL layer: Gemini Embedding 2 via OpenRouter for image/file/audio/video
#   capable embeddings. Provider name may be Google, but the control, key, wallet,
#   and ledger path are OpenRouter.
TEXT_EMBED_MODEL = "qwen/qwen3-embedding-8b"
MULTIMODAL_EMBED_MODEL = "google/gemini-embedding-2"
EMBED_MODEL = MULTIMODAL_EMBED_MODEL
OPENROUTER_EMBED_MODEL = TEXT_EMBED_MODEL
TEXT_DIM = 4096
MEDIA_DIM = 3072


def gemini_key_source() -> str:
    return "policy_disabled"


def gemini_key() -> str:
    sys.exit("Direct Gemini is disabled for Suite RAG; use OpenRouter embeddings")


def openrouter_key() -> str:
    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from backend.children._shared.annotation import _openrouter_api_key_with_source

    key, _source = _openrouter_api_key_with_source()
    if not key:
        sys.exit("Suite annotation wallet OpenRouter key missing")
    return key


def openrouter_key_source() -> str:
    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from backend.children._shared.annotation import _openrouter_api_key_with_source

    _key, source = _openrouter_api_key_with_source()
    return source or "missing"


# kept for callers that still pass a key positionally; the value is ignored by
# embed_texts/embed_image, which resolve their own keys per the policy above.
def openai_key() -> str:
    return openrouter_key()


def _openrouter_embed_inputs(model: str, inputs: list[Any], retries: int = 4) -> list[list[float]]:
    import time as _time
    key = openrouter_key()
    body = json.dumps({"model": model, "input": inputs, "encoding_format": "float"}).encode()
    request_headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for attempt in range(retries):
        request = urllib.request.Request("https://openrouter.ai/api/v1/embeddings", data=body, headers=request_headers)
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                payload = json.load(response)
            rows = sorted(payload.get("data") or [], key=lambda item: item.get("index", 0))
            vectors = [row["embedding"] for row in rows]
            if len(vectors) != len(inputs):
                raise RuntimeError(f"openrouter returned {len(vectors)} embeddings for {len(inputs)} inputs")
            return vectors
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503) and attempt < retries - 1:
                _time.sleep(6 * (attempt + 1))
                continue
            raise
    raise RuntimeError("unreachable")


def embed_texts(texts: list[str], key: str = "") -> list[list[float]]:
    """Text/English embeddings via OpenRouter. 64-per-call batches."""
    out: list[list[float]] = []
    for start in range(0, len(texts), 64):
        out.extend(_openrouter_embed_inputs(TEXT_EMBED_MODEL, [t or " " for t in texts[start : start + 64]]))
    return out


def embed_multimodal_texts(texts: list[str], key: str = "") -> list[list[float]]:
    """Text queries in the multimodal embedding space for media retrieval."""
    out: list[list[float]] = []
    for start in range(0, len(texts), 64):
        out.extend(_openrouter_embed_inputs(MULTIMODAL_EMBED_MODEL, [t or " " for t in texts[start : start + 64]]))
    return out


def embed_image(image_bytes: bytes, mime_type: str, key: str = "") -> list[float]:
    """Multimodal embedding via OpenRouter, not direct Google/Gemini."""
    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    payload = [{
        "content": [
            {"type": "image_url", "image_url": {"url": data_url}},
        ]
    }]
    return _openrouter_embed_inputs(MULTIMODAL_EMBED_MODEL, payload, retries=4)[0]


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
