from __future__ import annotations

import json
import unittest

from suite.tests.paths import contract_path
from suite.walls.source_registry.policy import decide_source_policy
from suite.walls.source_registry.registry import SourceRecord


G5_APPROVAL = {
    "approval_event_id": "approval:p3-b03:ceo-raw-review",
    "work_item_id": "work:p3-b03",
    "project_id": "palimpsest",
    "reviewer_id": "pratik",
    "work_owner_id": "manager",
    "completed_by": "builder",
    "reviewed_at": "2026-05-31T00:30:00+05:30",
    "approval_ref": "approval:p3-b03:ceo-raw-review",
    "completion_event_id": "completion:p3-b03",
    "evidence_refs": ("review:p3-b03",),
    "decision": "approved",
    "gate": "G5",
    "ceo_gate": True,
    "reviewer_role": "ceo",
}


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


class Phase3SourcePolicyTests(unittest.TestCase):
    def test_schema_is_decision_only_and_git_safe(self):
        schema = json.loads(contract_path("source-policy-decision.schema.json").read_text())
        self.assertEqual(
            schema["required"],
            [
                "allowed",
                "denied_reason",
                "required_gate",
                "source_refs",
                "lineage_refs",
                "redaction_mode",
                "why_included",
            ],
        )
        schema_text = json.dumps(schema)
        self.assertNotIn("raw_text", schema_text)
        self.assertNotIn("content", schema_text)

    def test_default_context_allows_ready_internal_summary_with_refs_and_reason(self):
        record = source_record()
        decision = decide_source_policy([record], project_id="palimpsest", requested_use="default_context")
        self.assertTrue(decision.allowed)
        self.assertIsNone(decision.denied_reason)
        self.assertEqual(decision.source_refs, (record.source_record_id,))
        self.assertEqual(decision.lineage_refs, ("manifest:public",))
        self.assertEqual(decision.redaction_mode, "summary_only")
        self.assertIn("eligible for default_context", decision.why_included[0])

    def test_private_manual_and_blocked_sources_are_denied_by_default(self):
        private = source_record(
            source_record_id="source_palimpsest_private_001",
            privacy="private_default",
            prompt_use_policy="private_no_prompt",
            exposure="private_default",
        )
        manual = source_record(
            source_record_id="source_palimpsest_manual_001",
            prompt_use_policy="manual_review",
            sync_status="manual",
            manual_review_required=True,
        )
        blocked = source_record(
            source_record_id="source_palimpsest_blocked_001",
            privacy="blocked",
            prompt_use_policy="blocked",
            sync_status="blocked",
            exposure="blocked_public",
        )
        for record in (private, manual, blocked):
            decision = decide_source_policy([record], project_id="palimpsest", requested_use="default_context")
            self.assertFalse(decision.allowed)
            self.assertEqual(decision.required_gate, "G5")
            self.assertEqual(decision.denied_reason, "ceo_gate_required")
            self.assertEqual(decision.why_included, ())

    def test_raw_review_requires_ceo_g5_and_uses_raw_refs_only(self):
        record = source_record(privacy="private", prompt_use_policy="private_no_prompt", exposure="private_default")
        denied = decide_source_policy([record], project_id="palimpsest", requested_use="raw_review")
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.required_gate, "G5")
        self.assertEqual(denied.redaction_mode, "raw_ref_only")

        allowed = decide_source_policy(
            [record],
            approval_refs=[G5_APPROVAL],
            project_id="palimpsest",
            requested_use="raw_review",
        )
        self.assertTrue(allowed.allowed)
        self.assertEqual(allowed.required_gate, "G5")
        self.assertEqual(allowed.redaction_mode, "raw_ref_only")
        self.assertEqual(allowed.source_refs, (record.source_record_id,))

    def test_raw_review_rejects_partial_or_string_g5_approval_refs(self):
        record = source_record(privacy="private", prompt_use_policy="private_no_prompt", exposure="private_default")

        missing_decision = dict(G5_APPROVAL)
        missing_decision.pop("decision")
        missing_evidence = dict(G5_APPROVAL, evidence_refs=())

        for approval_ref in (missing_decision, missing_evidence, "G5 CEO approved"):
            with self.subTest(approval_ref=approval_ref):
                decision = decide_source_policy(
                    [record],
                    approval_refs=[approval_ref],
                    project_id="palimpsest",
                    requested_use="raw_review",
                )
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.denied_reason, "ceo_gate_required")

    def test_public_projection_does_not_use_switchboard_ad_hoc_privacy(self):
        public_record = source_record(
            source_record_id="source_palimpsest_public_002",
            privacy="public",
            prompt_use_policy="default_context",
            exposure="public_allowed",
        )
        internal_record = source_record(source_record_id="source_palimpsest_internal_002")
        self.assertTrue(
            decide_source_policy([public_record], project_id="palimpsest", requested_use="public_projection").allowed
        )
        decision = decide_source_policy([internal_record], project_id="palimpsest", requested_use="public_projection")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.denied_reason, "public_projection_requires_public_source")

    def test_project_mismatch_denies_supplied_records(self):
        record = source_record(project_id="switchboard")
        decision = decide_source_policy([record], project_id="palimpsest", requested_use="summary")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.denied_reason, "project_mismatch")

    def test_duplicate_source_refs_are_denied_and_schema_safe(self):
        record = source_record()
        duplicate = source_record()
        decision = decide_source_policy([record, duplicate], project_id="palimpsest", requested_use="summary")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.denied_reason, "duplicate_source_refs")
        self.assertEqual(decision.source_refs, (record.source_record_id,))


if __name__ == "__main__":
    unittest.main()
