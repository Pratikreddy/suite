from __future__ import annotations

import json
import unittest
from pathlib import Path


IMPORT_PATH = (
    Path(__file__).resolve().parents[3]
    / "sysdocs"
    / "documentation"
    / "imports"
    / "2026-06-01-palimpsest-lineage-privacy-health-import.json"
)


class PalimpsestLineagePrivacyHealthImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.payload = json.loads(IMPORT_PATH.read_text())

    def test_import_has_expected_metadata_counts(self) -> None:
        counts = self.payload["aggregate_counts"]
        self.assertEqual(counts["source_state_sources"], 18)
        self.assertEqual(counts["metadata_sources_accepted"], 12)
        self.assertEqual(counts["metadata_sources_rejected_or_blocked"], 5)
        self.assertEqual(counts["metadata_sources_pending"], 1)
        self.assertEqual(counts["label_catalog_inbox_files_counted"], 45)
        self.assertEqual(counts["local_media_candidate_files_counted"], 1304)

    def test_taxonomy_and_ui_remain_hold(self) -> None:
        self.assertEqual(self.payload["taxonomy_status"], "HOLD")
        self.assertEqual(self.payload["aggregate_counts"]["ui_go"], 0)
        self.assertEqual(self.payload["aggregate_counts"]["ui_hold"], 1)
        self.assertGreater(self.payload["aggregate_counts"]["taxonomy_hold_sources"], 0)

    def test_import_excludes_private_payload_classes(self) -> None:
        proof = self.payload["raw_secret_exclusion_proof"]
        self.assertFalse(proof["raw_payloads_imported"])
        self.assertFalse(proof["private_record_text_imported"])
        self.assertFalse(proof["notes_or_private_conversation_imported"])
        self.assertFalse(proof["media_imported"])
        self.assertFalse(proof["credentials_imported"])
        self.assertFalse(proof["rows_embedded"])

    def test_no_row_payload_keys_are_embedded(self) -> None:
        text = json.dumps(self.payload).lower()
        forbidden = [
            "raw" + "_text",
            "transcript" + "_text",
            "message" + "_text",
            "chat" + "_text",
            "cookie" + "_value",
            "secret" + "_value",
        ]
        for token in forbidden:
            self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
