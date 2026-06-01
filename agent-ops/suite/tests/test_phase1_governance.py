from __future__ import annotations

import json
import unittest

from suite.walls.approval_ledger.ledger import (
    ApprovalEvent,
    ApprovalLedgerError,
    completion_projection_allowed,
    validate_approval_event,
)
from suite.walls.canonical_editor.adapter import CanonicalEditorError, EditCandidate, validate_edit
from suite.walls.projections.task_files import ProjectionError, build_projection_files, check_drift
from suite.walls.source_registry.registry import (
    SourceRecord,
    allowed_in_default_context,
    default_context_sources,
    excluded_default_context_sources,
    is_ai_source,
)
from suite.walls.work_ledger.ledger import CompletionEvent, WorkItem, WorkLedgerError, validate_work_item


CREATED = "2026-05-31T00:00:00+05:30"


class Phase1GovernanceTests(unittest.TestCase):
    def work_item(self, **overrides):
        data = {
            "work_item_id": "work_phase1_b01",
            "project_id": "suite",
            "owner": "manager",
            "source_record_id": "source_plan",
            "intent": "Build ledger schema",
            "status": "active",
            "approval_gate": "G2",
            "created_at": CREATED,
            "updated_at": CREATED,
        }
        data.update(overrides)
        return WorkItem(**data)

    def completion_event(self, **overrides):
        data = {
            "completion_event_id": "completion_phase1_b01",
            "work_item_id": "work_phase1_b01",
            "project_id": "suite",
            "completed_by": "builder",
            "completed_at": "2026-05-31T01:00:00+05:30",
            "summary": "Built ledger schema",
            "evidence_refs": ("commit:abc123",),
            "approval_status": "pending_review",
        }
        data.update(overrides)
        return CompletionEvent(**data)

    def approval_event(self, **overrides):
        data = {
            "approval_event_id": "approval_phase1_b01",
            "work_item_id": "work_phase1_b01",
            "project_id": "suite",
            "reviewer_id": "reviewer",
            "reviewer_role": "reviewer",
            "work_owner_id": "manager",
            "completed_by": "builder",
            "reviewed_at": "2026-05-31T01:30:00+05:30",
            "decision": "approved",
            "gate": "G4",
            "ceo_gate": False,
            "approval_ref": "review:abc123",
            "completion_event_id": "completion_phase1_b01",
            "evidence_refs": ("commit:abc123",),
        }
        data.update(overrides)
        return ApprovalEvent(**data)

    def source_record(self, **overrides):
        data = {
            "source_record_id": "source_public",
            "project_id": "suite",
            "source_type": "ai_conversation",
            "display_name": "Public summary source",
            "source_owner_id": "manager",
            "privacy": "internal",
            "prompt_use_policy": "summary_only",
            "sync_status": "ready",
            "exposure": "internal_only",
            "manual_review_required": False,
            "created_at": CREATED,
        }
        data.update(overrides)
        return SourceRecord(**data)

    def test_done_requires_approved_completion_evidence(self):
        item = self.work_item(status="approved_done", completion_event_id="completion_phase1_b01")
        pending_event = self.completion_event()
        with self.assertRaises(WorkLedgerError):
            validate_work_item(item, {pending_event.completion_event_id: pending_event})
        approved_event = self.completion_event(
            approval_status="approved",
            approval_event_id="approval_phase1_b01",
            reviewer_id="reviewer",
            approval_ref="review:abc123",
        )
        with self.assertRaises(WorkLedgerError):
            validate_work_item(item, {approved_event.completion_event_id: approved_event})
        approval = self.approval_event()
        validate_work_item(
            item,
            {approved_event.completion_event_id: approved_event},
            {approval.approval_event_id: approval},
        )

    def test_reviewer_independence_rejects_owner_and_builder(self):
        with self.assertRaises(ApprovalLedgerError):
            validate_approval_event(self.approval_event(reviewer_id="manager"))
        with self.assertRaises(ApprovalLedgerError):
            validate_approval_event(self.approval_event(reviewer_id="builder"))
        validate_approval_event(self.approval_event())

    def test_ceo_gate_is_explicit(self):
        with self.assertRaises(ApprovalLedgerError):
            validate_approval_event(self.approval_event(gate="G5", reviewer_role="reviewer", ceo_gate=False))
        with self.assertRaises(ApprovalLedgerError):
            validate_approval_event(self.approval_event(gate="G4", reviewer_role="ceo", ceo_gate=True))
        validate_approval_event(
            self.approval_event(gate="G5", reviewer_id="pratik", reviewer_role="ceo", ceo_gate=True)
        )

    def test_completion_projection_requires_approved_review(self):
        rejected = self.approval_event(decision="rejected", completion_event_id=None, evidence_refs=())
        validate_approval_event(rejected)
        self.assertFalse(completion_projection_allowed(rejected))
        self.assertTrue(completion_projection_allowed(self.approval_event()))

    def test_rejected_work_not_projected_to_completed(self):
        item = self.work_item(status="rejected")
        event = self.completion_event(approval_status="rejected")
        files = build_projection_files([item], [event])
        self.assertIn("No approved completion events.", files["tasks-completed.md"])
        self.assertNotIn("completion_phase1_b01", files["tasks-completed.md"])

    def test_task_list_omits_completed_rows(self):
        item = self.work_item(status="approved_done", completion_event_id="completion_phase1_b01")
        event = self.completion_event(
            approval_status="approved",
            approval_event_id="approval_phase1_b01",
            reviewer_id="reviewer",
            approval_ref="review:abc123",
        )
        files = build_projection_files([item], [event], [self.approval_event()])
        self.assertNotIn("work_phase1_b01: Build ledger schema", files["task-list.md"])
        self.assertIn("completion_phase1_b01", files["tasks-completed.md"])

    def test_completed_projection_requires_matching_approval_event(self):
        item = self.work_item(status="approved_done", completion_event_id="completion_phase1_b01")
        event = self.completion_event(
            approval_status="approved",
            approval_event_id="approval_phase1_b01",
            reviewer_id="reviewer",
            approval_ref="review:abc123",
        )
        files = build_projection_files([item], [event])
        self.assertIn("No approved completion events.", files["tasks-completed.md"])
        files = build_projection_files([item], [event], [self.approval_event()])
        self.assertIn("completion_phase1_b01", files["tasks-completed.md"])

    def test_task_list_json_metadata_matches_task_list_inputs(self):
        files = build_projection_files([self.work_item()], [self.completion_event()])
        companion = json.loads(files["task-list.json"])
        input_hash = next(line.split(": ", 1)[1] for line in files["task-list.md"].splitlines() if line.startswith("input_hash: "))
        self.assertEqual(companion["metadata"]["input_hash"], input_hash)
        self.assertEqual(companion["metadata"]["work_item_count"], 1)
        self.assertEqual(companion["metadata"]["completion_event_count"], 1)

    def test_completed_projection_revalidates_approval_evidence(self):
        item = self.work_item(status="approved_done", completion_event_id="completion_phase1_b01")
        forged_event = self.completion_event(approval_status="approved")
        with self.assertRaises(WorkLedgerError):
            build_projection_files([item], [forged_event])

    def test_projection_drift_check(self):
        expected = build_projection_files([self.work_item()], [])
        actual = dict(expected)
        actual["task-list.md"] += "manual edit\n"
        with self.assertRaises(ProjectionError):
            check_drift(expected, actual)

    def test_source_registry_default_context_filter(self):
        public_record = self.source_record()
        private_ai_record = self.source_record(
            source_record_id="source_ai_private",
            privacy="private_default",
            prompt_use_policy="manual_review",
            manual_review_required=True,
            exposure="private_default",
        )
        blocked_record = self.source_record(
            source_record_id="source_blocked",
            sync_status="blocked",
            prompt_use_policy="blocked",
        )
        self.assertTrue(allowed_in_default_context(public_record))
        self.assertFalse(allowed_in_default_context(private_ai_record))
        self.assertTrue(is_ai_source(private_ai_record))
        self.assertEqual(default_context_sources([blocked_record, private_ai_record, public_record]), [public_record])
        self.assertEqual(
            [record.source_record_id for record in excluded_default_context_sources([blocked_record, public_record])],
            ["source_blocked"],
        )

    def test_canonical_editor_path_secret_and_raw_guards(self):
        before = "## Source Language\n```text\nraw words\n```\n\nClean line\n"
        after = "## Source Language\n```text\nraw words\n```\n\nClean line updated\n"
        self.assertEqual(
            validate_edit(EditCandidate("suite/walls/work_ledger/ledger.py", before, after)),
            "suite/walls/work_ledger/ledger.py",
        )
        self.assertEqual(
            validate_edit(EditCandidate("suite/core/contracts/work-item.schema.json", "{}", "{\"type\":\"object\"}")),
            "suite/core/contracts/work-item.schema.json",
        )
        self.assertEqual(
            validate_edit(EditCandidate("suite/projections/generated/task-list.md", "", "generated\n")),
            "suite/projections/generated/task-list.md",
        )
        with self.assertRaises(CanonicalEditorError):
            validate_edit(EditCandidate("switchboard/switchboard/api.py", "", "unsafe"))
        for path in (
            "suite/projections/generated/arbitrary.py",
            "suite/core/contracts/arbitrary.py",
            "suite/walls/work_ledger/sidecar.md",
        ):
            with self.subTest(path=path):
                with self.assertRaises(CanonicalEditorError):
                    validate_edit(EditCandidate(path, "", ""))
        with self.assertRaises(CanonicalEditorError):
            validate_edit(EditCandidate("suite/walls/work_ledger/ledger.py", before, before.replace("raw words", "changed")))
        with self.assertRaises(CanonicalEditorError):
            validate_edit(EditCandidate("suite/walls/work_ledger/ledger.py", "", "sk-" + "x" * 24))


if __name__ == "__main__":
    unittest.main()
