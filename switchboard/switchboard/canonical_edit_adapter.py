"""Thin Switchboard adapter for P4-B06 canonical backend edits."""

from __future__ import annotations

from typing import Any, Mapping

from suite.walls.canonical_editor.backend_paths import validate_backend_edit


def validate_switchboard_backend_edit(
    candidate: Mapping[str, Any],
    approval_decision: Mapping[str, Any],
) -> dict[str, object]:
    return validate_backend_edit(candidate, approval_decision)
