"""Metadata-only complaint/correction pattern ingestion helpers."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRegistryError


LABELS = frozenset(
    {
        "bloat",
        "loop",
        "autonomy",
        "privacy",
        "account_routing",
        "source_truth",
        "testing",
        "other",
    }
)
RAW_PAYLOAD_KEYS = frozenset({"raw_text", "content", "body", "transcript", "messages", "text"})
RAW_LANGUAGE_MARKERS = frozenset({"fuck", "fucking", "cunt", "motherfucker", "twat"})
TASKISH_KEYS = frozenset({"task_id", "task_ref", "work_item", "assignee", "due_at", "next_action"})
TASKISH_TYPES = frozenset({"task", "work_item", "action_item"})


def build_complaint_pattern_records(
    manifest_refs: Sequence[str | Mapping[str, Any]],
    candidates: Sequence[Mapping[str, Any]],
    *,
    reviewer_id: str,
    source_refs: Sequence[str | Mapping[str, Any]] = (),
    raw_source_refs: Sequence[str | Mapping[str, Any]] = (),
    evidence_refs: Sequence[str | Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Return compact git-safe pattern records from supplied refs and candidates."""
    reviewer = _required_text(reviewer_id, "reviewer_id")
    manifests = _normalize_refs(manifest_refs, "manifest_refs")
    common_sources = _normalize_refs(source_refs, "source_refs", required=False)
    common_raw_sources = _normalize_refs(raw_source_refs, "raw_source_refs", required=False)
    common_evidence = _normalize_refs(evidence_refs, "evidence_refs", required=False)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            raise SourceRegistryError("candidate must be a mapping")
        _reject_raw_payload(candidate)
        pattern_id = _slug(_first_text(candidate, "pattern_id", "id"))
        if not pattern_id:
            raise SourceRegistryError("candidate missing pattern_id")
        if pattern_id in seen:
            raise SourceRegistryError(f"duplicate pattern_id: {pattern_id}")
        seen.add(pattern_id)

        record: dict[str, Any] = {
            "pattern_id": pattern_id,
            "summary": _required_text(_first_text(candidate, "summary", "pattern_summary"), "summary"),
            "affected_root": _required_text(_first_text(candidate, "affected_root", "root"), "affected_root"),
            "label": _label(candidate.get("label")),
            "recommended_guardrail": _required_text(
                _first_text(candidate, "recommended_guardrail", "guardrail"), "recommended_guardrail"
            ),
            "confidence": _confidence(candidate.get("confidence")),
            "reviewer_id": reviewer,
            "manifest_refs": list(manifests),
            "source_refs": list(
                _merge_refs(common_sources, _normalize_refs(candidate.get("source_refs") or (), "source_refs", required=False))
            ),
            "raw_source_refs": list(
                _merge_refs(
                    common_raw_sources,
                    _normalize_refs(candidate.get("raw_source_refs") or (), "raw_source_refs", required=False),
                )
            ),
            "evidence_refs": list(
                _merge_refs(
                    common_evidence,
                    _normalize_refs(candidate.get("evidence_refs") or (), "evidence_refs", required=False),
                )
            ),
        }
        work_ledger_ref = _first_text(candidate, "work_ledger_ref")
        if _is_taskish(candidate) and not work_ledger_ref:
            raise SourceRegistryError("task-like complaint candidates require work_ledger_ref")
        if work_ledger_ref:
            record["work_ledger_ref"] = work_ledger_ref
        validate_complaint_pattern_record(record)
        records.append(record)
    return records


def validate_complaint_pattern_record(row: Mapping[str, Any]) -> None:
    """Validate one emitted record stays ref-only and schema-shaped."""
    _reject_raw_payload(row)
    for name in (
        "pattern_id",
        "summary",
        "affected_root",
        "label",
        "recommended_guardrail",
        "reviewer_id",
    ):
        _required_text(row.get(name), name)
    _label(row.get("label"))
    _confidence(row.get("confidence"))
    for name in ("manifest_refs", "source_refs", "raw_source_refs"):
        _normalize_refs(row.get(name) or (), name)
    if "evidence_refs" in row:
        _normalize_refs(row.get("evidence_refs") or (), "evidence_refs", required=False)
    if _is_taskish(row) and not _first_text(row, "work_ledger_ref"):
        raise SourceRegistryError("task-like complaint records require work_ledger_ref")


def _is_taskish(row: Mapping[str, Any]) -> bool:
    kind = _first_text(row, "record_type", "type", "kind").lower().replace("-", "_")
    return kind in TASKISH_TYPES or any(str(row.get(key) or "").strip() for key in TASKISH_KEYS)


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS:
                raise SourceRegistryError(f"raw transcript/content field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _normalize_refs(values: Sequence[Any], name: str, *, required: bool = True) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise SourceRegistryError(f"{name} must be a sequence")
    refs: list[str] = []
    for item in values:
        if isinstance(item, Mapping):
            _reject_raw_payload(item)
            ref = _first_text(item, "source_ref", "raw_source_ref", "evidence_ref", "manifest_ref", "ref", "id")
        else:
            ref = str(item).strip()
        if ref:
            refs.append(ref)
    unique = tuple(dict.fromkeys(refs))
    if required and not unique:
        raise SourceRegistryError(f"{name} is required")
    return unique


def _merge_refs(*groups: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(ref for group in groups for ref in group if ref))


def _label(value: Any) -> str:
    label = str(value or "").strip().lower().replace("-", "_")
    if label not in LABELS:
        raise SourceRegistryError(f"invalid complaint pattern label: {value}")
    return label


def _confidence(value: Any) -> float:
    try:
        confidence = float(value)
    except (TypeError, ValueError) as exc:
        raise SourceRegistryError("confidence must be a number from 0 to 1") from exc
    if confidence < 0 or confidence > 1:
        raise SourceRegistryError("confidence must be a number from 0 to 1")
    return confidence


def _first_text(source: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        text = str(source.get(key) or "").strip()
        if text:
            return text
    return ""


def _required_text(value: Any, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise SourceRegistryError(f"{name} is required")
    if name in {"summary", "recommended_guardrail"}:
        words = set(re.findall(r"[A-Za-z]+", text.lower()))
        if words & RAW_LANGUAGE_MARKERS:
            raise SourceRegistryError(f"{name} must be cleaned operational language with raw words preserved by refs")
    return text


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip()).strip("-._").lower()

