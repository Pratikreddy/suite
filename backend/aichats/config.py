"""Closed, label-only configuration for local AI Chat imports."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping


DEFAULT_SOURCE_LABEL = "local_assistant_sources"


def configured_import_sources() -> dict[str, dict[str, Any]]:
    """Resolve private paths server-side; callers expose labels only."""

    raw = os.environ.get("SUITE_AICHAT_IMPORT_SOURCES_JSON", "{}").strip() or "{}"
    try:
        configured = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("SUITE_AICHAT_IMPORT_SOURCES_JSON must be valid JSON") from exc
    if not isinstance(configured, Mapping):
        raise RuntimeError("SUITE_AICHAT_IMPORT_SOURCES_JSON must be an object")
    if not configured:
        configured = {
            DEFAULT_SOURCE_LABEL: {
                "codex_roots": ["~/.codex/sessions", "~/.codex/archived_sessions"],
                "claude_roots": ["~/.claude/projects"],
                "web_export_root": "~/Downloads",
            }
        }
    result: dict[str, dict[str, Any]] = {}
    for label, value in configured.items():
        if not isinstance(label, str) or not label or not isinstance(value, Mapping):
            raise RuntimeError("every AI Chat import source must be a named object")
        codex = tuple(_path(item) for item in value.get("codex_roots", ()))
        claude = tuple(_path(item) for item in value.get("claude_roots", ()))
        web = _path(value.get("web_export_root", "~/Downloads"))
        result[label] = {"codex_roots": codex, "claude_roots": claude, "web_export_root": web}
    return result


def _path(value: object) -> Path:
    text = str(value or "").strip()
    if not text:
        raise RuntimeError("AI Chat import paths may not be blank")
    return Path(text).expanduser().resolve()
