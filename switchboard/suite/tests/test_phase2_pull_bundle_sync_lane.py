from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from unittest import mock

from suite.walls.git_gateway.sync_lane import PullBundleSyncLaneError, validate_pull_bundle_sync_package
from suite.walls.source_registry.registry import SourceRecord

sys.path.insert(0, "switchboard")
from switchboard.pull_bundle_adapter import sync_package_from_switchboard_bundle


CREATED = "2026-05-31T00:00:00+05:30"
PROJECT, REPO, ACCOUNT = "suite", "Pratikreddy/suite", "github_pratikreddy"


class Phase2PullBundleSyncLaneTests(unittest.TestCase):
    def source(self, source_record_id="public_repo", **overrides):
        data = {
            "source_record_id": source_record_id,
            "project_id": PROJECT,
            "source_type": "code_repo",
            "display_name": source_record_id,
            "source_owner_id": "switchboard",
            "privacy": "internal",
            "prompt_use_policy": "summary_only",
            "sync_status": "ready",
            "exposure": "internal_only",
            "manual_review_required": False,
            "created_at": CREATED,
        }
        data.update(overrides)
        return SourceRecord(**data)

    def sources(self):
        return [
            self.source("public_repo"),
            self.source("private_note", source_type="notes", privacy="private", prompt_use_policy="manual_review", manual_review_required=True),
            self.source("blocked_secret", privacy="blocked", prompt_use_policy="blocked", sync_status="blocked", exposure="blocked_public"),
        ]

    def bundle(self, **overrides):
        data = {
            "bundle_id": "bundle_20260531",
            "service_id": "switch",
            "workspace_id": "1",
            "bundle_profile": "backup-clean",
            "file_count": 2,
            "skipped_entry_count": 1,
            "unresolved_exposure_count": 2,
            "source_record_ids": ["public_repo", "private_note", "blocked_secret"],
        }
        data.update(overrides)
        return data

    def package(self, **bundle_overrides):
        return self.sync(self.bundle(**bundle_overrides), approved_source_record_ids=("private_note",))

    def sync(self, bundle, **kwargs):
        defaults = dict(source_records=self.sources(), project_id=PROJECT, repo=REPO, account_id=ACCOUNT, approval_ref="approval:p2-b03", created_at=CREATED)
        defaults.update(kwargs)
        return sync_package_from_switchboard_bundle(bundle, **defaults)

    def test_adapter_builds_review_only_sync_transaction(self):
        package = self.package()
        validate_pull_bundle_sync_package(package)
        self.assertEqual(package.transaction.lane, "sync")
        self.assertEqual(package.transaction.operation, "pull_bundle")
        self.assertEqual(package.transaction.preflight_status, "passed")
        self.assertEqual(package.exposure_status, "findings")
        self.assertIsNone(package.transaction.rollback_plan)
        self.assertEqual(package.manifest["policy"], "read_package_review_only")
        self.assertTrue(package.manifest["no_downstream_write"])
        self.assertEqual(package.source_refs, ("source:public_repo", "source:private_note"))
        self.assertEqual(package.manifest["bundle_summary"]["included_file_count"], 2)

    def test_private_sources_need_approval_and_blocked_stays_denied(self):
        no_approval = self.sync(self.bundle())
        self.assertEqual(no_approval.source_refs, ("source:public_repo",))
        reasons = no_approval.manifest["source_exclusion_reasons"]
        self.assertEqual(reasons["source:private_note"], "approval_required")
        self.assertEqual(reasons["source:blocked_secret"], "blocked_source")
        self.assertNotIn("source:blocked_secret", self.package().source_refs)

    def test_sync_lane_rejects_write_refs_and_write_shape(self):
        package = self.package()
        for forbidden in ("commit:abc", "push:origin/main", "pr:42"):
            with self.assertRaises(PullBundleSyncLaneError):
                validate_pull_bundle_sync_package(replace(package, transaction=replace(package.transaction, result_refs=(forbidden,))))
        bad_manifest = dict(package.manifest, would_push=False)
        with self.assertRaises(PullBundleSyncLaneError):
            validate_pull_bundle_sync_package(replace(package, manifest=bad_manifest))

    def test_adapter_uses_supplied_mapping_without_file_io(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                package = self.package(files=[{"relative_path": "a.py"}, {"relative_path": "b.py"}], file_count=None)
        self.assertEqual(package.manifest["bundle_summary"]["included_file_count"], 2)

    def test_exposure_status_is_supplied_projection(self):
        self.assertEqual(self.package(exposure_blocked=True).transaction.preflight_status, "blocked")
        self.assertEqual(self.package(unresolved_exposure_count=0, exposure_findings=[]).exposure_status, "clean")
        self.assertEqual(self.package(unresolved_exposure_count=0, exposure_findings=None).exposure_status, "unknown")
