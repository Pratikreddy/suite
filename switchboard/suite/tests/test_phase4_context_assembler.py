from __future__ import annotations

import json
import unittest
from unittest import mock

from suite.tests.paths import contract_path
from suite.walls.context_assembler.assembler import assemble_context_packet
from suite.walls.source_registry.policy import SourcePolicyDecision
from switchboard.context_adapter import build_context_packet_from_evidence


class Phase4ContextAssemblerTests(unittest.TestCase):
    def work_item(self):
        return {
            "work_item_id": "work:p4-b02",
            "project_id": "switchboard",
            "status": "active",
            "intent": "Build dynamic project injection context assembler",
            "approval_gate": "P4-B02-only",
            "source_record_id": "source:ceo-p4",
            "evidence_refs": ("work-ledger:p4-b02",),
        }

    def decisions(self):
        return (
            {
                "source_record_id": "public-plan",
                "project_id": "switchboard",
                "privacy": "internal",
                "prompt_use_policy": "summary_only",
                "summary_ref": "summary:public-plan",
                "policy_ref": "p3-b03:public-plan",
                "why_included": "active project source policy allows summary reference",
            },
            {
                "source_record_id": "private-note",
                "project_id": "switchboard",
                "privacy": "private",
                "prompt_use_policy": "manual_review",
                "summary_ref": "summary:private-note",
                "approval_ref": "approval:private-note",
                "approved_for_context": True,
            },
            {
                "source_record_id": "blocked-raw",
                "project_id": "switchboard",
                "privacy": "blocked",
                "prompt_use_policy": "blocked",
                "raw_storage_ref": "palimpsest:raw:file",
            },
            {
                "source_record_id": "other-project",
                "project_id": "palimpsest",
                "privacy": "internal",
                "prompt_use_policy": "default_context",
            },
        )

    def approvals(self):
        return (
            {
                "approval_event_id": "approval-event:private-note",
                "work_item_id": "work:p4-b02",
                "project_id": "switchboard",
                "reviewer_id": "reviewer:p4-b02",
                "reviewer_role": "reviewer",
                "work_owner_id": "manager",
                "completed_by": "builder",
                "reviewed_at": "2026-05-31T23:00:00+05:30",
                "decision": "approved",
                "gate": "G4",
                "ceo_gate": False,
                "approval_ref": "approval:private-note",
                "completion_event_id": "completion:p4-b02",
                "evidence_refs": ("review:p4-b02",),
            },
        )

    def packet(self, **overrides):
        args = {
            "project_id": "switchboard",
            "active_work_item": self.work_item(),
            "bric_id": "P4-B02",
            "source_policy_decisions": self.decisions(),
            "approval_records": self.approvals(),
            "complaint_pattern_summaries": ({"pattern_id": "complaint:scope-drift", "summary_ref": "summary:complaint-scope", "count": 3},),
            "mistake_guardrail_refs": ("MISTAKES.md#scope", "AGENT_OPS.md#freeze"),
            "budget_tier": "standard",
        }
        args.update(overrides)
        return assemble_context_packet(**args)

    def test_schema_declares_reference_only_not_durable_truth(self):
        schema = json.loads(contract_path("context-packet.schema.json").read_text())
        self.assertEqual(schema["properties"]["durable_truth"]["const"], False)
        self.assertEqual(schema["properties"]["privacy"]["properties"]["raw_text_included"]["const"], False)
        self.assertIn("omitted_sources", schema["required"])

    def test_assembles_deterministic_reference_packet(self):
        first = self.packet()
        second = self.packet()
        self.assertEqual(first, second)
        self.assertFalse(first["durable_truth"])
        self.assertEqual(first["privacy"]["mode"], "reference_only_redacted")
        self.assertEqual(first["generated"]["input_fingerprint"], second["generated"]["input_fingerprint"])
        self.assertEqual([row["source_ref"] for row in first["source_refs"]], ["source:private-note", "source:public-plan"])
        self.assertIn("approval:private-note", first["approval_refs"])

    def test_blocks_private_without_explicit_approval_and_never_injects_raw_text(self):
        packet = self.packet(approval_records=())
        included = {row["source_ref"] for row in packet["source_refs"]}
        omitted = {row["source_ref"]: row["reason"] for row in packet["omitted_sources"]}
        self.assertNotIn("source:private-note", included)
        self.assertEqual(omitted["source:private-note"], "private_requires_explicit_approval")
        self.assertEqual(omitted["source:blocked-raw"], "blocked_source")
        self.assertNotIn("palimpsest:raw:file", json.dumps(packet, sort_keys=True))

    def test_partial_approval_records_do_not_unlock_private_context(self):
        missing_decision = dict(self.approvals()[0])
        missing_decision.pop("decision")
        missing_evidence = dict(self.approvals()[0], evidence_refs=())
        for approval_record in (missing_decision, missing_evidence):
            with self.subTest(approval_record=approval_record):
                packet = self.packet(approval_records=(approval_record,))
                included = {row["source_ref"] for row in packet["source_refs"]}
                omitted = {row["source_ref"]: row["reason"] for row in packet["omitted_sources"]}
                self.assertNotIn("source:private-note", included)
                self.assertEqual(omitted["source:private-note"], "private_requires_explicit_approval")

    def test_budget_tier_limits_sources_and_patterns(self):
        packet = self.packet(
            budget_tier="tiny",
            source_policy_decisions=(
                {"source_record_id": "a", "project_id": "switchboard", "privacy": "internal", "prompt_use_policy": "default_context", "policy_ref": "p:a"},
                {"source_record_id": "b", "project_id": "switchboard", "privacy": "internal", "prompt_use_policy": "default_context", "policy_ref": "p:b"},
                {"source_record_id": "c", "project_id": "switchboard", "privacy": "internal", "prompt_use_policy": "default_context", "policy_ref": "p:c"},
            ),
            complaint_pattern_summaries=(
                {"pattern_id": "p1", "summary_ref": "s1"},
                {"pattern_id": "p2", "summary_ref": "s2"},
            ),
        )
        self.assertEqual([row["source_ref"] for row in packet["source_refs"]], ["source:a", "source:b"])
        self.assertEqual(packet["omitted_sources"][0]["reason"], "budget_limit")
        self.assertEqual([row["pattern_id"] for row in packet["complaint_patterns"]], ["p1"])

    def test_included_sources_need_evidence_refs(self):
        packet = self.packet(source_policy_decisions=({"source_record_id": "no-evidence", "project_id": "switchboard", "privacy": "internal", "prompt_use_policy": "default_context"},))
        self.assertEqual(packet["source_refs"], [])
        self.assertEqual(packet["omitted_sources"][0]["reason"], "source_evidence_ref_required")

    def test_accepts_p3_source_policy_decision_mapping(self):
        decision = SourcePolicyDecision(
            allowed=True,
            denied_reason=None,
            required_gate=None,
            source_refs=("source_palimpsest_public_001",),
            lineage_refs=("manifest:public",),
            redaction_mode="summary_only",
            why_included=("source_palimpsest_public_001: eligible for default_context by source registry policy",),
        ).to_mapping()

        packet = self.packet(source_policy_decisions=(decision,), approval_records=())

        self.assertEqual(
            packet["source_refs"],
            [
                {
                    "source_ref": "source_palimpsest_public_001",
                    "why_included": "source_palimpsest_public_001: eligible for default_context by source registry policy",
                    "privacy": "unknown",
                    "redaction_mode": "summary_only",
                    "lineage_refs": ["manifest:public"],
                }
            ],
        )
        self.assertEqual(packet["omitted_sources"], [])

    def test_denied_p3_source_policy_decision_is_omitted(self):
        denied = SourcePolicyDecision(
            allowed=False,
            denied_reason="ceo_gate_required",
            required_gate="G5",
            source_refs=("source_palimpsest_private_001",),
            lineage_refs=("manifest:private",),
            redaction_mode="summary_ref_only",
            why_included=(),
        ).to_mapping()

        packet = self.packet(source_policy_decisions=(denied,), approval_records=())

        self.assertEqual(packet["source_refs"], [])
        self.assertEqual(
            packet["omitted_sources"],
            [
                {
                    "source_ref": "source_palimpsest_private_001",
                    "reason": "ceo_gate_required",
                    "privacy": "unknown",
                }
            ],
        )

    def test_switchboard_adapter_is_thin_and_no_io(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    packet = build_context_packet_from_evidence(
                        project_id="switchboard",
                        active_work_item=self.work_item(),
                        bric_id="P4-B02",
                        source_policy_decisions=self.decisions(),
                        approval_records=self.approvals(),
                        complaint_pattern_summaries=(),
                        mistake_guardrail_refs=(),
                    )
        self.assertEqual(packet, self.packet(complaint_pattern_summaries=(), mistake_guardrail_refs=()))


if __name__ == "__main__":
    unittest.main()
