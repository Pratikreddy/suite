"""Lane-owned product contracts for Suite child data types.

A lane contract is the edit surface for one data type: child table, father
projection, mother registry shape, actions, read models, annotation, and UI
surfaces. During migration, lanes without a contract are synthesized from the
existing lane/tool specs so current behavior remains intact.
"""

from __future__ import annotations

import argparse
import importlib
import json
from copy import deepcopy
from typing import Any

from backend.children import CHILD_ORDER
from backend.children.shared import child_spec


class ContractError(ValueError):
    """Raised when a lane contract is missing required product metadata."""


REQUIRED_TOP_LEVEL = ("table", "label", "father", "mother", "child", "actions", "read_models", "annotation", "ui")
REQUIRED_FATHER = ("table", "kind", "product_projection")
REQUIRED_MOTHER = ("registry_table", "active_row_types", "planned_row_types", "default_row_type", "source_lanes", "consumption_lanes")
REQUIRED_CHILD = ("table", "id_column", "source_detail_exception")


def _contract_module(lane: str):
    return importlib.import_module(f"backend.children.{lane}.contract")


def has_contract(lane: str) -> bool:
    try:
        _contract_module(lane)
    except ModuleNotFoundError as exc:
        if exc.name == f"backend.children.{lane}.contract":
            return False
        raise
    return True


def _synthesized_contract(lane: str) -> dict[str, Any]:
    spec = child_spec(lane)
    return {
        "table": spec["table"],
        "label": spec.get("label") or spec["table"],
        "father": {
            "table": spec.get("parent_table", "palimpsest"),
            "kind": spec.get("parent_kind", spec["table"]),
            "product_projection": "existing_lane_spec_synthesized",
        },
        "mother": {
            "registry_table": "suite_data_registry",
            "active_row_types": list(spec.get("row_types") or [spec.get("default_row_type", spec["table"])]),
            "planned_row_types": [],
            "default_row_type": spec.get("default_row_type", spec["table"]),
            "source_lanes": deepcopy(spec.get("source_lanes", [])),
            "consumption_lanes": deepcopy(spec.get("consumption_lanes", [])),
        },
        "child": {
            "table": spec["table"],
            "id_column": spec.get("child_id_column", f"{spec['table']}_id"),
            "source_detail_exception": True,
        },
        "actions": {"types": [tool.get("tool_id", "") for tool in spec.get("tools", []) if tool.get("tool_id")]},
        "read_models": {"product_routes": [], "source_freshness_paths": [], "redis_namespaces": []},
        "annotation": {"enabled": False},
        "ui": {},
        "migration": {"source": "synthesized_from_existing_lane_spec"},
    }


def load_contract(lane: str) -> dict[str, Any]:
    if lane not in CHILD_ORDER:
        raise KeyError(f"unknown child lane: {lane}")
    try:
        module = _contract_module(lane)
    except ModuleNotFoundError as exc:
        if exc.name == f"backend.children.{lane}.contract":
            return _synthesized_contract(lane)
        raise
    contract = deepcopy(getattr(module, "CONTRACT"))
    validate_contract(contract, lane=lane)
    return contract


def all_contracts() -> list[dict[str, Any]]:
    return [load_contract(lane) for lane in CHILD_ORDER]


def _require_keys(obj: dict[str, Any], keys: tuple[str, ...], path: str) -> None:
    missing = [key for key in keys if key not in obj]
    if missing:
        raise ContractError(f"{path} missing required keys: {', '.join(missing)}")


def validate_contract(contract: dict[str, Any], *, lane: str = "") -> None:
    _require_keys(contract, REQUIRED_TOP_LEVEL, "contract")
    table = str(contract.get("table") or "")
    if not table:
        raise ContractError("contract.table is required")
    if lane and table != lane:
        raise ContractError(f"contract.table {table!r} does not match lane {lane!r}")
    _require_keys(contract["father"], REQUIRED_FATHER, "contract.father")
    _require_keys(contract["mother"], REQUIRED_MOTHER, "contract.mother")
    _require_keys(contract["child"], REQUIRED_CHILD, "contract.child")
    if contract["child"]["table"] != table:
        raise ContractError("contract.child.table must match contract.table")
    if contract["father"]["table"] != "palimpsest":
        raise ContractError("contract.father.table must be palimpsest")
    if contract["mother"]["registry_table"] != "suite_data_registry":
        raise ContractError("contract.mother.registry_table must be suite_data_registry")
    active = list(contract["mother"].get("active_row_types") or [])
    default = str(contract["mother"].get("default_row_type") or "")
    if not active:
        raise ContractError("contract.mother.active_row_types must not be empty")
    if default not in active:
        raise ContractError("contract.mother.default_row_type must be active")


def compat_lane_spec(lane: str) -> dict[str, Any]:
    contract = load_contract(lane)
    mother = contract["mother"]
    child = contract["child"]
    planned = list(mother.get("planned_row_types") or [])
    active = list(mother.get("active_row_types") or [])
    row_type_order = list(mother.get("row_type_order") or [*active, *planned])
    return {
        "table": contract["table"],
        "label": contract["label"],
        "parent_table": contract["father"]["table"],
        "parent_kind": contract["father"]["kind"],
        "child_id_column": child["id_column"],
        "default_row_type": mother["default_row_type"],
        "row_types": tuple(dict.fromkeys(row_type_order)),
        "locks": tuple(contract.get("locks") or ()),
        "source_lanes": deepcopy(mother["source_lanes"]),
        "consumption_lanes": deepcopy(mother["consumption_lanes"]),
    }


def compat_tools(lane: str) -> list[dict[str, Any]]:
    return deepcopy(load_contract(lane).get("tools", []))


def _summary(contract: dict[str, Any]) -> dict[str, Any]:
    return {
        "table": contract["table"],
        "father_kind": contract["father"]["kind"],
        "default_row_type": contract["mother"]["default_row_type"],
        "active_row_types": contract["mother"]["active_row_types"],
        "planned_row_types": contract["mother"].get("planned_row_types", []),
        "action_types": contract.get("actions", {}).get("types", []),
        "product_routes": contract.get("read_models", {}).get("product_routes", []),
        "annotation_enabled": bool(contract.get("annotation", {}).get("enabled")),
        "ui": contract.get("ui", {}),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Suite data-type lane contracts")
    parser.add_argument("--lane", choices=CHILD_ORDER)
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    lanes = [args.lane] if args.lane else list(CHILD_ORDER)
    contracts = [load_contract(lane) for lane in lanes]
    for lane, contract in zip(lanes, contracts, strict=True):
        validate_contract(contract, lane=lane)
    payload = {
        "status": "ok",
        "lanes_checked": len(contracts),
        "native_contracts": [lane for lane in lanes if has_contract(lane)],
        "contracts": [_summary(contract) for contract in contracts],
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"status={payload['status']} lanes_checked={payload['lanes_checked']}")
        for item in payload["contracts"]:
            print(f"{item['table']}: father={item['father_kind']} active={','.join(item['active_row_types'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
