"""Switchboard compatibility adapter for bric registry v2."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from switchboard.brics.registry_v2 import BricRecord, build_registry


def bric_from_semantic(data: Mapping[str, Any], *, lineage: Iterable[str] = ()) -> BricRecord:
    return BricRecord.from_semantic(data, lineage=lineage)


def migrate_legacy_bric(
    row: Mapping[str, Any],
    *,
    tests: Iterable[str],
    rollback_plan: str,
    owner: str = "switchboard",
    approval_gate: str | None = None,
) -> BricRecord:
    bric_id = _first(row, "id", "brick_id")
    project_id = _first(row, "project_id", "project", default="switchboard")
    evidence_refs = _refs(row.get("evidence_refs"))
    evidence_path = _first(row, "evidence_path", default="")
    if evidence_path:
        evidence_refs = _dedupe((*evidence_refs, evidence_path))
    semantic = {
        "id": bric_id,
        "owner": str(row.get("owner") or owner).strip(),
        "wall_id": _first(row, "wall_id", default=f"{project_id}:legacy-wall"),
        "project_id": project_id,
        "intent": _first(row, "intent", "next_action", "family"),
        "inputs": _dedupe(_refs(row.get("source_record"))),
        "outputs": _dedupe((evidence_path, *_refs(row.get("output_refs")))),
        "allowed_paths": _dedupe((evidence_path, *_refs(row.get("allowed_paths")))),
        "forbidden_paths": _refs(row.get("forbidden_paths")),
        "tests": _refs(tests),
        "evidence_refs": evidence_refs,
        "approval_gate": str(approval_gate or row.get("approval_gate") or row.get("source_record") or "legacy-registry-migration").strip(),
        "rollback_plan": str(rollback_plan or "").strip(),
        "drift_budget": _drift_budget(row),
        "status": _status(row),
    }
    return BricRecord.from_semantic(semantic, lineage=_lineage(row))


def registry_from_legacy_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    tests: Iterable[str],
    rollback_plan: str,
    owner: str = "switchboard",
) -> dict[str, Any]:
    return build_registry(migrate_legacy_bric(row, tests=tests, rollback_plan=rollback_plan, owner=owner) for row in rows)


def _first(row: Mapping[str, Any], *keys: str, default: str = "") -> str:
    for key in keys:
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return default


def _refs(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    items = (value,) if isinstance(value, str) else tuple(value)
    return _dedupe(str(item).strip() for item in items if str(item).strip())


def _dedupe(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def _status(row: Mapping[str, Any]) -> str:
    status = str(row.get("status") or "active").strip()
    return status if status in {"new", "active", "blocked", "done", "superseded"} else "active"


def _drift_budget(row: Mapping[str, Any]) -> dict[str, Any]:
    budget = row.get("drift_budget")
    if isinstance(budget, Mapping):
        return dict(budget)
    return {
        "legacy_migration": True,
        "source_schema": str(row.get("output_schema") or row.get("schema_version") or "legacy").strip(),
    }


def _lineage(row: Mapping[str, Any]) -> tuple[str, ...]:
    return _dedupe(
        (
            f"legacy:brick_id:{_first(row, 'brick_id', 'id')}",
            f"legacy:fingerprint:{_first(row, 'fingerprint')}" if _first(row, "fingerprint") else "",
            f"legacy:lineage_key:{_first(row, 'lineage_key')}" if _first(row, "lineage_key") else "",
            f"legacy:schema:{_first(row, 'output_schema', 'schema_version', default='legacy')}",
        )
    )
