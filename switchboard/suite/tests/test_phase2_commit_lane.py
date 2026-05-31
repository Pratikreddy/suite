from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from suite.tests.paths import contract_path
from suite.walls.git_gateway.accounts import GitAccountRouteError
from suite.walls.git_gateway.commit_lane import CommitLaneError, build_commit_lane_package


CREATED = "2026-05-31T00:00:00+05:30"
ACCOUNT_ID = "github_pratikreddy"
REPO = "Pratikreddy/suite"


class Phase2CommitLaneTests(unittest.TestCase):
    def route(self, **overrides):
        data = {
            "account_id": ACCOUNT_ID,
            "provider": "github",
            "repo_allowlist": (REPO,),
            "permission_mode": "commit",
            "identity_check": "verified",
            "identity": {
                "selected_account_id": ACCOUNT_ID,
                "remote_repo": REPO,
                "remote_url": "https://github.com/Pratikreddy/suite.git",
                "authenticated_account_ids": (ACCOUNT_ID,),
            },
            "human_selected": True,
            "preflight_status": "passed",
            "created_at": CREATED,
        }
        data.update(overrides)
        return data

    def artifact(self, **overrides):
        data = {
            "artifact_ref": "artifact:diffstat:p2-b04",
            "artifact_type": "diff_summary",
            "privacy": "internal",
            "exposure_status": "clean",
            "approved_for_commit": False,
        }
        data.update(overrides)
        return data

    def package(self, **overrides):
        data = {
            "request_id": "p2_b04_commit_lane",
            "project_id": "suite",
            "repo": REPO,
            "account_route": self.route(),
            "intent": "prepare_commit",
            "approved_work_evidence_refs": ("work:approved:p2-b04",),
            "diff_refs": ("diff:p2-b04",),
            "commit_artifacts": (self.artifact(),),
            "allowed_file_paths": ("suite/walls/git_gateway/commit_lane.py",),
            "human_push_gate": "pending",
            "human_pr_gate": "pending",
            "approval_ref": "approval:p2-b04",
            "created_at": CREATED,
        }
        data.update(overrides)
        return build_commit_lane_package(**data)

    def test_schema_captures_required_lane_inputs(self):
        schema = json.loads(contract_path("git-commit-request.schema.json").read_text())
        required = set(schema["required"])
        for field in ("approved_work_evidence_refs", "diff_refs", "commit_artifacts", "allowed_file_paths", "account_route", "human_push_gate", "human_pr_gate"):
            self.assertIn(field, required)
        self.assertEqual(schema["properties"]["intent"]["enum"], ["prepare_commit", "commit", "push", "request_pr"])

    def test_prepare_commit_has_no_execution_or_pull_bundle_side_effect(self):
        package = self.package()
        self.assertEqual((package.transaction.lane, package.transaction.operation), ("commit", "prepare_commit"))
        self.assertEqual(package.transaction.result_refs, ())
        self.assertIsNone(package.transaction.rollback_plan)
        self.assertTrue(package.manifest["no_git_execution"])
        self.assertTrue(package.manifest["no_pull_bundle_creation"])
        self.assertNotIn("bundle_ref", package.manifest)

    def test_commit_requires_rollback_plan_and_commit_permission(self):
        with self.assertRaises(CommitLaneError):
            self.package(intent="commit")
        package = self.package(intent="commit", rollback_plan="reset local commit before push")
        self.assertEqual(package.transaction.operation, "commit")
        self.assertEqual(package.transaction.rollback_plan, "reset local commit before push")
        with self.assertRaises(GitAccountRouteError):
            self.package(intent="commit", rollback_plan="reset local commit", account_route=self.route(permission_mode="read"))

    def test_push_and_pr_request_have_separate_gates_and_permissions(self):
        push = {"intent": "push", "rollback_plan": "revert pushed commit", "human_push_gate": "approved", "account_route": self.route(permission_mode="push")}
        self.assertEqual(self.package(**push).transaction.operation, "push")
        with self.assertRaises(GitAccountRouteError):
            self.package(**{**push, "account_route": self.route(permission_mode="commit")})
        with self.assertRaises(CommitLaneError):
            self.package(**{**push, "human_push_gate": "pending"})
        pr = self.package(intent="request_pr", human_pr_gate="approved", account_route=self.route(permission_mode="push"))
        self.assertIsNone(pr.transaction)
        with self.assertRaises(CommitLaneError):
            self.package(intent="request_pr", human_pr_gate="pending", account_route=self.route(permission_mode="push"))

    def test_write_intents_require_human_selected_passed_preflight(self):
        for bad_route in (self.route(human_selected=False), self.route(preflight_status="pending")):
            with self.assertRaises(GitAccountRouteError):
                self.package(account_route=bad_route)

    def test_private_blocked_and_exposure_unsafe_artifacts_need_approval(self):
        for artifact in (
            self.artifact(privacy="private"),
            self.artifact(privacy="blocked"),
            self.artifact(exposure_status="findings"),
            self.artifact(artifact_ref="private:raw-source"),
        ):
            with self.assertRaises(CommitLaneError):
                self.package(commit_artifacts=(artifact,))
        approved = self.artifact(privacy="private", exposure_status="findings", approved_for_commit=True, approval_ref="approval:private-artifact:p2-b04")
        self.assertEqual(self.package(commit_artifacts=(approved,)).transaction.exposure_status, "findings")

    def test_contract_does_not_call_git_gh_or_mutate_filesystem(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("pathlib.Path.mkdir", side_effect=AssertionError("no mkdir")):
                    self.assertEqual(self.package().transaction.result_refs, ())
