"""Deterministic source reconciliation proof for P3-B07."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping, Sequence

from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError, validate_source_record


GENERATOR = {"name": "source_reconciliation", "version": "1", "bric_id": "P3-B07"}
RAW_KEYS = frozenset({"raw_text", "content", "body", "transcript", "messages", "text", "raw_source_text"})

def build_source_reconciliation_report(
    *,
    source_records: Sequence[SourceRecord | Mapping[str, Any]] = (),
    source_maps: Sequence[Mapping[str, Any]] = (),
    ai_ingest_manifests: Sequence[Mapping[str, Any]] = (),
    complaint_pattern_records: Sequence[Mapping[str, Any]] = (),
    retrieval_manifests: Sequence[Mapping[str, Any]] = (),
    retrieval_rows: Sequence[Mapping[str, Any]] = (),
    input_refs: Sequence[str | Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Return a ref-only reconciliation report from supplied records and manifests."""
    rejects: list[dict[str, str]] = []
    records = _collect_records(source_records, source_maps, rejects)
    source_ids = {record.source_record_id for record in records}
    referenced_sources: set[str] = set()
    lineage_refs: set[str] = set()
    blockers: set[str] = set()

    for record in records:
        lineage_refs.update(record.lineage_refs)
        if record.sync_status == "blocked" or record.prompt_use_policy == "blocked" or record.privacy == "blocked":
            blockers.add(f"{record.source_record_id}:blocked_source")

    ai_counts = {"manifests": len(ai_ingest_manifests), "rejected": 0, "blocked": 0, "ingested": 0}
    for index, manifest in enumerate(ai_ingest_manifests):
        _reject_raw_payload(manifest)
        counts = _mapping(manifest.get("counts"))
        ai_counts["rejected"] += _int(counts.get("rejected"))
        ai_counts["blocked"] += _int(counts.get("blocked"))
        ai_counts["ingested"] += _int(counts.get("ingested"))
        referenced_sources.update(_refs(manifest.get("source_refs")))
        referenced_sources.update(_policy_sources(manifest.get("source_policy_ref")))
        lineage_refs.update(_refs(manifest.get("lineage_refs")))
        if counts and _int(counts.get("discovered")) != sum(_int(counts.get(k)) for k in ("parsed", "rejected", "blocked")):
            blockers.add(f"ai_ingest[{index}]:counts_do_not_reconcile")

    for index, row in enumerate(complaint_pattern_records):
        _reject_raw_payload(row)
        referenced_sources.update(_refs(row.get("source_refs")))
        lineage_refs.update(_refs(row.get("raw_source_refs")))
        lineage_refs.update(_refs(row.get("manifest_refs")))
        lineage_refs.update(_refs(row.get("evidence_refs")))
        if not _text(row.get("pattern_id")):
            rejects.append({"input": f"complaint_pattern[{index}]", "reason": "missing_pattern_id"})

    retrieval_counts = {"manifests": len(retrieval_manifests), "rows": 0, "eligible": 0, "blocked": 0}
    for index, manifest in enumerate(retrieval_manifests):
        _reject_raw_payload(manifest)
        rows = list(_rows_from_manifest(manifest))
        retrieval_counts["rows"] += len(rows)
        retrieval_counts["eligible"] += _int(manifest.get("eligible_count"))
        retrieval_counts["blocked"] += _int(manifest.get("blocked_count"))
        referenced_sources.update(_refs(manifest.get("source_refs")))
        lineage_refs.update(_refs(manifest.get("lineage_refs")))
        if rows:
            actual_eligible = sum(1 for row in rows if bool(row.get("eligible")))
            if actual_eligible != _int(manifest.get("eligible_count")):
                blockers.add(f"retrieval_manifest[{index}]:eligible_count_mismatch")
    for row in retrieval_rows:
        _reject_raw_payload(row)
        retrieval_counts["rows"] += 1
        retrieval_counts["eligible"] += 1 if bool(row.get("eligible")) else 0
        retrieval_counts["blocked"] += 0 if bool(row.get("eligible")) else 1
        referenced_sources.update(_refs(row.get("source_refs")) or _refs([row.get("source_record_id")]))
        lineage_refs.update(_refs(row.get("lineage_refs")))

    missing_refs = sorted(ref for ref in referenced_sources if ref.startswith("source_") and ref not in source_ids)
    stale_refs = sorted(ref for ref in source_ids if ref not in referenced_sources)
    if missing_refs:
        blockers.add("missing_source_refs")

    counts = {
        "sources_total": len(source_records) + sum(1 for row in source_maps if isinstance(row, Mapping)),
        "sources_accepted": len(records),
        "sources_rejected": len(rejects),
        "by_source_type": _count(records, "source_type"),
        "by_privacy": _count(records, "privacy"),
        "by_prompt_use_policy": _count(records, "prompt_use_policy"),
        "ai_ingest": ai_counts,
        "complaint_patterns": len(complaint_pattern_records),
        "retrieval": retrieval_counts,
        "blocked_total": len(blockers) + ai_counts["blocked"] + retrieval_counts["blocked"],
    }
    if counts["sources_total"] != counts["sources_accepted"] + counts["sources_rejected"]:
        blockers.add("source_counts_do_not_reconcile")

    report = {
        "generator": dict(GENERATOR),
        "input_refs": _normalize_input_refs(input_refs),
        "input_hash": "",
        "counts": counts,
        "source_refs": sorted(source_ids | referenced_sources),
        "lineage_refs": sorted(lineage_refs),
        "missing_refs": missing_refs,
        "stale_refs": stale_refs,
        "rejects": sorted(rejects, key=lambda item: (item["input"], item["reason"])),
        "blockers": sorted(blockers),
    }
    report["input_hash"] = _hash_report_inputs(report)
    return report


def _collect_records(
    records: Sequence[SourceRecord | Mapping[str, Any]], source_maps: Sequence[Mapping[str, Any]], rejects: list[dict[str, str]]
) -> list[SourceRecord]:
    collected: list[SourceRecord] = []
    for index, value in enumerate(records):
        _append_record(value, f"source_records[{index}]", collected, rejects)
    for index, row in enumerate(source_maps):
        _reject_raw_payload(row)
        value = row.get("source_record") if isinstance(row, Mapping) else None
        _append_record(value, f"source_maps[{index}]", collected, rejects)
    seen: set[str] = set()
    unique: list[SourceRecord] = []
    for record in sorted(collected, key=lambda item: item.source_record_id):
        if record.source_record_id in seen:
            rejects.append({"input": record.source_record_id, "reason": "duplicate_source_record_id"})
            continue
        seen.add(record.source_record_id)
        unique.append(record)
    return unique

def _append_record(value: Any, label: str, output: list[SourceRecord], rejects: list[dict[str, str]]) -> None:
    try:
        _reject_raw_payload(value)
        record = value if isinstance(value, SourceRecord) else SourceRecord.from_mapping(_mapping(value))
        validate_source_record(record)
    except (AttributeError, SourceRegistryError, TypeError, ValueError) as exc:
        rejects.append({"input": label, "reason": str(exc) or "invalid_source_record"})
        return
    output.append(record)


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_KEYS:
                raise SourceRegistryError(f"raw content field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _rows_from_manifest(manifest: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    rows = manifest.get("rows") or ()
    return rows if isinstance(rows, Sequence) and not isinstance(rows, (str, bytes)) else ()


def _refs(values: Any) -> set[str]:
    if isinstance(values, (str, bytes)):
        return {_text(values)} if _text(values) else set()
    if not isinstance(values, Sequence):
        return set()
    refs = set()
    for item in values:
        ref = _text(item.get("source_ref") or item.get("ref") or item.get("id")) if isinstance(item, Mapping) else _text(item)
        if ref:
            refs.add(ref)
    return refs


def _policy_sources(value: Any) -> set[str]:
    text = _text(value)
    return {text} if text.startswith("source_") else set()


def _normalize_input_refs(values: Sequence[str | Mapping[str, Any]]) -> list[str]:
    refs = []
    for item in values:
        _reject_raw_payload(item)
        ref = _text(item.get("input_ref") or item.get("ref") or item.get("id")) if isinstance(item, Mapping) else _text(item)
        if ref:
            refs.append(ref)
    return sorted(dict.fromkeys(refs))


def _mapping(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SourceRegistryError("value must be a mapping")
    return value


def _count(records: Sequence[SourceRecord], attr: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        key = str(getattr(record, attr))
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _hash_report_inputs(report: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in report.items() if key != "input_hash"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"
