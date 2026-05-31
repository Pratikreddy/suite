"""P4-B06 backend mutation boundary over the Phase 1 canonical editor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from suite.walls.approval_ledger.action_gates import ActionGateDecision
from suite.walls.canonical_editor.adapter import CanonicalEditorError, EditCandidate, validate_edit


PATH_CLASSES = {
    "work_ledger": "suite/walls/work_ledger/",
    "approval_ledger": "suite/walls/approval_ledger/",
    "canonical_editor": "suite/walls/canonical_editor/",
    "projection": "suite/projections/generated/",
    "contract": "suite/core/contracts/",
}
GENERATED_CLASSES = frozenset({"projection"})
REVIEW_REQUIRED_CLASSES = frozenset({"canonical_editor", "contract"})
GENERATED_PROJECTION_PATHS = frozenset(
    {
        "suite/projections/generated/task-list.md",
        "suite/projections/generated/tasks-completed.md",
        "suite/projections/generated/tasks-completed.json",
    }
)


@dataclass(frozen=True)
class BackendEditCandidate:
    path_class: str
    path: str
    before: str
    after: str
    work_item_id: str
    approval_ref: str
    source_refs: tuple[str, ...]
    reviewer_note: str | None = None
    generated_by: str | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "BackendEditCandidate":
        return cls(
            path_class=_text(data.get("path_class")),
            path=_text(data.get("path")),
            before=str(data.get("before", "")),
            after=str(data.get("after", "")),
            work_item_id=_text(data.get("work_item_id")),
            approval_ref=_text(data.get("approval_ref")),
            source_refs=tuple(_refs(data.get("source_refs"))),
            reviewer_note=_optional(data.get("reviewer_note")),
            generated_by=_optional(data.get("generated_by")),
        )


def validate_backend_edit(
    candidate: BackendEditCandidate | Mapping[str, Any],
    approval_decision: ActionGateDecision | Mapping[str, Any],
) -> dict[str, object]:
    try:
        item = candidate if isinstance(candidate, BackendEditCandidate) else BackendEditCandidate.from_mapping(candidate)
        decision = _decision(approval_decision)
        _required(item)
        prefix = PATH_CLASSES.get(item.path_class)
        if not prefix:
            raise CanonicalEditorError("unknown backend path_class")
        try:
            normalized = validate_edit(EditCandidate(item.path, item.before, item.after))
        except CanonicalEditorError as exc:
            if item.path_class in GENERATED_CLASSES and "outside Phase 1 allowlist" in str(exc):
                raise CanonicalEditorError("generated projection path is not allowlisted")
            raise
        if not normalized.startswith(prefix):
            raise CanonicalEditorError("path does not match backend path_class")
        if item.path_class in REVIEW_REQUIRED_CLASSES and not item.reviewer_note:
            raise CanonicalEditorError("reviewer_note required for allowlist-sensitive path")
        if item.path_class in GENERATED_CLASSES and not item.generated_by:
            raise CanonicalEditorError("generated projection writes require generated_by")
        if item.path_class in GENERATED_CLASSES and normalized not in GENERATED_PROJECTION_PATHS:
            raise CanonicalEditorError("generated projection path is not allowlisted")
        if decision.get("allowed") is not True or _text(decision.get("approval_ref")) != item.approval_ref:
            raise CanonicalEditorError("approved action gate decision required")
        request = {
            "kind": "canonical_backend_edit",
            "path": normalized,
            "path_class": item.path_class,
            "work_item_id": item.work_item_id,
            "approval_ref": item.approval_ref,
            "source_refs": list(item.source_refs),
        }
        if item.path_class in GENERATED_CLASSES:
            request["kind"] = "generated_projection"
            request["generator"] = item.generated_by
        return {"allowed": True, "blocked": False, "normalized_path": normalized, "write_request": request, "rejected_reason": ""}
    except (CanonicalEditorError, TypeError, ValueError) as exc:
        return {"allowed": False, "blocked": True, "normalized_path": "", "write_request": None, "rejected_reason": str(exc)}


def _decision(value: ActionGateDecision | Mapping[str, Any]) -> dict[str, Any]:
    if value is None:
        raise CanonicalEditorError("approved action gate decision required")
    if isinstance(value, ActionGateDecision):
        return value.to_mapping()
    if not isinstance(value, Mapping):
        raise CanonicalEditorError("approved action gate decision required")
    return dict(value)


def _required(item: BackendEditCandidate) -> None:
    missing = [name for name in ("path_class", "path", "work_item_id", "approval_ref") if not getattr(item, name)]
    if missing:
        raise CanonicalEditorError(f"backend edit missing required fields: {', '.join(missing)}")
    if not item.source_refs:
        raise CanonicalEditorError("backend edit requires source_refs")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _optional(value: Any) -> str | None:
    text = _text(value)
    return text or None


def _refs(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    items = (value,) if isinstance(value, str) else tuple(value)
    return tuple(ref for ref in (_text(item) for item in items) if ref)
