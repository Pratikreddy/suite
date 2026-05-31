from __future__ import annotations

import unittest
from unittest import mock

from suite.walls.approval_ledger.action_gates import decide_action_gate
from switchboard.approval_adapter import decide_switchboard_action


CREATED = "2026-05-31T00:00:00+05:30"


class Phase4SwitchboardApprovalGateTests(unittest.TestCase):
    def work_item(self, **overrides):
        data = {"work_item_id": "work_p4_b05", "project_id": "switchboard", "owner": "manager", "approval_gate": "G4", "completion_event_id": "completion_p4_b05", "evidence_refs": ("work-ledger:p4-b05",)}
        data.update(overrides)
        return data

    def completion_event(self, **overrides):
        data = {"completion_event_id": "completion_p4_b05", "work_item_id": "work_p4_b05", "project_id": "switchboard", "completed_by": "builder-ada", "completed_at": CREATED, "summary": "Approval gates implemented", "evidence_refs": ("test:p4-b05",)}
        data.update(overrides)
        return data

    def approval_event(self, **overrides):
        data = {"approval_event_id": "approval_p4_b05", "work_item_id": "work_p4_b05", "project_id": "switchboard", "reviewer_id": "reviewer-noether", "reviewer_role": "reviewer", "work_owner_id": "manager", "completed_by": "builder-ada", "reviewed_at": CREATED, "decision": "approved", "gate": "G4", "ceo_gate": False, "approval_ref": "approval:p4-b05", "completion_event_id": "completion_p4_b05", "evidence_refs": ("review:p4-b05",)}
        data.update(overrides)
        return data

    def action(self, **overrides):
        data = {"action_id": "action:p4-b05:completion", "action_type": "completion", "operation": "expose_completion", "project_id": "switchboard", "work_item_id": "work_p4_b05", "completion_event_id": "completion_p4_b05", "evidence_refs": ("switchboard:action:p4-b05",)}
        data.update(overrides)
        return data

    def decide(self, **overrides):
        args = {
            "action_request": self.action(),
            "work_item": self.work_item(),
            "completion_event": self.completion_event(),
            "approval_event": self.approval_event(),
        }
        args.update(overrides)
        return decide_action_gate(**args)

    def test_completion_exposure_requires_independent_reviewer_and_returns_decision_fields(self):
        decision = self.decide()
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.blocked)
        self.assertEqual(decision.required_gate, "G4")
        self.assertEqual(decision.approval_ref, "approval:p4-b05")
        self.assertEqual(decision.reviewer_id, "reviewer-noether")
        self.assertIn("test:p4-b05", decision.evidence_refs)
        self.assertIn("review:p4-b05", decision.evidence_refs)
        self.assertEqual(decision.to_mapping()["blocked"], False)

    def test_manager_or_builder_self_review_blocks_completion(self):
        owner_review = self.decide(approval_event=self.approval_event(reviewer_id="manager"))
        builder_review = self.decide(approval_event=self.approval_event(reviewer_id="builder-ada"))
        self.assertTrue(owner_review.blocked)
        self.assertIn("independent", owner_review.reason)
        self.assertTrue(builder_review.blocked)
        self.assertIn("independent", builder_review.reason)

    def test_g5_actions_require_ceo_approval(self):
        action = self.action(action_type="destructive", operation="permanent_delete")
        non_ceo = self.decide(action_request=action, approval_event=self.approval_event(gate="G5", ceo_gate=True))
        ceo = self.decide(action_request=action, approval_event=self.approval_event(reviewer_id="pratik", reviewer_role="ceo", gate="G5", ceo_gate=True))
        self.assertTrue(non_ceo.blocked)
        self.assertIn("reviewer_role=ceo", non_ceo.reason)
        self.assertTrue(ceo.allowed)
        self.assertEqual(ceo.required_gate, "G5")

    def test_git_source_and_destructive_actions_fail_closed_without_approval(self):
        for action_type, operation, gate in (
            ("git_write", "push", "G4"),
            ("source_expansion", "broad_source_crawl", "G5"),
            ("destructive", "repo_delete", "G5"),
        ):
            decision = self.decide(action_request=self.action(action_type=action_type, operation=operation), approval_event=None)
            self.assertTrue(decision.blocked)
            self.assertEqual(decision.required_gate, gate)
            self.assertEqual(decision.reason, "approval_event is required")

    def test_protected_actions_cannot_downgrade_required_gate(self):
        for action_type, operation, gate in (
            ("git_write", "push", "G4"),
            ("source_expansion", "broad_source_crawl", "G5"),
            ("destructive", "repo_delete", "G5"),
            ("git_write", "repo_delete", "G5"),
            ("completion", "repo_delete", "G5"),
            ("completion", "broad_source_crawl", "G5"),
        ):
            decision = self.decide(
                action_request=self.action(action_type=action_type, operation=operation, required_gate="G0"),
                approval_event=self.approval_event(gate="G0"),
            )
            self.assertTrue(decision.blocked)
            self.assertEqual(decision.required_gate, gate)

    def test_git_policy_blocks_write_even_with_valid_approval(self):
        decision = self.decide(
            action_request=self.action(action_type="git_write", operation="push"),
            git_policy_decisions={"status": "blocked", "evidence_refs": ("git-policy:blocked",)},
        )
        self.assertTrue(decision.blocked)
        self.assertEqual(decision.reason, "git policy blocks action")
        self.assertIn("git-policy:blocked", decision.evidence_refs)

    def test_switchboard_adapter_is_thin_and_no_io(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
            with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
                with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                    decision = decide_switchboard_action(
                        action_request=self.action(action_type="source_expansion", operation="broad_source_crawl"),
                        work_item=self.work_item(),
                        completion_event=self.completion_event(),
                        approval_event=self.approval_event(reviewer_id="pratik", reviewer_role="ceo", gate="G5", ceo_gate=True),
                        source_policy_decisions={"status": "approved", "policy_ref": "source-policy:p4-b05"},
                    )
        self.assertTrue(decision.allowed)
        self.assertIn("source-policy:p4-b05", decision.evidence_refs)

    def test_unknown_actions_and_bypass_shaped_fields_block(self):
        unknown = self.decide(action_request=self.action(action_type="read", operation="inspect"))
        bypass = self.decide(action_request={**self.action(), "bypass_approval": True})
        self.assertTrue(unknown.blocked)
        self.assertEqual(unknown.reason, "unsupported Switchboard action")
        self.assertTrue(bypass.blocked)
        self.assertIn("unknown fields", bypass.reason)


if __name__ == "__main__":
    unittest.main()
