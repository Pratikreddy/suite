#!/usr/bin/env python3
"""Tests for the executable Suite architecture contract."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from architecture.render_contract import DEFAULT_CONTRACT, DEFAULT_OUTPUT, render_contract  # noqa: E402
from architecture.validate_contract import (  # noqa: E402
    find_forbidden_claims,
    validate_contract,
    validate_design_sources,
    validate_reference,
)


class ArchitectureContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contract = json.loads(DEFAULT_CONTRACT.read_text(encoding="utf-8"))

    def assert_invalid(self, contract: dict, phrase: str) -> None:
        errors = validate_contract(contract)
        self.assertTrue(errors, "mutated contract unexpectedly passed")
        self.assertTrue(any(phrase.lower() in error.lower() for error in errors), "\n".join(errors))

    def test_real_contract_is_valid(self) -> None:
        self.assertEqual(validate_contract(self.contract), [])
        self.assertEqual(validate_design_sources(self.contract), [])

    def test_canonical_map_has_durable_path_and_exact_hash(self) -> None:
        source = next(
            item
            for item in self.contract["authority"]["design_sources"]
            if item["id"] == "canonical_map"
        )
        self.assertEqual(source["path"], "architecture/source/CANONICAL-MAP.png")
        self.assertEqual(
            source["sha256"],
            "cb0f2404f5c659c17466b1b739f83763f1f342821ce2e01bb8f38e7e2fd2296f",
        )

    def test_generated_reference_is_current_and_derived(self) -> None:
        self.assertEqual(validate_reference(self.contract, DEFAULT_OUTPUT), [])
        rendered = render_contract(self.contract)
        self.assertIn("readable reference, not an independent authority", rendered)
        self.assertEqual(DEFAULT_OUTPUT.read_text(encoding="utf-8"), rendered)

    def test_agent_ops_folder_cannot_be_truth(self) -> None:
        bad = copy.deepcopy(self.contract)
        bad["agent_ops"]["kind"] = "filesystem_folder"
        bad["agent_ops"]["authoritative_store"] = "agent-ops/"
        bad["agent_ops"]["permanent_source_folder_allowed"] = True
        self.assert_invalid(bad, "Agent Ops")

    def test_source_lane_cannot_become_consumption_lane(self) -> None:
        bad = copy.deepcopy(self.contract)
        bad["lanes"]["classes"]["source"]["binds_to"] = "palimpsest_father"
        bad["lanes"]["classes"]["source"]["examples"].append("search")
        self.assert_invalid(bad, "source lanes")
        self.assertTrue(any("overlap" in error for error in validate_contract(bad)))

    def test_infrastructure_cannot_be_promoted_to_truth(self) -> None:
        for component in ("redis", "redpanda", "clickhouse"):
            with self.subTest(component=component):
                bad = copy.deepcopy(self.contract)
                bad["infrastructure"][component]["source_of_truth"] = True
                self.assert_invalid(bad, component.capitalize())

    def test_whis_and_obsidian_cannot_be_truth(self) -> None:
        bad_whis = copy.deepcopy(self.contract)
        bad_whis["whis"]["durable_truth"] = True
        self.assert_invalid(bad_whis, "Whis")

        bad_obsidian = copy.deepcopy(self.contract)
        bad_obsidian["consumers"]["obsidian"]["source_of_truth"] = True
        self.assert_invalid(bad_obsidian, "Obsidian")

    def test_pratikr_public_export_is_father_only(self) -> None:
        bad = copy.deepcopy(self.contract)
        public = bad["consumers"]["pratikr_public_export"]
        public["reads_from"] = "webs_child"
        public["father_only"] = False
        public["raw_child_export_allowed"] = True
        self.assert_invalid(bad, "pratikr")

    def test_model_receipt_cannot_drop_trust_or_attachment(self) -> None:
        for field in ("trust_state", "log_pointer", "palimpsest_id", "child_record_id"):
            with self.subTest(field=field):
                bad = copy.deepcopy(self.contract)
                bad["model_gate"]["required_receipt_fields"].remove(field)
                self.assert_invalid(bad, "model receipt fields missing")

    def test_forbidden_claim_scanner_detects_legacy_shortcuts(self) -> None:
        text = "\n".join(
            [
                "Agent Ops folder is the source of truth.",
                "Canonical agent-ops ledgers are files.",
                "A source lane becomes a consumption lane.",
                "Redis is the durable source of truth.",
                "Whis is a durable source lane.",
                "Obsidian is the system of record.",
                "Pratikr public export reads from a child table.",
            ]
        )
        ids = {match["id"] for match in find_forbidden_claims(text, self.contract)}
        self.assertEqual(
            ids,
            {
                "agent_ops_folder_truth",
                "source_is_consumption",
                "redis_is_truth",
                "whis_is_source_lane",
                "obsidian_is_truth",
                "pratikr_reads_child",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
