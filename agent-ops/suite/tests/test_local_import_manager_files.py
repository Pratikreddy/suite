from __future__ import annotations

import json
import unittest
from pathlib import Path


IMPORT_PATH = (
    Path(__file__).resolve().parents[3]
    / "documentation"
    / "imports"
    / "2026-06-01-agent-ops-manager-files-import.json"
)


class AgentOpsManagerFilesImportTests(unittest.TestCase):
    def import_data(self) -> dict:
        return json.loads(IMPORT_PATH.read_text())

    def test_import_is_metadata_only_and_local(self):
        data = self.import_data()
        self.assertTrue(data["local_only"])
        self.assertFalse(data["network_or_remote_access"])
        self.assertFalse(data["web_or_browser_opened"])
        self.assertFalse(data["remote_or_ssh_touched"])
        self.assertFalse(data["raw_payload_committed"])
        self.assertFalse(data["raw_pratik_words_committed"])
        self.assertFalse(data["secret_or_env_value_committed"])

    def test_expected_manager_files_are_indexed(self):
        data = self.import_data()
        features = {feature["feature_id"]: feature for feature in data["features"]}
        self.assertEqual(
            set(features),
            {"agentops-md", "research-md", "mistakes-md", "insultbench-md"},
        )
        self.assertEqual(features["agentops-md"]["counts"]["intake_record_rows"], 314)
        self.assertEqual(features["research-md"]["counts"]["research_index_rows"], 5)
        self.assertEqual(features["mistakes-md"]["counts"]["mistake_entry_count"], 13)
        self.assertEqual(features["insultbench-md"]["counts"]["lane_count"], 2)

    def test_hold_gates_prevent_old_rows_becoming_active_truth(self):
        data = self.import_data()
        holds = {item["feature_id"] for item in data["remaining_hold"]}
        self.assertEqual(
            holds,
            {"agentops-md", "research-md", "mistakes-md", "insultbench-md"},
        )
        for feature in data["features"]:
            self.assertIn("HOLD", feature["hold_gate"])
            self.assertFalse(feature["raw_content_committed"])
        self.assertEqual(data["aggregate_counts"]["raw_payloads_imported"], 0)
        self.assertEqual(data["aggregate_counts"]["secret_values_imported"], 0)


if __name__ == "__main__":
    unittest.main()
