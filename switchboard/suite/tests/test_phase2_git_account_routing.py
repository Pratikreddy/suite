from __future__ import annotations

import json
import unittest
from pathlib import Path

from suite.tests.paths import contract_path
from suite.walls.git_gateway.accounts import (
    GitAccountRoute,
    GitAccountRouteError,
    github_repo_from_remote,
    validate_git_account_route,
    validate_transaction_account_route,
)
from suite.walls.git_gateway.transactions import GitTransaction


CREATED = "2026-05-31T00:00:00+05:30"
ACCOUNT_ID = "github_pratikreddy"
REPO = "Pratikreddy/suite"


class Phase2GitAccountRoutingTests(unittest.TestCase):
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
                "local_user_email": "suite@example.invalid",
                "checked_at": CREATED,
            },
            "human_selected": True,
            "preflight_status": "passed",
            "approval_ref": "approval:p2-b02",
            "source_ref": "source:plan:p2-b02",
            "created_at": CREATED,
        }
        data.update(overrides)
        return GitAccountRoute(**data)

    def transaction(self, **overrides):
        data = {
            "git_transaction_id": "git_txn_p2_b02",
            "project_id": "suite",
            "repo": REPO,
            "account_id": ACCOUNT_ID,
            "lane": "commit",
            "operation": "prepare_commit",
            "input_artifact_refs": ("source:plan:p2-b02",),
            "preflight_status": "passed",
            "exposure_status": "clean",
            "approval_ref": "approval:p2-b02",
            "result_refs": (),
            "created_at": CREATED,
        }
        data.update(overrides)
        return GitTransaction(**data)

    def test_contract_schema_captures_explicit_route_fields(self):
        schema = json.loads(contract_path("git-account.schema.json").read_text())
        for field in (
            "account_id",
            "provider",
            "repo_allowlist",
            "permission_mode",
            "identity_check",
            "identity",
            "human_selected",
            "preflight_status",
            "created_at",
        ):
            self.assertIn(field, schema["required"])

    def test_unknown_account_and_repo_mismatch_fail(self):
        validate_git_account_route(self.route(), repo=REPO, known_account_ids={ACCOUNT_ID})
        with self.assertRaises(GitAccountRouteError):
            validate_git_account_route(self.route(account_id="github_unknown"), repo=REPO, known_account_ids={ACCOUNT_ID})
        with self.assertRaises(GitAccountRouteError):
            validate_git_account_route(self.route(), repo="pratikreddy9/suite", known_account_ids={ACCOUNT_ID})

    def test_commit_lane_refuses_unknown_account(self):
        with self.assertRaises(GitAccountRouteError):
            validate_transaction_account_route(self.transaction(account_id="github_unknown"), {ACCOUNT_ID: self.route()})

    def test_write_preflight_requires_human_selected_verified_identity(self):
        routes = {ACCOUNT_ID: self.route()}
        validate_transaction_account_route(self.transaction(), routes)
        for bad_route in (
            self.route(permission_mode="read"),
            self.route(human_selected=False),
            self.route(identity_check="stale_config", preflight_status="failed"),
            self.route(preflight_status="pending"),
        ):
            with self.assertRaises(GitAccountRouteError):
                validate_transaction_account_route(self.transaction(), {ACCOUNT_ID: bad_route})

    def test_passed_preflight_cannot_be_stale_config(self):
        with self.assertRaises(GitAccountRouteError):
            validate_git_account_route(
                self.route(identity_check="stale_config"),
                repo=REPO,
                known_account_ids={ACCOUNT_ID},
            )

    def test_identity_evidence_must_match_route_and_remote_owner(self):
        for bad_identity in (
            {**self.route().identity, "selected_account_id": "github_unknown"},
            {**self.route().identity, "remote_repo": "pratikreddy9/suite", "remote_url": ""},
            {**self.route().identity, "authenticated_account_ids": ()},
        ):
            with self.assertRaises(GitAccountRouteError):
                validate_git_account_route(
                    self.route(identity=bad_identity),
                    repo=REPO,
                    known_account_ids={ACCOUNT_ID},
                )

    def test_remote_parser_rejects_credential_bearing_urls(self):
        self.assertEqual(github_repo_from_remote("https://github.com/Pratikreddy/suite.git"), REPO)
        self.assertEqual(github_repo_from_remote("git@github.com:Pratikreddy/suite.git"), REPO)
        with self.assertRaises(GitAccountRouteError):
            github_repo_from_remote("https://ghp_" + "a" * 24 + "@github.com/Pratikreddy/suite.git")
        with self.assertRaises(GitAccountRouteError):
            github_repo_from_remote("https://github.com/Pratikreddy/suite.git?access_token=abc")
        with self.assertRaises(GitAccountRouteError):
            github_repo_from_remote("git@github.com:Pratikreddy/suite.git?access_token=abc")

    def test_remote_url_and_remote_repo_must_agree(self):
        with self.assertRaises(GitAccountRouteError):
            validate_git_account_route(
                self.route(identity={**self.route().identity, "remote_repo": "pratikreddy9/suite"}),
                repo=REPO,
                known_account_ids={ACCOUNT_ID},
            )

    def test_push_requires_push_permission_not_commit_permission(self):
        push = self.transaction(operation="push", rollback_plan="revert before pushing", result_refs=("push:origin",))
        with self.assertRaises(GitAccountRouteError):
            validate_transaction_account_route(push, {ACCOUNT_ID: self.route(permission_mode="commit")})
        validate_transaction_account_route(push, {ACCOUNT_ID: self.route(permission_mode="push")})

    def test_route_metadata_rejects_secret_like_values(self):
        token = "ghp_" + "a" * 24
        with self.assertRaises(GitAccountRouteError):
            validate_git_account_route(
                self.route(metadata={"audit": {"bad_value": token}}),
                repo=REPO,
                known_account_ids={ACCOUNT_ID},
            )
        with self.assertRaises(GitAccountRouteError):
            validate_git_account_route(
                self.route(approval_ref=token),
                repo=REPO,
                known_account_ids={ACCOUNT_ID},
            )

    def test_serialization_round_trip_and_unknown_fields(self):
        original = self.route(metadata={"source": "unit-test", "ticket": 2})
        restored = GitAccountRoute.from_mapping(original.to_mapping())
        self.assertEqual(restored, original)
        data = original.to_mapping()
        data["token"] = "not allowed as a route field"
        with self.assertRaises(GitAccountRouteError):
            GitAccountRoute.from_mapping(data)
        data = original.to_mapping()
        data["metadata"] = "ghp_" + "a" * 24
        with self.assertRaises(GitAccountRouteError):
            GitAccountRoute.from_mapping(data)
        data = original.to_mapping()
        data["human_selected"] = "true"
        with self.assertRaises(GitAccountRouteError):
            GitAccountRoute.from_mapping(data)


if __name__ == "__main__":
    unittest.main()
