"""Registry payload builder for Suite mother/child lane metadata."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from backend.children.shared import all_child_specs, child_spec
from backend.father.palimpsest import father_contract


def _counts_by_table(rows: list[dict[str, Any]]) -> dict[str, Counter]:
    out: dict[str, Counter] = {}
    for row in rows:
        table = str(row.get("child_table") or "")
        if not table:
            continue
        out.setdefault(table, Counter())[str(row.get("registry_level") or "unknown")] += 1
    return out


def registry_payload(
    *,
    table: str = "",
    data_model: dict[str, Any] | None = None,
    db_registry_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    db_registry_rows = db_registry_rows or []
    db_counts = _counts_by_table(db_registry_rows)
    if table == "palimpsest":
        specs = []
    else:
        specs = [child_spec(table)] if table else all_child_specs()
    table_model = {
        item.get("name"): item
        for item in (data_model or {}).get("tables", [])
        if isinstance(item, dict)
    }
    children = []
    violations = []
    for spec in specs:
        model = table_model.get(spec["table"], {})
        tools = spec.get("tools", [])
        tools_by_id = {str(tool.get("tool_id") or ""): tool for tool in tools}
        source_lanes = []
        for lane in spec.get("source_lanes", []):
            lane_copy = dict(lane)
            lane_tools = [
                tools_by_id[tool_id]
                for tool_id in lane_copy.get("tool_ids", [])
                if tool_id in tools_by_id
            ]
            if lane_tools:
                lane_copy["tools"] = lane_tools
            source_lanes.append(lane_copy)
        child = {
            **spec,
            "source_lanes": source_lanes,
            "row_count": int(model.get("row_count") or 0),
            "size_bytes": int(model.get("size_bytes") or 0),
            "joins_to": model.get("joins_to") or "palimpsest.palimpsest_id",
            "join_column": model.get("join_column") or "palimpsest_id",
            "mother_registry_counts": dict(db_counts.get(spec["table"], Counter())),
        }
        source_lane_limit = 8 if spec["table"] == "google" else (4 if spec["table"] == "aichats" else 3)
        if spec["source_lane_count"] > source_lane_limit:
            violations.append(f"{spec['table']} has too many source lanes")
        if spec["tool_count"] > 3:
            violations.append(f"{spec['table']} has too many tools")
        children.append(child)
    return {
        "schema_version": "suite-registry-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "table": table,
        "father": father_contract(),
        "father_table_requested": table == "palimpsest",
        "mother_table": "suite_data_registry",
        "children": children,
        "tools": [tool for child in children for tool in child.get("tools", [])],
        "db_registry_row_count": len(db_registry_rows),
        "violations": violations,
        "locks": [
            "palimpsest father table locked",
            "suite_data_registry mother table locked",
            "existing child table rows locked",
            "meeting behavior locked",
            "Agent Ops chat/evidence history locked",
            "storage moves require explicit per-folder approval",
        ],
    }


def tools_payload(*, data_model: dict[str, Any] | None = None, db_registry_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    payload = registry_payload(data_model=data_model, db_registry_rows=db_registry_rows)
    tools = payload["tools"]
    return {
        "schema_version": "suite-tools-registry-v1",
        "generated_at": payload["generated_at"],
        "tools": tools,
        "children": [
            {
                "table": child["table"],
                "label": child["label"],
                "tool_count": child["tool_count"],
                "source_lane_count": child["source_lane_count"],
                "status": "active" if any(tool.get("status") in {"active", "locked_active"} for tool in child.get("tools", [])) else "held",
            }
            for child in payload["children"]
        ],
        "locks": payload["locks"],
    }
