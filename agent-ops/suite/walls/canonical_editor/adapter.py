"""Suite-root canonical editor adapter for Phase 1.

This module mirrors the existing Agent Ops editor boundary without depending on
absolute local paths. It validates Suite-root relative paths and text payloads
before any caller writes Phase 1 contract, wall, or projection files.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath


LEGACY_AGENT_OPS_CANONICAL_EDITOR = "agent-ops/tools/canonical_editor.py"

ALLOWED_EXACT_PATHS = frozenset(
    {
        "suite/core/contracts/approval-event.schema.json",
        "suite/core/contracts/completion-event.schema.json",
        "suite/core/contracts/source-record.schema.json",
        "suite/core/contracts/work-item.schema.json",
        "suite/projections/generated/task-list.json",
        "suite/projections/generated/task-list.md",
        "suite/projections/generated/tasks-completed.json",
        "suite/projections/generated/tasks-completed.md",
        "suite/walls/approval_ledger/ledger.py",
        "suite/walls/canonical_editor/adapter.py",
        "suite/walls/canonical_editor/backend_paths.py",
        "suite/walls/projections/task_files.py",
        "suite/walls/source_registry/registry.py",
        "suite/walls/work_ledger/ledger.py",
        "suite/walls/work_ledger/switchboard_bridge.py",
    }
)

ALLOWED_SUFFIXES = frozenset({".py", ".json", ".md"})
BLOCKED_PARTS = frozenset({".git", "node_modules", "dist", "build", "__pycache__"})
RAW_BLOCK_LABELS = ("source language", "raw", "prompt", "transcript")
SECRET_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


class CanonicalEditorError(ValueError):
    """Raised when an edit candidate is outside the canonical boundary."""


@dataclass(frozen=True)
class EditCandidate:
    path: str
    before: str
    after: str


def normalize_repo_path(path: str) -> str:
    if not path or path.startswith(("/", "~")):
        raise CanonicalEditorError("path must be Suite-root relative")
    posix = PurePosixPath(path)
    if ".." in posix.parts:
        raise CanonicalEditorError("path traversal is not allowed")
    if any(part in BLOCKED_PARTS for part in posix.parts):
        raise CanonicalEditorError("generated or dependency paths are not editable")
    normalized = posix.as_posix()
    if normalized not in ALLOWED_EXACT_PATHS:
        raise CanonicalEditorError("path is outside Phase 1 allowlist")
    suffix = PurePosixPath(normalized).suffix
    if suffix not in ALLOWED_SUFFIXES:
        raise CanonicalEditorError("unsupported canonical file suffix")
    return normalized


def contains_secret_like_value(text: str) -> bool:
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


def raw_protected_ranges(text: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    offset = 0
    in_fence = False
    start = 0
    heading = ""
    lines = text.splitlines(keepends=True)
    for line in lines:
        stripped = line.strip().lower()
        if stripped.startswith("#"):
            heading = stripped
        if line.lstrip().startswith("```"):
            if not in_fence:
                in_fence = True
                start = offset
            else:
                end = offset + len(line)
                if any(label in heading for label in RAW_BLOCK_LABELS):
                    ranges.append((start, end))
                in_fence = False
        offset += len(line)
    if in_fence and any(label in heading for label in RAW_BLOCK_LABELS):
        ranges.append((start, len(text)))
    return ranges


def _changed_ranges(before: str, after: str) -> list[tuple[int, int]]:
    if before == after:
        return []
    prefix = 0
    max_prefix = min(len(before), len(after))
    while prefix < max_prefix and before[prefix] == after[prefix]:
        prefix += 1
    before_suffix = len(before)
    after_suffix = len(after)
    while before_suffix > prefix and after_suffix > prefix and before[before_suffix - 1] == after[after_suffix - 1]:
        before_suffix -= 1
        after_suffix -= 1
    return [(prefix, before_suffix)]


def validate_edit(candidate: EditCandidate) -> str:
    path = normalize_repo_path(candidate.path)
    if contains_secret_like_value(candidate.after):
        raise CanonicalEditorError("secret-like value rejected")
    protected = raw_protected_ranges(candidate.before)
    for change_start, change_end in _changed_ranges(candidate.before, candidate.after):
        for raw_start, raw_end in protected:
            if change_start < raw_end and change_end > raw_start:
                raise CanonicalEditorError("raw protected block cannot be edited")
    return path
