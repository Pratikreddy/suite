from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse


STATUS_ID_PATTERN = re.compile(r"/status/(\d+)")
NSFW_TERMS = {
    "nsfw",
    "porn",
    "porno",
    "xxx",
    "nude",
    "nudity",
    "explicit",
    "onlyfans",
    "fetish",
    "sex",
    "sexual",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def json_dumps(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return payload.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def canonical_status_url(url: str) -> str:
    parsed = urlparse(url)
    match = STATUS_ID_PATTERN.search(parsed.path)
    if not match:
        return url.strip()
    parts = [part for part in parsed.path.split("/") if part]
    handle = parts[0] if parts else "unknown"
    return f"https://x.com/{handle}/status/{match.group(1)}"


def status_id(url: str) -> str | None:
    match = STATUS_ID_PATTERN.search(url)
    return match.group(1) if match else None


def clean_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    lines = []
    for raw_line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def classify_content_tags(value: Any) -> dict[str, Any]:
    text = clean_text(value).lower()
    matches = sorted(term for term in NSFW_TERMS if re.search(rf"\b{re.escape(term)}\b", text))
    tags = ["nsfw"] if matches else []
    return {
        "tags": tags,
        "nsfw_candidate": bool(matches),
        "nsfw_reasons": [f"keyword:{term}" for term in matches],
    }


def content_hash(payload: dict[str, Any]) -> str:
    return sha256_text(json_dumps(payload))


def progress_percent(completed: int, total: int | None, status: str = "running") -> float:
    if status == "completed":
        return 100.0
    if status in {"failed", "stopped"} and (total is None or total == 0):
        return 100.0
    if not total or total <= 0:
        return 0.0
    return round(max(0.0, min(100.0, completed / total * 100.0)), 2)
