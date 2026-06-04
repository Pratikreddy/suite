from __future__ import annotations

import json
import unittest
from pathlib import Path


IMPORT_PATH = (
    Path(__file__).resolve().parents[3]
    / "sysdocs"
    / "documentation"
    / "imports"
    / "2026-06-01-palimpsest-timeline-project-tree-import.json"
)


class PalimpsestTimelineProjectTreeImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.payload = json.loads(IMPORT_PATH.read_text())

    def test_import_has_expected_features_and_counts(self) -> None:
        features = {feature["feature_id"]: feature for feature in self.payload["features"]}
        self.assertEqual(set(features), {"palimpsest-timeline", "palimpsest-project-tree"})
        self.assertEqual(features["palimpsest-timeline"]["counts"]["timeline_records_jsonl_rows"], 5)
        self.assertEqual(features["palimpsest-timeline"]["counts"]["source_state_sources"], 18)
        self.assertEqual(features["palimpsest-project-tree"]["counts"]["project_catalog_rows"], 15)
        self.assertEqual(features["palimpsest-project-tree"]["counts"]["filesystem_inventory_entries"], 24706)
        self.assertEqual(self.payload["aggregate_counts"]["metadata_rows_or_entries_counted"], 24831)

    def test_ui_stays_hold_until_private_rows_are_promoted(self) -> None:
        self.assertEqual(self.payload["aggregate_counts"]["ui_go"], 0)
        self.assertEqual(self.payload["aggregate_counts"]["ui_hold"], 2)
        self.assertTrue(all(feature["ui_gate"] == "HOLD" for feature in self.payload["features"]))

    def test_import_excludes_raw_payloads_and_private_text(self) -> None:
        self.assertFalse(self.payload["raw_payload_committed"])
        self.assertFalse(self.payload["screenshots_or_media_committed"])
        self.assertFalse(self.payload["private_record_text_committed"])
        text = json.dumps(self.payload).lower()
        forbidden = ["raw_text", "transcript_text", "screenshot_path", "message_text", "chat_text"]
        for token in forbidden:
            self.assertNotIn(token, text)

    def test_source_refs_are_hash_or_count_only(self) -> None:
        for feature in self.payload["features"]:
            for source in feature["source_status"]:
                self.assertIn(source["imported"], {"counts_only", "schema_ref_only", "allowlist_counts_only", "status_counts_only", "path_hash_only", "timeline_item_count_only", "table_counts_only", "count_only", "manifest_counts_only"})
                self.assertNotIn("content", source)
                self.assertNotIn("records", source)


if __name__ == "__main__":
    unittest.main()
