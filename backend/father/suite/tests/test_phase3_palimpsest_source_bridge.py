from __future__ import annotations

import json
import unittest
from pathlib import Path

from suite.tests.paths import contract_path
from suite.walls.source_registry.palimpsest_bridge import (
    build_palimpsest_source_map,
    source_records_from_palimpsest_map,
)
from suite.walls.source_registry.registry import (
    SourceRegistryError,
    default_context_sources,
    excluded_default_context_sources,
)


class Phase3PalimpsestSourceBridgeTests(unittest.TestCase):
    def test_schema_defines_git_safe_bridge_fields(self):
        schema = json.loads(contract_path("palimpsest-source-map.schema.json").read_text())
        self.assertEqual(
            schema["required"],
            ["source_record_id", "palimpsest_source_id", "palimpsest_path_ref", "source_record"],
        )
        self.assertNotIn("raw_text", json.dumps(schema))

    def test_ready_internal_source_maps_to_default_excludable_record_contract(self):
        rows = build_palimpsest_source_map(
            [
                {
                    "id": "timeline-source",
                    "path": "palimpsest/sources/source-state-v1.json",
                    "privacy": "internal",
                    "status": "ready",
                    "lineage_refs": ["manifest:source-state-v1"],
                    "display_name": "Timeline source state",
                }
            ]
        )
        record = source_records_from_palimpsest_map(rows)[0]
        self.assertEqual(rows[0]["source_record_id"], record.source_record_id)
        self.assertEqual(record.source_type, "palimpsest_source")
        self.assertEqual(record.prompt_use_policy, "summary_only")
        self.assertEqual(record.exposure, "internal_only")
        self.assertFalse(record.manual_review_required)
        self.assertIn("palimpsest-source:timeline-source", record.lineage_refs)
        self.assertEqual(default_context_sources([record]), [record])

    def test_manual_partial_private_and_blocked_lanes_are_default_excluded(self):
        rows = build_palimpsest_source_map(
            [
                {"id": "manual-one", "path": "palimpsest/sources/manual.json", "privacy": "internal", "status": "manual"},
                {"id": "partial-one", "path": "palimpsest/sources/partial.json", "privacy": "internal", "status": "partial"},
                {"id": "private-one", "path": "palimpsest/inbox/private", "privacy": "private_default", "status": "ready"},
                {"id": "blocked-one", "path": "palimpsest/inbox/blocked", "privacy": "internal", "status": "blocked"},
            ]
        )
        records = source_records_from_palimpsest_map(rows)
        policies = {record.source_record_id: record.prompt_use_policy for record in records}
        self.assertIn("manual_review", policies.values())
        self.assertIn("private_no_prompt", policies.values())
        self.assertIn("blocked", policies.values())
        self.assertEqual(default_context_sources(records), [])
        self.assertEqual(len(excluded_default_context_sources(records)), 4)

    def test_ids_are_deterministic_and_sorted_without_reading_source_files(self):
        sources = [
            {"id": "z-source", "path": "palimpsest/sources/z.json", "privacy": "internal", "status": "ready"},
            {"id": "a-source", "path": "palimpsest/sources/a.json", "privacy": "internal", "status": "ready"},
        ]
        first = build_palimpsest_source_map(sources)
        second = build_palimpsest_source_map(list(reversed(sources)))
        self.assertEqual(first, second)
        self.assertEqual([row["source_record_id"] for row in first], sorted(row["source_record_id"] for row in first))

    def test_raw_text_payloads_are_rejected(self):
        with self.assertRaises(SourceRegistryError):
            build_palimpsest_source_map(
                [{"id": "bad", "path": "palimpsest/raw/bad.txt", "privacy": "internal", "status": "ready", "raw_text": "secret"}]
            )


if __name__ == "__main__":
    unittest.main()
