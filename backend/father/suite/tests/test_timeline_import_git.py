from __future__ import annotations

import inspect
import unittest

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls import timeline_import_git
from suite.walls.timeline_import_git import build_git_event_timeline_row, build_git_event_timeline_rows


BASE_EVENT = {
    "project_id": "switchboard",
    "event_at": "2026-06-01T18:00:00Z",
    "observed_at": "2026-06-01T18:01:00Z",
    "ingested_at": "2026-06-01T18:02:00Z",
    "source_ref": "switchboard:evidence/git-events.jsonl#1",
    "privacy": "manager_private",
    "lineage_refs": ["switchboard-ledger:git"],
    "branch": "suite-v1",
    "ref": "refs/heads/suite-v1",
    "commit_hash": "0123456789abcdef0123456789abcdef01234567",
}


class GitTimelineImportTests(unittest.TestCase):
    def test_builds_transaction_event_row(self) -> None:
        row = build_git_event_timeline_row({**BASE_EVENT, "transaction_id": "tx-001"})

        self.assertEqual(row["project_id"], "switchboard")
        self.assertEqual(row["data_type"], "git_event")
        self.assertEqual(row["event_at"], "2026-06-01T18:00:00+00:00")
        self.assertEqual(row["captured_at"], "2026-06-01T18:01:00+00:00")
        self.assertEqual(row["ingested_at"], "2026-06-01T18:02:00+00:00")
        self.assertEqual(row["metadata"]["event_kind"], "transaction")
        self.assertEqual(row["metadata"]["transaction_id"], "tx-001")
        self.assertEqual(row["metadata"]["branch"], "suite-v1")
        self.assertEqual(row["metadata"]["commit_hash"], BASE_EVENT["commit_hash"])
        self.assertFalse(row["metadata"]["raw_payload_imported"])
        self.assertFalse(row["metadata"]["execution_performed"])
        self.assertIn("source:switchboard:evidence/git-events.jsonl#1", row["lineage_refs"])

    def test_builds_branch_and_pull_bundle_events(self) -> None:
        rows = build_git_event_timeline_rows(
            [
                {**BASE_EVENT, "branch_event": {"event_id": "branch-created"}},
                {**BASE_EVENT, "pull_bundle_event": "bundle-20260601-001"},
            ]
        )

        self.assertEqual([row["metadata"]["event_kind"] for row in rows], ["branch", "pull_bundle"])
        self.assertEqual(rows[0]["metadata"]["branch_event"], "branch-created")
        self.assertEqual(rows[1]["metadata"]["pull_bundle_event"], "bundle-20260601-001")
        self.assertEqual(len(rows), len({row["timeline_id"] for row in rows}))

    def test_ids_are_stable_and_ingested_at_can_default_to_observed_at(self) -> None:
        event = {**BASE_EVENT, "transaction_id": "tx-stable"}
        event.pop("ingested_at")

        first = build_git_event_timeline_row(event)
        second = build_git_event_timeline_row(dict(reversed(list(event.items()))))

        self.assertEqual(first["timeline_id"], second["timeline_id"])
        self.assertEqual(first["ingested_at"], "2026-06-01T18:01:00+00:00")

    def test_missing_required_timestamps_and_source_ref_are_rejected(self) -> None:
        for key in ("event_at", "source_ref"):
            bad = {**BASE_EVENT, "transaction_id": "tx-bad", key: ""}
            with self.subTest(key=key), self.assertRaisesRegex(SourceRegistryError, key):
                build_git_event_timeline_row(bad)
        bad = {**BASE_EVENT, "transaction_id": "tx-bad", "observed_at": "", "ingested_at": ""}
        with self.assertRaisesRegex(SourceRegistryError, "observed_at"):
            build_git_event_timeline_row(bad)

    def test_rejects_raw_command_env_and_secret_shaped_values(self) -> None:
        bad_cases = [
            {"stdout": "git status output"},
            {"env": {"GITHUB_TOKEN": "redacted"}},
            {"metadata": {"token": "redacted"}},
            {"branch": "github_pat_1234567890abcdef1234567890abcdef"},
            {"command_output": "commit abc"},
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad), self.assertRaisesRegex(SourceRegistryError, "unsafe|secret-shaped"):
                build_git_event_timeline_row({**BASE_EVENT, "transaction_id": "tx-secret", **bad})

    def test_rejects_ambiguous_or_missing_event_identity(self) -> None:
        with self.assertRaisesRegex(SourceRegistryError, "exactly one"):
            build_git_event_timeline_row(BASE_EVENT)
        with self.assertRaisesRegex(SourceRegistryError, "exactly one"):
            build_git_event_timeline_row({**BASE_EVENT, "transaction_id": "tx-1", "branch_event": "created"})

    def test_module_has_no_io_or_subprocess_side_effect_dependencies(self) -> None:
        source = inspect.getsource(timeline_import_git)
        for forbidden in ("import subprocess", "import os", "Path(", "open(", "read_text(", "write_text("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
