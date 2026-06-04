from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
GATE_PATH = ROOT / "suite-data-gate.json"


class SuiteDataGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.gate = json.loads(GATE_PATH.read_text())

    def test_gate_is_one_root_control_file(self) -> None:
        self.assertEqual(self.gate["schema_version"], "suite-data-gate-v1")
        self.assertEqual(self.gate["rules"]["single_line_privacy_control"], "privacy_default")
        self.assertEqual(self.gate["rules"]["single_lane_exposure_control"], "exposure_state")
        self.assertEqual(self.gate["rules"]["root_feature_table"], "three_root_items_only")
        self.assertEqual(self.gate["node_type"], "manager")
        self.assertIn("server", self.gate["node_profiles"])
        self.assertTrue(self.gate["rules"]["install_dirs_auto_created"])
        self.assertTrue(self.gate["rules"]["agent_ops_files_created_on_first_canonical_write"])
        self.assertTrue(self.gate["rules"]["sysdocs_is_support_not_product"])

    def test_root_items_stay_three_roots_with_original_lanes(self) -> None:
        expected = ["switchboard", "palimpsest", "agent_ops"]
        self.assertEqual(self.gate["enabled_suite_items"], expected)
        self.assertEqual(self.gate["root_item_order"], expected)
        self.assertEqual(list(self.gate["root_items"].keys()), expected)
        self.assertNotIn("sysdocs", self.gate["root_items"])
        self.assertFalse(self.gate["support_roots"]["sysdocs"]["product_root"])
        self.assertEqual(len(self.gate["root_items"]["switchboard"]["lanes"]), 7)
        self.assertEqual(len(self.gate["root_items"]["palimpsest"]["lanes"]), 7)
        self.assertEqual(len(self.gate["root_items"]["agent_ops"]["lanes"]), 9)

    def test_private_mode_is_global_and_lane_exposure_is_one_value(self) -> None:
        self.assertEqual(self.gate["privacy_default"], "private")
        self.assertIn(self.gate["privacy_default"], self.gate["allowed_privacy_modes"])
        for item in self.gate["root_items"].values():
            self.assertIn(item["exposure_state"], self.gate["allowed_exposure_states"])
            for lane in item["lanes"].values():
                self.assertIn(lane["exposure_state"], self.gate["allowed_exposure_states"])

    def test_live_materialized_files_exist(self) -> None:
        for item in self.gate["root_items"].values():
            for relative in item["materialized_files"]:
                path = ROOT / relative
                self.assertTrue(path.exists(), relative)
                self.assertIn(path.suffix, {".json", ".jsonl", ".md"})

    def test_mutating_and_remote_actions_are_held(self) -> None:
        self.assertFalse(self.gate["rules"]["ui_mutations_allowed"])
        self.assertFalse(self.gate["rules"]["remote_runner_actions_allowed"])
        self.assertEqual(self.gate["root_items"]["switchboard"]["lanes"]["pull_bundles"]["gate"], "hold")
        self.assertEqual(self.gate["root_items"]["switchboard"]["lanes"]["pull_bundles"]["exposure_state"], "hold")
        self.assertEqual(self.gate["root_items"]["palimpsest"]["lanes"]["project_tree"]["gate"], "hold")
        self.assertEqual(self.gate["root_items"]["palimpsest"]["lanes"]["project_tree"]["exposure_state"], "hold")
        for item in self.gate["root_items"].values():
            for lane in item["lanes"].values():
                if lane["state"] != "live":
                    self.assertNotIn("live", {action["state"] for action in lane.get("actions", [])})

    def test_ports_and_freshness_are_defined_by_gate(self) -> None:
        self.assertEqual(self.gate["ports"]["switchboard_ui"], 8787)
        self.assertEqual(self.gate["ports"]["palimpsest_ui"], 8788)
        self.assertEqual(self.gate["ports"]["read_api"], 8790)
        self.assertTrue(self.gate["freshness_policy"]["generated_at_required"])
        self.assertEqual(self.gate["freshness_policy"]["projection_generated_at_field"], "generated_at")

    def test_install_layout_declares_lazy_agent_ops_files(self) -> None:
        layout = self.gate["install_layout"]
        self.assertIn("agent-ops", layout["auto_create_dirs"])
        self.assertIn("documentation", layout["auto_create_dirs"])
        self.assertEqual(layout["documentation_root"], "documentation")
        self.assertEqual(layout["sysdocs_root"], "sysdocs/documentation")
        self.assertEqual(layout["agent_ops_content_files"], "lazy_on_canonical_editor_first_write")
        self.assertIn("agentops_md", layout["agent_ops_required_file_keys"])
        self.assertIn("canonical_log", layout["agent_ops_required_file_keys"])


if __name__ == "__main__":
    unittest.main()
