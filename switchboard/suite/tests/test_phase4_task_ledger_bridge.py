from __future__ import annotations

import unittest
from unittest import mock

from suite.walls.work_ledger.switchboard_bridge import bridge_legacy_tasks, parse_tasks_completed_rows
from switchboard.task_ledger_adapter import bridge_tasks_completed_text


class Phase4TaskLedgerBridgeTests(unittest.TestCase):
    def completion(self, **overrides):
        data = {
            "completion_event_id": "completion:p4-b04",
            "work_item_id": "work:p4-b04",
            "project_id": "switchboard",
            "completed_by": "builder",
            "completed_at": "2026-05-31T22:00:00+05:30",
            "summary": "Bridge old task rows into Suite work ledger records",
            "evidence_refs": ("commit:p4-b04",),
            "approval_status": "approved",
            "approval_event_id": "approval:p4-b04",
            "reviewer_id": "reviewer:p4-b04",
            "approval_ref": "review:p4-b04",
        }
        data.update(overrides)
        return data

    def approval(self, **overrides):
        data = {
            "approval_event_id": "approval:p4-b04",
            "work_item_id": "work:p4-b04",
            "project_id": "switchboard",
            "reviewer_id": "reviewer:p4-b04",
            "reviewer_role": "reviewer",
            "work_owner_id": "manager",
            "completed_by": "builder",
            "reviewed_at": "2026-05-31T22:10:00+05:30",
            "decision": "approved",
            "gate": "G4",
            "ceo_gate": False,
            "approval_ref": "review:p4-b04",
            "completion_event_id": "completion:p4-b04",
            "evidence_refs": ("review:p4-b04",),
        }
        data.update(overrides)
        return data

    def legacy_row(self, **overrides):
        data = {
            "legacy_id": "legacy:p4-b04",
            "project_id": "switchboard",
            "status": "done",
            "summary": "old completed row",
            "source_ref": "switchboard/local/tasks-completed.md",
            "work_item_id": "work:p4-b04",
            "completion_event_id": "completion:p4-b04",
            "approval_event_id": "approval:p4-b04",
            "evidence_refs": ("switchboard/local/tasks-completed.md",),
        }
        data.update(overrides)
        return data

    def test_completed_rows_require_approved_completion_and_approval_events(self):
        missing = bridge_legacy_tasks([self.legacy_row(approval_event_id=None)], [self.completion()], [self.approval()])
        self.assertEqual(missing["rejects"][0]["reason"], "completed_row_requires_completion_and_approval_refs")
        rejected = bridge_legacy_tasks(
            [self.legacy_row()],
            [self.completion(approval_status="rejected")],
            [self.approval(decision="rejected", completion_event_id=None, evidence_refs=())],
        )
        self.assertEqual(rejected["rejects"][0]["reason"], "completed_row_requires_approved_approval_event")

    def test_approved_rows_project_to_suite_bridge_records(self):
        report = bridge_legacy_tasks([self.legacy_row()], [self.completion()], [self.approval()])
        self.assertEqual(report["rejects"], [])
        record = report["bridge_records"][0]
        self.assertEqual(record["migration_status"], "approved_completion_projected")
        self.assertEqual(record["approval_event_id"], "approval:p4-b04")
        self.assertIn("commit:p4-b04", record["evidence_refs"])

    def test_approval_must_match_completion_work_and_project(self):
        mismatch = bridge_legacy_tasks([self.legacy_row()], [self.completion()], [self.approval(completion_event_id="other")])
        self.assertEqual(mismatch["rejects"][0]["reason"], "completion_event_mismatch")
        wrong_work = bridge_legacy_tasks([self.legacy_row()], [self.completion()], [self.approval(work_item_id="other")])
        self.assertEqual(wrong_work["rejects"][0]["reason"], "work_or_project_mismatch")

    def test_duplicate_completion_or_approval_ids_reject_before_projection(self):
        with self.assertRaises(ValueError):
            bridge_legacy_tasks([self.legacy_row()], [self.completion(), self.completion(summary="forged")], [self.approval()])
        with self.assertRaises(ValueError):
            bridge_legacy_tasks(
                [self.legacy_row()],
                [self.completion()],
                [self.approval(), self.approval(reviewer_id="reviewer:other")],
            )

    def test_missing_task_list_is_regenerated_not_guessed(self):
        report = bridge_legacy_tasks([self.legacy_row(status="active", completion_event_id=None, approval_event_id=None)], [], [])
        self.assertEqual(report["task_list_origin"], "regenerated_from_bridge")
        self.assertIn("work:p4-b04 | switchboard | active", report["task_list_projection"])
        provided = bridge_legacy_tasks([], [], [], old_task_list_text="- existing\n")
        self.assertEqual(provided["task_list_origin"], "provided_read_only")

    def test_old_switchboard_ledger_shape_remains_readable(self):
        text = "- suite-v1-p4-b04-task-ledger-bridge | switchboard-control | programmatic | done | suite-v1 | Task bridge | wall_id=suite-v1-switchboard-control | work_item_id=work:p4-b04 | completion_event_id=completion:p4-b04 | approval_event_id=approval:p4-b04 | evidence_path=switchboard/suite/walls/work_ledger/switchboard_bridge.py\n"
        rows = parse_tasks_completed_rows(text)
        self.assertEqual(rows[0].legacy_id, "suite-v1-p4-b04-task-ledger-bridge")
        report = bridge_tasks_completed_text(text, [self.completion()], [self.approval()])
        self.assertTrue(report["old_ledger_readable"])
        self.assertEqual(report["bridge_records"][0]["work_item_id"], "work:p4-b04")

    def test_adapter_has_no_io_or_subprocess_side_effects(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    report = bridge_tasks_completed_text("", [], [])
        self.assertEqual(report["task_list_projection"], "No open work items.\n")


if __name__ == "__main__":
    unittest.main()
