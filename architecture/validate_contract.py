#!/usr/bin/env python3
"""Validate Suite's architecture contract and detect forbidden claims."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

try:
    from architecture.render_contract import DEFAULT_CONTRACT, DEFAULT_OUTPUT, load_contract, render_contract
except ModuleNotFoundError:  # direct execution from architecture/
    from render_contract import DEFAULT_CONTRACT, DEFAULT_OUTPUT, load_contract, render_contract


ROOT = Path(__file__).resolve().parents[1]


MODEL_RECEIPT_FIELDS = {
    "model_receipt_id",
    "source_packet_hash",
    "source_packet_ref",
    "provider",
    "model",
    "prompt_version",
    "output_schema_version",
    "output_version",
    "log_pointer",
    "duplicate_state",
    "trust_state",
    "cost_usd",
    "tokens_input",
    "tokens_output",
    "tokens_total",
    "latency_ms",
    "status",
    "palimpsest_id",
    "child_table",
    "child_record_id",
}


def _require(errors: list[str], condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


def validate_contract(contract: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    _require(errors, contract.get("schema_version") == "suite-architecture-contract-v1", "schema_version must be suite-architecture-contract-v1")
    _require(errors, contract.get("status") == "authoritative", "contract status must be authoritative")

    authority = contract.get("authority", {})
    _require(errors, authority.get("machine_contract") == "architecture/suite-architecture.v1.json", "machine contract path must be canonical")
    _require(errors, authority.get("human_reference_generated") is True, "human reference must be generated")
    sources = authority.get("design_sources", [])
    source_ids = {str(item.get("id")) for item in sources if isinstance(item, dict)}
    _require(errors, source_ids == {"canonical_map", "gate_1", "gate_2", "gate_3"}, "all four handwritten design sources are required")
    for item in sources:
        if not isinstance(item, dict):
            errors.append("every design source must be an object")
            continue
        _require(errors, bool(str(item.get("path", "")).strip()), f"design source {item.get('id')} needs a path")
        _require(errors, bool(re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", "")))), f"design source {item.get('id')} needs a SHA-256")
    canonical = next((item for item in sources if item.get("id") == "canonical_map"), {})
    _require(
        errors,
        canonical.get("path") == "architecture/source/CANONICAL-MAP.png",
        "canonical handwritten map must live under architecture/source",
    )

    expected_flow = ["source_lane", "typed_child", "mother_control", "palimpsest_father", "consumption_lane"]
    flow = contract.get("data_flow", {})
    _require(errors, flow.get("ordered_stages") == expected_flow, "data flow must be source -> Child -> Mother -> Father -> consumption")
    _require(errors, flow.get("normal_product_read") == "palimpsest_father", "normal product reads must use Father")
    _require(errors, flow.get("child_read_exception") == "explicitly_labelled_admin_or_source_detail", "Child reads must be explicit admin/source-detail exceptions")

    stores = contract.get("stores", {})
    durable = stores.get("durable_truth", {})
    _require(errors, durable.get("engine") == "postgresql" and durable.get("exclusive") is True, "Postgres must be the exclusive durable truth")
    mother = stores.get("mother", {})
    _require(errors, mother.get("table") == "suite_data_registry", "Mother must be suite_data_registry")
    required_controls = {"identity", "ids", "rules", "privacy", "cardinality", "source_lanes", "consumption_lanes", "relationship_lanes"}
    _require(errors, required_controls <= set(mother.get("controls", [])), "Mother must control identity, rules, privacy, cardinality, and all lane classes")
    children = stores.get("children", {})
    _require(errors, children.get("kind") == "typed_child_tables", "Children must be typed tables")
    _require(errors, children.get("retain_source_detail") is True, "Children must retain source detail")
    _require(errors, children.get("normal_product_surface") is False, "Children cannot be the normal product surface")
    father = stores.get("father", {})
    _require(errors, father.get("table") == "palimpsest", "Father must be palimpsest")
    _require(errors, father.get("normal_product_surface") is True, "Father must serve the normal product surface")

    lanes = contract.get("lanes", {})
    classes = lanes.get("classes", {})
    _require(errors, lanes.get("must_be_distinct") is True, "source, consumption, and relationship lanes must be distinct")
    _require(errors, set(classes) == {"source", "consumption", "relationship"}, "exactly three lane classes are required")
    source = classes.get("source", {})
    consumption = classes.get("consumption", {})
    relationship = classes.get("relationship", {})
    _require(errors, source.get("binds_to") == "typed_children", "source lanes must bind to typed Children")
    _require(errors, consumption.get("reads_from") == "palimpsest_father", "consumption lanes must read Palimpsest Father")
    _require(errors, relationship.get("connects_without_identity_merge") is True, "relationship lanes cannot merge identities")
    example_sets = {
        "source": set(source.get("examples", [])),
        "consumption": set(consumption.get("examples", [])),
        "relationship": set(relationship.get("examples", [])),
    }
    for left, right in (("source", "consumption"), ("source", "relationship"), ("consumption", "relationship")):
        overlap = sorted(example_sets[left] & example_sets[right])
        _require(errors, not overlap, f"{left} and {right} lane examples overlap: {overlap}")

    agent_ops = contract.get("agent_ops", {})
    _require(errors, agent_ops.get("kind") == "database_table", "Agent Ops must be a database table")
    _require(errors, agent_ops.get("table") == "agentops", "Agent Ops table must be agentops")
    _require(errors, agent_ops.get("authoritative_store") == "postgresql", "Agent Ops authority must be Postgres")
    _require(errors, agent_ops.get("permanent_source_folder_allowed") is False, "Agent Ops cannot have a permanent source folder")
    agent_files = agent_ops.get("files", {})
    _require(errors, agent_files.get("direction") == "table_to_generated_files", "Agent Ops files must be generated from the table")
    _require(errors, agent_files.get("disposable") is True and agent_files.get("rebuildable") is True, "Agent Ops files must be disposable and rebuildable")
    _require(errors, agent_files.get("source_of_truth") is False, "Agent Ops files cannot be truth")

    whis = contract.get("whis", {})
    _require(errors, whis.get("kind") == "agent_interface_persona", "Whis must be an interface/persona")
    _require(errors, whis.get("durable_source_lane") == "communications", "communications must be Whis's durable domain lane")
    _require(errors, whis.get("durable_truth") is False, "Whis cannot be durable truth")
    _require(errors, set(whis.get("capabilities", [])) == {"memory", "tools", "abilities"}, "Whis must be framed over memory, tools, and abilities")

    model_gate = contract.get("model_gate", {})
    _require(errors, model_gate.get("model_output_is_truth_without_acceptance") is False, "unaccepted model output cannot be truth")
    _require(errors, model_gate.get("normal_product_states") == ["accepted"], "only accepted model output may reach normal product surfaces")
    missing_receipt_fields = sorted(MODEL_RECEIPT_FIELDS - set(model_gate.get("required_receipt_fields", [])))
    _require(errors, not missing_receipt_fields, f"model receipt fields missing: {missing_receipt_fields}")

    infra = contract.get("infrastructure", {})
    redis = infra.get("redis", {})
    _require(errors, redis.get("role") == "derived_read_cache_only" and redis.get("source_of_truth") is False, "Redis must be derived cache only")
    _require(errors, redis.get("required_fallback") == "postgresql_palimpsest_direct", "Redis must have a direct Postgres/Palimpsest fallback")
    redpanda = infra.get("redpanda", {})
    _require(errors, redpanda.get("role") == "ordered_action_orchestration_only" and redpanda.get("source_of_truth") is False, "Redpanda must be orchestration only")
    clickhouse = infra.get("clickhouse", {})
    _require(errors, clickhouse.get("enabled") is False and clickhouse.get("source_of_truth") is False, "ClickHouse must remain disabled and non-authoritative")
    _require(errors, clickhouse.get("requires_explicit_user_approval") is True, "ClickHouse needs explicit user approval")

    consumers = contract.get("consumers", {})
    pratikr = consumers.get("pratikr_public_export", {})
    _require(errors, pratikr.get("reads_from") == "palimpsest_father" and pratikr.get("father_only") is True, "pratikr public export must be Father-only")
    _require(errors, pratikr.get("requires_public_approval") is True and pratikr.get("accepted_trust_only") is True, "pratikr export needs public approval and accepted trust")
    _require(errors, pratikr.get("raw_child_export_allowed") is False, "pratikr export cannot expose raw Child rows")
    obsidian = consumers.get("obsidian", {})
    _require(errors, obsidian.get("kind") == "generated_consumption_lane", "Obsidian must be a generated consumption lane")
    _require(errors, obsidian.get("reads_from") == ["palimpsest_father", "relationship_lane"], "Obsidian must be Father and relationship backed")
    _require(errors, obsidian.get("source_of_truth") is False and obsidian.get("generated") is True, "Obsidian must be generated and non-authoritative")
    _require(errors, obsidian.get("disposable") is True and obsidian.get("rebuildable_from_postgresql") is True, "Obsidian must be disposable and rebuildable from Postgres")

    patterns = contract.get("forbidden_claim_patterns", [])
    pattern_ids = [str(item.get("id", "")) for item in patterns if isinstance(item, dict)]
    _require(errors, len(pattern_ids) == len(set(pattern_ids)) and all(pattern_ids), "forbidden claim ids must be unique and non-empty")
    for item in patterns:
        try:
            re.compile(str(item.get("pattern", "")), re.IGNORECASE)
        except re.error as exc:
            errors.append(f"invalid forbidden claim pattern {item.get('id')}: {exc}")
    return errors


def validate_design_sources(
    contract: dict[str, Any], root: Path = ROOT
) -> list[str]:
    errors: list[str] = []
    for item in contract.get("authority", {}).get("design_sources", []):
        if not isinstance(item, dict):
            continue
        relative = Path(str(item.get("path", "")))
        if relative.is_absolute() or ".." in relative.parts:
            errors.append(f"design source path is unsafe: {relative}")
            continue
        source = (root / relative).resolve()
        try:
            source.relative_to(root.resolve())
        except ValueError:
            errors.append(f"design source path escapes repository: {relative}")
            continue
        if not source.is_file():
            errors.append(f"design source is missing: {relative}")
            continue
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        if digest != item.get("sha256"):
            errors.append(f"design source hash differs: {relative}")
    return errors


def find_forbidden_claims(text: str, contract: dict[str, Any]) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for item in contract.get("forbidden_claim_patterns", []):
            if re.search(str(item["pattern"]), line, re.IGNORECASE):
                matches.append({"id": item["id"], "line": line_number, "text": line.strip()})
    return matches


def validate_reference(contract: dict[str, Any], reference_path: Path) -> list[str]:
    if not reference_path.exists():
        return [f"generated reference missing: {reference_path}"]
    expected = render_contract(contract)
    actual = reference_path.read_text(encoding="utf-8")
    errors = [] if actual == expected else [f"generated reference is stale: {reference_path}"]
    for match in find_forbidden_claims(actual, contract):
        errors.append(f"forbidden claim {match['id']} at {reference_path}:{match['line']}: {match['text']}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--reference", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--scan", type=Path, action="append", default=[], help="extra text file to scan for forbidden claims")
    parser.add_argument("--json", action="store_true", help="print machine-readable validation output")
    args = parser.parse_args()

    contract = load_contract(args.contract)
    errors = (
        validate_contract(contract)
        + validate_design_sources(contract)
        + validate_reference(contract, args.reference)
    )
    for path in args.scan:
        if not path.is_file():
            errors.append(f"scan target is not a file: {path}")
            continue
        for match in find_forbidden_claims(path.read_text(encoding="utf-8"), contract):
            errors.append(f"forbidden claim {match['id']} at {path}:{match['line']}: {match['text']}")
    payload = {
        "ok": not errors,
        "contract": str(args.contract),
        "reference": str(args.reference),
        "scanned": [str(path) for path in args.scan],
        "errors": errors,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif errors:
        print("ARCHITECTURE CONTRACT: FAIL")
        for error in errors:
            print(f"- {error}")
    else:
        print("ARCHITECTURE CONTRACT: PASS")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
