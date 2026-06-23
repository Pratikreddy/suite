from __future__ import annotations

import json
import unittest
from pathlib import Path

from suite.tests.paths import contract_path
from suite.walls.source_registry.raw_preservation import build_raw_source_ref, validate_raw_source_ref
from suite.walls.source_registry.registry import SourceRegistryError


class Phase3RawWordPreservationTests(unittest.TestCase):
    def test_schema_is_git_safe_and_requires_manual_review_defaults(self):
        schema = json.loads(contract_path("raw-source-ref.schema.json").read_text())
        self.assertIn("raw_source_ref_id", schema["required"])
        self.assertIn("manual_review_required", schema["required"])
        self.assertNotIn("raw_text", schema["properties"])
        self.assertNotIn("content", schema["properties"])
        self.assertIn("content_hash", schema["properties"])
        self.assertEqual(schema["properties"]["prompt_use_policy"]["enum"], ["manual_review", "private_no_prompt", "blocked"])

    def test_supplied_text_emits_only_fingerprint_counts_and_refs(self):
        row = build_raw_source_ref(
            project_id="palimpsest",
            source_owner_id="pratik",
            supplied_text="first exact line\nsecond exact line",
            raw_storage_ref="private-archive:notes/apple-note-001.txt",
            created_at="2026-05-31T00:00:00+05:30",
        )
        self.assertTrue(row["raw_source_ref_id"].startswith("raw_palimpsest-notes_"))
        self.assertEqual(row["prompt_use_policy"], "private_no_prompt")
        self.assertTrue(row["manual_review_required"])
        self.assertEqual(row["raw_storage_ref"], "private-archive:notes/apple-note-001.txt")
        self.assertEqual(row["line_count"], 2)
        self.assertEqual(row["char_count"], 34)
        self.assertTrue(row["content_hash"].startswith("sha256:"))
        self.assertEqual(row["summary_ref"], "summary:pending-review")
        self.assertTrue(row["media_omitted"])
        self.assertNotIn("first exact line", json.dumps(row))
        self.assertNotIn("raw_text", row)
        self.assertNotIn("content", row)

    def test_external_ref_never_reads_or_requires_text(self):
        row = build_raw_source_ref(
            project_id="agent-ops",
            source_owner_id="pratik",
            external_ref="apple-notes-export-ref:note-42",
            prompt_use_policy="manual_review",
            lineage_refs=["plan:P3-B02"],
            created_at="2026-05-31T00:00:00+05:30",
        )
        self.assertEqual(row["raw_storage_ref"], "apple-notes-export-ref:note-42")
        self.assertEqual(row["prompt_use_policy"], "manual_review")
        self.assertNotIn("content_hash", row)
        self.assertIn("plan:P3-B02", row["lineage_refs"])

    def test_raw_payload_fields_are_rejected_from_emitted_mappings(self):
        row = build_raw_source_ref(
            project_id="palimpsest",
            source_owner_id="pratik",
            external_ref="private-archive:notes/ref",
            created_at="2026-05-31T00:00:00+05:30",
        )
        bad = dict(row)
        bad["raw_text"] = "private note words"
        with self.assertRaises(SourceRegistryError):
            validate_raw_source_ref(bad)

    def test_builder_context_requires_approved_summary_review(self):
        row = build_raw_source_ref(
            project_id="palimpsest",
            source_owner_id="pratik",
            external_ref="private-archive:notes/ref",
            created_at="2026-05-31T00:00:00+05:30",
        )
        with self.assertRaises(SourceRegistryError):
            validate_raw_source_ref(row, for_builder_context=True)
        approved = dict(row)
        approved["summary_review_status"] = "approved"
        with self.assertRaises(SourceRegistryError):
            validate_raw_source_ref(approved, for_builder_context=True)
        approved["summary_ref"] = "summary:reviewed:note-42"
        validate_raw_source_ref(approved, for_builder_context=True)

    def test_public_prompt_context_is_not_allowed_for_raw_notes(self):
        with self.assertRaises(SourceRegistryError):
            build_raw_source_ref(
                project_id="palimpsest",
                source_owner_id="pratik",
                external_ref="private-archive:notes/ref",
                privacy="public",
            )
        with self.assertRaises(SourceRegistryError):
            build_raw_source_ref(
                project_id="palimpsest",
                source_owner_id="pratik",
                external_ref="private-archive:notes/ref",
                prompt_use_policy="default_context",
            )


if __name__ == "__main__":
    unittest.main()
