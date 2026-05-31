from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from suite.tests.paths import contract_path
from suite.walls.git_gateway.gates import HumanGateRecord, validate_lane_transition
from suite.walls.git_gateway.transactions import GitTransaction


CREATED = "2026-05-31T00:00:00+05:30"
REPO = "Pratikreddy/suite"
ACCOUNT = "github_pratikreddy"


class Phase2GitLaneGateTests(unittest.TestCase):
    def transaction(self, **overrides):
        data = {
            "git_transaction_id": "git_txn_p2_b05_prev",
            "project_id": "suite",
            "repo": REPO,
            "account_id": ACCOUNT,
            "lane": "sync",
            "operation": "pull_bundle",
            "input_artifact_refs": ("source:plan:p2-b05",),
            "preflight_status": "passed",
            "exposure_status": "clean",
            "approval_ref": "approval:sync:p2-b05",
            "result_refs": ("artifact:pull-bundle:p2-b05", "evidence:exposure:p2-b05"),
            "created_at": CREATED,
        }
        data.update(overrides)
        return GitTransaction(**data)

    def gate(self, **overrides):
        data = {
            "gate_id": "human_gate_p2_b05",
            "status": "approved",
            "from_lane": "sync",
            "to_lane": "commit",
            "operation": "prepare_commit",
            "explicit": True,
            "approval_ref": "approval:human:p2-b05",
            "evidence_refs": ("review:p2-b05",),
            "created_at": CREATED,
        }
        data.update(overrides)
        return HumanGateRecord(**data)

    def test_contract_schema_captures_human_gate_fields(self):
        schema = json.loads(contract_path("git-human-gate.schema.json").read_text())
        for field in ("gate_id", "status", "from_lane", "to_lane", "operation", "explicit", "evidence_refs"):
            self.assertIn(field, schema["required"])
        self.assertEqual(schema["properties"]["status"]["enum"], ["not_requested", "approved", "pending", "blocked"])

    def test_sync_to_commit_requires_explicit_human_gate(self):
        decision = validate_lane_transition(
            previous_transaction=self.transaction(),
            requested_lane="commit",
            requested_operation="prepare_commit",
            evidence_refs=("evidence:source-review:p2-b05",),
        )
        self.assertEqual(decision.status, "requires_human_gate")
        allowed = validate_lane_transition(
            previous_transaction=self.transaction(),
            requested_lane="commit",
            requested_operation="prepare_commit",
            human_gate=self.gate(),
            evidence_refs=("evidence:source-review:p2-b05",),
        )
        self.assertEqual(allowed.status, "allowed")
        self.assertIn("artifact:pull-bundle:p2-b05", allowed.evidence_refs)
        self.assertIn("approval:human:p2-b05", allowed.evidence_refs)

    def test_sync_to_push_is_not_automatic(self):
        pending = validate_lane_transition(
            previous_transaction=self.transaction(),
            requested_lane="commit",
            requested_operation="push",
            human_gate=self.gate(operation="push", status="pending"),
            evidence_refs=("evidence:push-review:p2-b05",),
        )
        approved = validate_lane_transition(
            previous_transaction=self.transaction(),
            requested_lane="commit",
            requested_operation="push",
            human_gate=self.gate(operation="push"),
        )
        self.assertEqual((pending.status, approved.status), ("requires_human_gate", "allowed"))

    def test_commit_to_sync_requires_matching_gate(self):
        previous = self.transaction(lane="commit", operation="prepare_commit", result_refs=())
        decision = validate_lane_transition(
            previous_transaction=previous,
            requested_lane="sync",
            requested_operation="pull_bundle",
            human_gate=self.gate(from_lane="sync", to_lane="commit", operation="prepare_commit"),
        )
        self.assertEqual(decision.status, "requires_human_gate")
        matched = validate_lane_transition(
            previous_transaction=previous,
            requested_lane="sync",
            requested_operation="pull_bundle",
            human_gate=self.gate(from_lane="commit", to_lane="sync", operation="pull_bundle"),
        )
        self.assertEqual(matched.status, "allowed")

    def test_same_lane_read_only_inspection_remains_allowed(self):
        decision = validate_lane_transition(
            previous_transaction=self.transaction(operation="inspect_repo", result_refs=()),
            requested_lane="sync",
            requested_operation="inspect_repo",
            source_exposure_status="blocked",
            evidence_refs=("evidence:blocked-exposure",),
        )
        self.assertEqual(decision.status, "allowed")
        self.assertEqual(decision.reason, "same-lane read-only inspection allowed")

    def test_blocked_exposure_blocks_write_transition_without_named_override(self):
        base = {
            "previous_transaction": self.transaction(),
            "requested_lane": "commit",
            "requested_operation": "push",
            "human_gate": self.gate(operation="push"),
            "source_exposure_status": "blocked",
            "evidence_refs": ("evidence:blocked-secret",),
        }
        self.assertEqual(validate_lane_transition(**base).status, "blocked")
        self.assertEqual(
            validate_lane_transition(**{**base, "human_gate": self.gate(operation="push", override_name="ceo_secret_push_override")}).status,
            "allowed",
        )

    def test_invalid_request_or_gate_blocks_without_side_effects(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")), mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")), mock.patch("pathlib.Path.mkdir", side_effect=AssertionError("no mkdir")):
            bad_request = validate_lane_transition(
                previous_transaction=self.transaction(),
                requested_lane="commit",
                requested_operation="pull_bundle",
            )
            bad_gate = validate_lane_transition(
                previous_transaction=self.transaction(),
                requested_lane="commit",
                requested_operation="prepare_commit",
                human_gate={**self.gate().to_mapping(), "surprise": True},
            )
        self.assertEqual(bad_request.status, "blocked")
        self.assertEqual(bad_gate.status, "blocked")

    def test_sync_metadata_cannot_launder_write_claims(self):
        decision = validate_lane_transition(
            previous_transaction=self.transaction(metadata={"git_command": "push origin phase-1-build"}),
            requested_lane="sync",
            requested_operation="inspect_repo",
        )
        self.assertEqual(decision.status, "blocked")


if __name__ == "__main__":
    unittest.main()
