from __future__ import annotations

import json
import unittest

from suite.tests.paths import contract_path
from suite.walls.source_registry.palimpsest_rag_policy import (
    build_retrieval_eligibility_rows,
    build_retrieval_manifest,
)
from suite.walls.source_registry.policy import SourcePolicyDecision
from suite.walls.source_registry.registry import SourceRecord, SourceRegistryError


def source_record(**overrides: object) -> SourceRecord:
    values = {
        "source_record_id": "source_palimpsest_public_001",
        "project_id": "palimpsest",
        "source_type": "palimpsest_source",
        "display_name": "Public source",
        "source_owner_id": "palimpsest",
        "privacy": "internal",
        "prompt_use_policy": "summary_only",
        "sync_status": "ready",
        "exposure": "internal_only",
        "manual_review_required": False,
        "created_at": "2026-05-31T00:00:00+05:30",
        "uri": "palimpsest://source/public",
        "raw_storage_ref": "palimpsest-ref:sources/public.json",
        "summary_ref": "summary:public",
        "lineage_refs": ("manifest:public",),
    }
    values.update(overrides)
    return SourceRecord(**values)


def decision(**overrides: object) -> SourcePolicyDecision:
    values = {
        "allowed": True,
        "denied_reason": None,
        "required_gate": None,
        "source_refs": ("source_palimpsest_public_001",),
        "lineage_refs": ("manifest:public",),
        "redaction_mode": "summary_only",
        "why_included": ("source_palimpsest_public_001: eligible for summary",),
    }
    values.update(overrides)
    return SourcePolicyDecision(**values)


class Phase3PalimpsestRagAdapterTests(unittest.TestCase):
    def test_schema_is_redacted_retrieval_only(self):
        schema = json.loads(contract_path("retrieval-eligibility.schema.json").read_text())
        self.assertEqual(schema["properties"]["generator"]["properties"]["bric_id"]["const"], "P3-B06")
        schema_text = json.dumps(schema)
        self.assertNotIn("raw_text", schema_text)
        self.assertNotIn("content", schema_text)
        self.assertNotIn("chunk", schema_text)

    def test_allowed_summary_source_emits_eligible_row_without_raw_fields(self):
        record = source_record()
        row = build_retrieval_eligibility_rows([record], [decision()])[0]
        self.assertTrue(row["eligible"])
        self.assertIsNone(row["blocked_reason"])
        self.assertEqual(row["source_refs"], [record.source_record_id])
        self.assertEqual(row["lineage_refs"], ["manifest:public"])
        self.assertEqual(row["summary_ref"], "summary:public")
        self.assertEqual(row["generator"]["bric_id"], "P3-B06")
        row_text = json.dumps(row)
        self.assertNotIn("raw_text", row_text)
        self.assertNotIn("content", row_text)

    def test_private_or_default_denied_policy_stays_blocked(self):
        private = source_record(
            source_record_id="source_palimpsest_private_001",
            privacy="private_default",
            prompt_use_policy="private_no_prompt",
            exposure="private_default",
        )
        denied = decision(
            allowed=False,
            denied_reason="ceo_gate_required",
            required_gate="G5",
            source_refs=("source_palimpsest_private_001",),
            redaction_mode="summary_ref_only",
        )
        row = build_retrieval_eligibility_rows([private], [denied])[0]
        self.assertFalse(row["eligible"])
        self.assertEqual(row["blocked_reason"], "ceo_gate_required")
        self.assertEqual(row["policy_decision"]["required_gate"], "G5")

    def test_policy_allowed_source_still_requires_summary_ref(self):
        record = source_record(summary_ref=None)
        row = build_retrieval_eligibility_rows([record], [decision()])[0]
        self.assertFalse(row["eligible"])
        self.assertEqual(row["blocked_reason"], "summary_ref_required")

    def test_raw_review_decision_is_not_retrieval_safe(self):
        raw_decision = decision(redaction_mode="raw_ref_only")
        row = build_retrieval_eligibility_rows([source_record()], [raw_decision])[0]
        self.assertFalse(row["eligible"])
        self.assertEqual(row["blocked_reason"], "redaction_mode_not_retrieval_safe")

    def test_manifest_counts_and_refs_are_redacted(self):
        allowed = source_record()
        blocked = source_record(source_record_id="source_palimpsest_blocked_001", sync_status="blocked")
        manifest = build_retrieval_manifest(
            [blocked, allowed],
            [
                decision(),
                decision(
                    allowed=False,
                    denied_reason="blocked_source",
                    source_refs=("source_palimpsest_blocked_001",),
                ),
            ],
        )
        self.assertEqual(manifest["row_count"], 2)
        self.assertEqual(manifest["eligible_count"], 1)
        self.assertEqual(manifest["blocked_count"], 1)
        self.assertEqual(manifest["source_refs"], ["source_palimpsest_blocked_001", "source_palimpsest_public_001"])
        self.assertNotIn("raw_text", json.dumps(manifest))

    def test_duplicate_policy_decisions_are_rejected(self):
        with self.assertRaises(SourceRegistryError):
            build_retrieval_eligibility_rows([source_record()], [decision(), decision()])


if __name__ == "__main__":
    unittest.main()
