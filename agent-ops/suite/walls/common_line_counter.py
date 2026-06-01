"""Deterministic repository line counting for Suite common brics."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any


EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".local-runtime",
        ".pytest_cache",
        ".ruff_cache",
        "__pycache__",
        "archive",
        "archives",
        "build",
        "coverage",
        "dist",
        "docs",
        "documentation",
        "evidence",
        "generated",
        "htmlcov",
        "media",
        "node_modules",
        "venv",
        ".venv",
        "env",
        ".env",
    }
)
CODE_SUFFIXES = frozenset(
    {
        ".c",
        ".cc",
        ".cpp",
        ".css",
        ".go",
        ".h",
        ".hpp",
        ".html",
        ".java",
        ".js",
        ".jsx",
        ".json",
        ".mjs",
        ".py",
        ".rs",
        ".sh",
        ".sql",
        ".ts",
        ".tsx",
        ".toml",
        ".yaml",
        ".yml",
    }
)
MEDIA_OR_ARCHIVE_SUFFIXES = frozenset(
    {
        ".7z",
        ".avif",
        ".db",
        ".gif",
        ".gz",
        ".heic",
        ".jpeg",
        ".jpg",
        ".mov",
        ".mp3",
        ".mp4",
        ".pdf",
        ".png",
        ".sqlite",
        ".tar",
        ".webp",
        ".zip",
    }
)


def scan_suite_code_lines(root: str | Path) -> dict[str, Any]:
    """Return deterministic Suite LOC totals plus per-file software evidence."""
    file_stats = list(iter_suite_code_file_stats(root))
    totals = count_suite_item_lines(file_stats)
    return totals | {"files": file_stats}


def count_suite_item_lines(file_stats: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Build deterministic suite/sub/subsub/bric LOC counters from supplied stats."""
    suite_items: dict[str, dict[str, Any]] = {}
    total_lines = 0
    total_files = 0
    for stat in file_stats:
        lines = _line_count(stat)
        suite_item = _field(stat, "suite_item")
        sub = _field(stat, "sub", "subsuite", default="uncategorized")
        subsub = _field(stat, "subsub", default="none")
        bric = _field(stat, "bric", "bric_id", default="unassigned")
        suite_bucket = suite_items.setdefault(suite_item, {"line_count": 0, "file_count": 0, "subs": {}})
        sub_bucket = suite_bucket["subs"].setdefault(sub, {"line_count": 0, "file_count": 0, "subsubs": {}})
        subsub_bucket = sub_bucket["subsubs"].setdefault(
            subsub,
            {"line_count": 0, "file_count": 0, "brics": {}},
        )
        bric_bucket = subsub_bucket["brics"].setdefault(bric, {"line_count": 0, "file_count": 0})
        for bucket in (suite_bucket, sub_bucket, subsub_bucket, bric_bucket):
            bucket["line_count"] += lines
            bucket["file_count"] += 1
        total_lines += lines
        total_files += 1
    return {
        "line_count": total_lines,
        "file_count": total_files,
        "suite_items": _sorted_tree(suite_items),
    }


def iter_suite_code_file_stats(root: str | Path) -> tuple[dict[str, Any], ...]:
    """Return stable per-file line stats eligible for Suite LOC accounting."""
    root_path = Path(root).resolve()
    stats: list[dict[str, Any]] = []
    for path in sorted(root_path.rglob("*"), key=lambda item: item.relative_to(root_path).as_posix()):
        if not path.is_file():
            continue
        relative = path.relative_to(root_path)
        if not is_countable_code_path(relative):
            continue
        line_count = _read_text_line_count(path)
        if line_count is None:
            continue
        stats.append(_file_stat(relative, line_count))
    return tuple(stats)


def is_countable_code_path(relative_path: str | Path) -> bool:
    """Return whether a repo-relative path is eligible for code LOC counting."""
    path = Path(relative_path)
    parts = tuple(part for part in path.parts if part)
    if not parts or any(part in EXCLUDED_DIR_NAMES for part in parts[:-1]):
        return False
    if any(part.endswith(".egg-info") for part in parts[:-1]):
        return False
    suffix = path.suffix.lower()
    return suffix in CODE_SUFFIXES and suffix not in MEDIA_OR_ARCHIVE_SUFFIXES


def _read_text_line_count(path: Path) -> int | None:
    payload = path.read_bytes()
    if b"\0" in payload:
        return None
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text:
        return 0
    return len(text.splitlines())


def _field(stat: Mapping[str, Any], *keys: str, default: str | None = None) -> str:
    for key in keys:
        value = stat.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    if default is not None:
        return default
    raise ValueError(f"{keys[0]} is required")


def _line_count(stat: Mapping[str, Any]) -> int:
    value = stat.get("line_count", stat.get("lines", stat.get("loc")))
    if value is None:
        raise ValueError("line_count is required")
    lines = int(value)
    if lines < 0:
        raise ValueError("line_count must be non-negative")
    return lines


def _sorted_tree(value: dict[str, Any]) -> dict[str, Any]:
    sorted_value: dict[str, Any] = {}
    for key in sorted(value):
        item = dict(value[key])
        if "subs" in item:
            item["subs"] = _sorted_tree(item["subs"])
        if "subsubs" in item:
            item["subsubs"] = _sorted_tree(item["subsubs"])
        if "brics" in item:
            item["brics"] = _sorted_tree(item["brics"])
        sorted_value[key] = item
    return sorted_value


def _file_stat(relative: Path, line_count: int) -> dict[str, Any]:
    parts = relative.parts
    suite_item = parts[0]
    sub, subsub, bric = _classify(parts)
    return {
        "path": relative.as_posix(),
        "suite_item": suite_item,
        "subsuite": sub,
        "subsub": subsub,
        "bric": bric,
        "line_count": line_count,
    }


def _classify(parts: tuple[str, ...]) -> tuple[str, str, str]:
    stem = Path(parts[-1]).stem
    if len(parts) >= 4 and parts[1:3] == ("suite", "walls"):
        remainder = parts[3:]
        if len(remainder) == 1:
            return stem, "none", stem
        return remainder[0], Path(remainder[-2]).stem if len(remainder) > 2 else "none", stem
    if len(parts) >= 3 and parts[1] == "suite":
        return parts[2], Path(parts[-2]).stem if len(parts) > 3 else "none", stem
    return parts[1] if len(parts) > 1 else "root", parts[2] if len(parts) > 3 else "none", stem
