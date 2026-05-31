from __future__ import annotations

import json
import unittest

from suite.tests.paths import contract_path
from suite.walls.source_registry.reconcile import build_source_reconciliation_report
from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError


def source_record(**overrides: object) -> SourceRecord:
    values = {
        "source_record_id": "source_palimpsest_alpha_001",
        "project_id": "palimpsest",
        "source_type": "palimpsest_source",
        "display_name": "Alpha",
        "source_owner_id": "palimpsest",
        "privacy": "internal",
        "prompt_use_policy": "summary_only",
        "sync_status": "ready",
        "exposure": "internal_only",
        "manual_review_required": False,
        "created_at": "2026-05-31T00:00:00+05:30",
        "summary_ref": "summary:alpha",
        "lineage_refs": ("manifest:alpha",),
    }
    values.update(overrides)
    return SourceRecord(**values)


class Phase3SourceReconciliationTests(unittest.TestCase):
    def test_schema_is_report_only_and_ref_safe(self):
        schema = json.loads(contract_path("source-reconciliation.schema.json").read_text())
        self.assertEqual(schema["properties"]["generator"]["properties"]["bric_id"]["const"], "P3-B07")
        schema_text = json.dumps(schema)
        self.assertNotIn("raw_text", schema_text)
        self.assertNotIn("content", schema_text)
        self.assertNotIn("transcript", schema_text)

    def test_report_reconciles_counts_refs_lineage_and_hash(self):
        record = source_record()
        report = build_source_reconciliation_report(
            source_records=[record],
            ai_ingest_manifests=[
                {
                    "counts": {"discovered": 1, "parsed": 1, "rejected": 0, "blocked": 0, "ingested": 1},
                    "source_refs": [record.source_record_id],
                    "lineage_refs": ["ai-manifest:alpha"],
                }
            ],
            complaint_pattern_records=[
                {
                    "pattern_id": "privacy-guard",
                    "source_refs": [record.source_record_id],
                    "raw_source_refs": ["raw:alpha"],
                    "manifest_refs": ["complaints:alpha"],
                }
            ],
            retrieval_rows=[
                {
                    "source_record_id": record.source_record_id,
                    "source_refs": [record.source_record_id],
                    "lineage_refs": ["retrieval:alpha"],
                    "eligible": True,
                }
            ],
            input_refs=["input:source-map", "input:retrieval"],
        )
        self.assertEqual(report["generator"]["bric_id"], "P3-B07")
        self.assertEqual(report["counts"]["sources_total"], 1)
        self.assertEqual(report["counts"]["sources_accepted"], 1)
        self.assertEqual(report["counts"]["by_source_type"], {"palimpsest_source": 1})
        self.assertEqual(report["counts"]["by_privacy"], {"internal": 1})
        self.assertEqual(report["counts"]["by_prompt_use_policy"], {"summary_only": 1})
        self.assertEqual(report["missing_refs"], [])
        self.assertEqual(report["stale_refs"], [])
        self.assertEqual(report["blockers"], [])
        self.assertIn("raw:alpha", report["lineage_refs"])
        self.assertRegex(report["input_hash"], r"^sha256:[a-f0-9]{64}$")
        self.assertNotIn("raw_text", json.dumps(report))

    def test_missing_refs_and_stale_refs_are_explicit_blockers(self):
        report = build_source_reconciliation_report(
            source_records=[source_record(), source_record(source_record_id="source_palimpsest_stale_001")],
            retrieval_rows=[
                {
                    "source_record_id": "source_palimpsest_missing_001",
                    "source_refs": ["source_palimpsest_missing_001"],
                    "lineage_refs": ["retrieval:missing"],
                    "eligible": False,
                }
            ],
        )
        self.assertEqual(report["missing_refs"], ["source_palimpsest_missing_001"])
        self.assertEqual(report["stale_refs"], ["source_palimpsest_alpha_001", "source_palimpsest_stale_001"])
        self.assertIn("missing_source_refs", report["blockers"])
        self.assertEqual(report["counts"]["retrieval"]["blocked"], 1)

    def test_invalid_duplicate_and_raw_inputs_are_rejected_without_raw_echo(self):
        report = build_source_reconciliation_report(
            source_records=[
                source_record(),
                source_record(),
                {"source_record_id": "source_bad", "raw_text": "secret"},
            ],
            source_maps=[{"source_record": {"source_record_id": "source_map_bad"}}],
        )
        reasons = [item["reason"] for item in report["rejects"]]
        self.assertIn("duplicate_source_record_id", reasons)
        self.assertTrue(any("raw content field is not allowed" in reason for reason in reasons))
        self.assertEqual(
            report["counts"]["sources_total"],
            report["counts"]["sources_accepted"] + report["counts"]["sources_rejected"],
        )
        self.assertNotIn("secret", json.dumps(report))

    def test_raw_payload_in_manifest_is_blocked(self):
        for key, value in {"messages": ["raw"], "raw_text": ""}.items():
            with self.assertRaises(SourceRegistryError):
                build_source_reconciliation_report(source_records=[source_record()], ai_ingest_manifests=[{"source_refs": ["source_palimpsest_alpha_001"], key: value}])


if __name__ == "__main__":
    unittest.main()
