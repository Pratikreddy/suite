"""Recursive secret and local-path redaction at the HTTP boundary."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import UUID


_SECRET_KEY = re.compile(
    r"(?:password|passwd|secret|api[_-]?key|provider[_-]?key|authorization|cookie|session[_-]?token|access[_-]?token|refresh[_-]?token|private[_-]?key)",
    re.IGNORECASE,
)
_SECRET_VALUE = re.compile(
    r"(?:\bBearer\s+[A-Za-z0-9._~+/=-]{12,}|\b(?:sk|ghp|github_pat|AIza)[-_A-Za-z0-9]{12,})",
    re.IGNORECASE,
)
_LOCAL_PATH = re.compile(
    r"(?:^|[\s\"'(=])(?:file:|~[/\\]|/(?:Users|home|private|tmp|var|opt|etc)(?:/|\\)|[A-Za-z]:[/\\])",
    re.IGNORECASE,
)


def has_absolute_local_path(value: str) -> bool:
    return bool(_LOCAL_PATH.search(value))


def reject_absolute_paths(value: Any, *, location: str = "body") -> None:
    if isinstance(value, str):
        if has_absolute_local_path(value):
            raise ValueError(f"{location} contains an absolute/local filesystem path")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            reject_absolute_paths(item, location=f"{location}.{key}")
        return
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        for index, item in enumerate(value):
            reject_absolute_paths(item, location=f"{location}[{index}]")


def redact(value: Any, *, key: str = "") -> Any:
    if key and _SECRET_KEY.search(key):
        return "[REDACTED]"
    if isinstance(value, Mapping):
        return {str(name): redact(item, key=str(name)) for name, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [redact(item) for item in value]
    if isinstance(value, (UUID, datetime, date, Decimal, Path)):
        value = str(value)
    if isinstance(value, str):
        if _SECRET_VALUE.search(value):
            return "[REDACTED]"
        if has_absolute_local_path(value):
            return "[REDACTED_LOCAL_PATH]"
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
