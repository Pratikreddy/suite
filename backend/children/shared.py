"""Small helpers for child lane/tool specs."""

from __future__ import annotations

import importlib
from copy import deepcopy
from typing import Any

from backend.children import CHILD_ORDER


def source_lane(
    lane_id: str,
    *,
    label: str,
    mechanism: str,
    provider: str,
    storage: str,
    current_path: str,
    target_home: str,
    status: str = "active",
    notes: str = "",
    data_points: list[str] | tuple[str, ...] | None = None,
    tool_ids: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    return {
        "lane_id": lane_id,
        "label": label,
        "direction": "ingestion",
        "mechanism": mechanism,
        "provider": provider,
        "storage_structure": storage,
        "current_path": current_path,
        "target_home": target_home,
        "move_status": "current_path_kept_until_explicit_move_approval",
        "status": status,
        "notes": notes,
        "data_points": list(data_points or ()),
        "tool_ids": list(tool_ids or ()),
    }


def consumption_lane(lane_id: str, *, label: str, consumer: str, status: str = "active") -> dict[str, Any]:
    return {
        "lane_id": lane_id,
        "label": label,
        "direction": "consumption",
        "consumer": consumer,
        "status": status,
    }


def tool(
    tool_id: str,
    *,
    label: str,
    table: str,
    mechanism: str,
    status: str,
    action_path: str = "",
    entrypoint: str = "",
    notes: str = "",
) -> dict[str, Any]:
    return {
        "tool_id": tool_id,
        "label": label,
        "table": table,
        "mechanism": mechanism,
        "status": status,
        "action_path": action_path,
        "entrypoint": entrypoint,
        "notes": notes,
    }


def child_module(child: str, kind: str):
    if child not in CHILD_ORDER:
        raise KeyError(f"unknown child: {child}")
    return importlib.import_module(f"backend.children.{child}.{kind}")


def child_spec(child: str) -> dict[str, Any]:
    lanes_mod = child_module(child, "lanes")
    tools_mod = child_module(child, "tools")
    latency_mod = child_module(child, "latency")
    spec = deepcopy(lanes_mod.SPEC)
    spec["tools"] = deepcopy(tools_mod.TOOLS)
    spec["latency"] = deepcopy(getattr(latency_mod, "LATENCY", {}))
    spec["tool_count"] = len(spec["tools"])
    spec["source_lane_count"] = len(spec.get("source_lanes", []))
    spec["consumption_lane_count"] = len(spec.get("consumption_lanes", []))
    return spec


def all_child_specs() -> list[dict[str, Any]]:
    return [child_spec(child) for child in CHILD_ORDER]
