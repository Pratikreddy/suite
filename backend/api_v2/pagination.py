"""Opaque, versioned, tamper-evident-by-validation cursor shapes."""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime
from uuid import UUID


_CURSOR_RE = re.compile(r"^[A-Za-z0-9_-]{16,512}$")


def encode_cursor(namespace: str, occurred_at: datetime, row_id: UUID | str) -> str:
    payload = json.dumps(
        {
            "v": 1,
            "n": namespace,
            "t": occurred_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "id": str(UUID(str(row_id))),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_cursor(value: str, *, namespace: str) -> tuple[datetime, UUID]:
    text = str(value or "").strip()
    if not _CURSOR_RE.fullmatch(text):
        raise ValueError("cursor is malformed")
    try:
        payload = json.loads(
            base64.urlsafe_b64decode(text + ("=" * (-len(text) % 4))).decode("utf-8")
        )
        if set(payload) != {"v", "n", "t", "id"} or payload["v"] != 1:
            raise ValueError
        if payload["n"] != namespace:
            raise ValueError
        occurred_at = datetime.fromisoformat(str(payload["t"]).replace("Z", "+00:00"))
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            raise ValueError
        row_id = UUID(str(payload["id"]))
    except (UnicodeDecodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("cursor is malformed") from exc
    return occurred_at.astimezone(UTC), row_id
