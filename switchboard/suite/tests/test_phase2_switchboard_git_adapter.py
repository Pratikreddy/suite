from __future__ import annotations

import sys
import unittest
from unittest import mock

sys.path.insert(0, "switchboard")

from switchboard.git_gateway_adapter import (
    SwitchboardGitGatewayAdapterError,
    create_sync_package_from_evidence,
    inspect_repo_from_evidence,
    prepare_commit_request_from_evidence,
    read_transaction_status,
)


CREATED = "2026-05-31T00:00:00+05:30"
PROJECT = "suite"
REPO = "Pratikreddy/suite"
ACCOUNT = "github_pratikreddy"


class Phase2SwitchboardGitAdapterTests(unittest.TestCase):
    def source(self):
        return {
            "source_record_id": "switchboard_bundle_source",
            "project_id": PROJECT,
            "source_type": "code_repo",
            "display_name": "Switchboard bundle source",
            "source_owner_id": "switchboard",
            "privacy": "internal",
            "prompt_use_policy": "summary_only",
            "sync_status": "ready",
            "exposure": "internal_only",
            "manual_review_required": False,
            "created_at": CREATED,
        }

    def bundle(self):
        return {
            "bundle_id": "bundle_p2_b06",
            "service_id": "switchboard",
            "source_record_ids": ("switchboard_bundle_source",),
            "exposure_findings": [],
            "files": [{"relative_path": "switchboard/switchboard/pull_bundle_adapter.py"}],
        }

    def route(self):
        return {
            "account_id": ACCOUNT,
            "provider": "github",
            "repo_allowlist": (REPO,),
            "permission_mode": "commit",
            "identity_check": "verified",
            "identity": {
                "selected_account_id": ACCOUNT,
                "remote_repo": REPO,
                "remote_url": f"https://github.com/{REPO}.git",
                "authenticated_account_ids": (ACCOUNT,),
            },
            "human_selected": True,
            "preflight_status": "passed",
            "created_at": CREATED,
        }

    def commit_evidence(self):
        return {
            "request_id": "p2_b06_prepare_commit",
            "project_id": PROJECT,
            "repo": REPO,
            "account_route": self.route(),
            "intent": "prepare_commit",
            "approved_work_evidence_refs": ("work:approved:p2-b06",),
            "diff_refs": ("diff:p2-b06",),
            "commit_artifacts": (
                {
                    "artifact_ref": "artifact:diffstat:p2-b06",
                    "artifact_type": "diff_summary",
                    "privacy": "internal",
                    "exposure_status": "clean",
                },
            ),
            "allowed_file_paths": ("switchboard/switchboard/git_gateway_adapter.py",),
            "human_push_gate": "pending",
            "human_pr_gate": "pending",
            "approval_ref": "approval:p2-b06",
            "created_at": CREATED,
        }

    def test_inspects_repo_from_supplied_evidence_only(self):
        inspection = inspect_repo_from_evidence(
            {
                "project_id": PROJECT,
                "account_id": ACCOUNT,
                "remote_url": f"https://github.com/{REPO}.git",
                "branch": "main",
                "clean": True,
                "evidence_refs": ("switchboard:repo-inspection:p2-b06",),
            }
        )
        self.assertEqual(inspection.repo, REPO)
        self.assertEqual(inspection.status, "supplied")
        self.assertTrue(inspection.facts["supplied_evidence_only"])
        with self.assertRaises(SwitchboardGitGatewayAdapterError):
            inspect_repo_from_evidence({"project_id": PROJECT, "account_id": ACCOUNT, "repo": "other/repo", "remote_url": f"https://github.com/{REPO}.git"})

    def test_creates_sync_transaction_package_through_existing_pull_bundle_adapter(self):
        package = create_sync_package_from_evidence(
            self.bundle(),
            source_records=(self.source(),),
            project_id=PROJECT,
            repo=REPO,
            account_id=ACCOUNT,
            approval_ref="approval:p2-b06-sync",
            created_at=CREATED,
        )
        self.assertEqual((package.transaction.lane, package.transaction.operation), ("sync", "pull_bundle"))
        self.assertEqual(package.source_refs, ("source:switchboard_bundle_source",))
        self.assertTrue(package.manifest["no_downstream_write"])

    def test_prepares_commit_request_without_commit_or_pull_bundle_side_effect(self):
        package = prepare_commit_request_from_evidence(self.commit_evidence())
        self.assertEqual((package.transaction.lane, package.transaction.operation), ("commit", "prepare_commit"))
        self.assertEqual(package.transaction.result_refs, ())
        self.assertTrue(package.manifest["no_git_execution"])
        self.assertTrue(package.manifest["no_pull_bundle_creation"])

    def test_reads_transaction_status_from_supplied_record(self):
        package = prepare_commit_request_from_evidence(self.commit_evidence())
        status = read_transaction_status(package.transaction.to_mapping())
        self.assertEqual(status.git_transaction_id, "git_txn_p2_b06_prepare_commit")
        self.assertEqual(status.status, "passed")
        self.assertIn("approval:p2-b06", status.evidence_refs)

    def test_adapter_has_no_io_subprocess_or_network_path(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    inspect_repo_from_evidence({"project_id": PROJECT, "account_id": ACCOUNT, "repo": REPO})
                    prepare_commit_request_from_evidence(self.commit_evidence())
                    create_sync_package_from_evidence(
                        self.bundle(),
                        source_records=(self.source(),),
                        project_id=PROJECT,
                        repo=REPO,
                        account_id=ACCOUNT,
                        approval_ref="approval:p2-b06-sync",
                        created_at=CREATED,
                    )


if __name__ == "__main__":
    unittest.main()
