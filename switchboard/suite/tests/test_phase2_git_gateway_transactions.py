from __future__ import annotations

import json
import unittest
from pathlib import Path

from suite.tests.paths import contract_path
from suite.walls.git_gateway.transactions import GitTransaction, GitTransactionError, validate_git_transaction


CREATED = "2026-05-31T00:00:00+05:30"


class Phase2GitGatewayTransactionTests(unittest.TestCase):
    def transaction(self, **overrides):
        data = {
            "git_transaction_id": "git_txn_p2_b01",
            "project_id": "suite",
            "repo": "Pratikreddy/suite",
            "account_id": "github_pratikreddy",
            "lane": "sync",
            "operation": "pull_bundle",
            "input_artifact_refs": ("source:plan:p2-b01",),
            "preflight_status": "passed",
            "exposure_status": "clean",
            "approval_ref": "approval:p2-b01",
            "result_refs": ("artifact:pull-bundle:p2-b01",),
            "created_at": CREATED,
        }
        data.update(overrides)
        return GitTransaction(**data)

    def test_contract_schema_requires_account_lane_and_approval(self):
        schema = json.loads(contract_path("git-transaction.schema.json").read_text())
        self.assertIn("account_id", schema["required"])
        self.assertIn("lane", schema["required"])
        self.assertIn("approval_ref", schema["required"])
        for field in ("account_id", "lane", "approval_ref"):
            data = self.transaction(**{field: ""})
            with self.assertRaises(GitTransactionError):
                validate_git_transaction(data)
        with self.assertRaises(GitTransactionError):
            validate_git_transaction(self.transaction(input_artifact_refs=()))

    def test_lane_enum_enforced(self):
        with self.assertRaises(GitTransactionError):
            validate_git_transaction(self.transaction(lane="pull"))
        validate_git_transaction(self.transaction(lane="sync", operation="pull_bundle"))
        validate_git_transaction(self.transaction(lane="account", operation="account_preflight", result_refs=()))

    def test_write_operations_require_rollback_plan(self):
        with self.assertRaises(GitTransactionError):
            validate_git_transaction(self.transaction(lane="commit", operation="commit", result_refs=("commit:abc123",)))
        validate_git_transaction(
            self.transaction(
                lane="commit",
                operation="commit",
                result_refs=("commit:abc123",),
                rollback_plan="revert commit abc123 before push",
            )
        )

    def test_pull_sync_cannot_pretend_to_push_or_commit(self):
        with self.assertRaises(GitTransactionError):
            validate_git_transaction(self.transaction(lane="sync", operation="commit"))
        with self.assertRaises(GitTransactionError):
            validate_git_transaction(self.transaction(lane="sync", result_refs=("commit:abc123",)))
        with self.assertRaises(GitTransactionError):
            validate_git_transaction(self.transaction(lane="sync", result_refs=("push:origin/main",)))

    def test_serialization_round_trip(self):
        original = self.transaction(metadata={"source": "unit-test"})
        validate_git_transaction(original)
        restored = GitTransaction.from_mapping(original.to_mapping())
        validate_git_transaction(restored)
        self.assertEqual(restored, original)

    def test_from_mapping_rejects_unknown_fields(self):
        data = self.transaction().to_mapping()
        data["surprise_push"] = True
        with self.assertRaises(GitTransactionError):
            GitTransaction.from_mapping(data)


if __name__ == "__main__":
    unittest.main()
