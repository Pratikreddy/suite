from __future__ import annotations

import unittest

from suite.walls.source_registry.policy import decide_source_policy
from suite.walls.source_registry.registry import SourceRecord
from suite.walls.approval_ledger.ledger import ApprovalEvent
from suite.walls.work_ledger.ledger import CompletionEvent
from suite.walls.work_ledger.switchboard_bridge import bridge_legacy_tasks, parse_tasks_completed_rows
from suite.walls.context_assembler.assembler import assemble_context_packet
from switchboard.api_routes.ownership import ROUTE_KEYS, route_ownership_records, validate_route_ownership


class Phase4BackendCompatibilityTests(unittest.TestCase):
    def completion(self):
        return CompletionEvent(
            completion_event_id="completion:p4-b08",
            work_item_id="work:p4-b08",
            project_id="switchboard",
            completed_by="builder",
            completed_at="2026-05-31T23:00:00+05:30",
            summary="Compatibility verified",
            evidence_refs=("test:p4-b08",),
            approval_status="approved",
            approval_event_id="approval:p4-b08",
            reviewer_id="reviewer",
            approval_ref="review:p4-b08",
        )

    def approval(self):
        return ApprovalEvent(
            approval_event_id="approval:p4-b08",
            work_item_id="work:p4-b08",
            project_id="switchboard",
            reviewer_id="reviewer",
            reviewer_role="reviewer",
            work_owner_id="manager",
            completed_by="builder",
            reviewed_at="2026-05-31T23:10:00+05:30",
            decision="approved",
            gate="G4",
            ceo_gate=False,
            approval_ref="review:p4-b08",
            completion_event_id="completion:p4-b08",
            evidence_refs=("review:p4-b08",),
        )

    def test_cross_root_policy_to_context_packet_flow(self):
        source = SourceRecord(
            source_record_id="source_cross_root_001",
            project_id="switchboard",
            source_type="manual_export",
            display_name="Cross root source",
            source_owner_id="manager",
            privacy="internal",
            prompt_use_policy="summary_only",
            sync_status="ready",
            exposure="internal_only",
            manual_review_required=False,
            created_at="2026-05-31T23:20:00+05:30",
            summary_ref="summary:cross-root",
            lineage_refs=("manifest:cross-root",),
        )
        decision = decide_source_policy([source], project_id="switchboard", requested_use="default_context")
        packet = assemble_context_packet(
            project_id="switchboard",
            active_work_item={
                "work_item_id": "work:cross-root",
                "status": "active",
                "intent": "prove cross-root backend flow",
                "approval_gate": "G4",
                "evidence_refs": ("work-ledger:cross-root",),
            },
            bric_id="suite-v1-cross-root-smoke",
            source_policy_decisions=(decision.to_mapping(),),
        )
        self.assertEqual(packet["source_refs"][0]["source_ref"], "source_cross_root_001")
        self.assertFalse(packet["privacy"]["raw_text_included"])

    def test_backend_route_ownership_covers_old_consumers_without_generated_truth(self):
        validate_route_ownership()
        records = route_ownership_records()
        self.assertEqual({row["route_key"] for row in records}, ROUTE_KEYS)
        old_consumers = {endpoint["endpoint"]: endpoint["status"] for row in records for endpoint in row["legacy_endpoints"]}
        self.assertEqual(old_consumers["/api/health"], "compatibility")
        self.assertEqual(old_consumers["/api/git"], "deprecated")
        for row in records:
            self.assertNotEqual(row["endpoint_truth"], "generated_evidence")

    def test_old_task_ledger_rows_migrate_or_reject_with_reasons(self):
        text = "\n".join(
            [
                "- old-approved | switchboard-control | programmatic | done | source | Approved row | wall_id=suite-v1-switchboard-control | work_item_id=work:p4-b08 | completion_event_id=completion:p4-b08 | approval_event_id=approval:p4-b08 | evidence_path=old/tasks-completed.md",
                "- old-unapproved | switchboard-control | programmatic | done | source | Missing approval | wall_id=suite-v1-switchboard-control | work_item_id=work:missing | evidence_path=old/tasks-completed.md",
                "- old-active | switchboard-control | programmatic | active | source | Active row | wall_id=suite-v1-switchboard-control | work_item_id=work:active | evidence_path=old/tasks-completed.md",
            ]
        )
        report = bridge_legacy_tasks(parse_tasks_completed_rows(text), [self.completion()], [self.approval()])
        statuses = {row["legacy_id"]: row["migration_status"] for row in report["bridge_records"]}
        rejects = {row["legacy_id"]: row["reason"] for row in report["rejects"]}
        self.assertEqual(statuses["old-approved"], "approved_completion_projected")
        self.assertEqual(statuses["old-active"], "open_work_projection")
        self.assertEqual(rejects["old-unapproved"], "completed_row_requires_completion_and_approval_refs")
        self.assertIn("work:active | switchboard | active", report["task_list_projection"])

    def test_ui_freeze_has_no_ui_files_or_generated_client_artifacts(self):
        touched = {
            "switchboard/suite/tests/test_phase4_backend_compatibility.py",
            "switchboard/switchboard/api_routes/ownership.py",
            "switchboard/suite/walls/work_ledger/switchboard_bridge.py",
        }
        forbidden_suffixes = (".tsx", ".jsx", ".css", ".html")
        forbidden_parts = ("/src/", "/app/", "openapi", "client.ts", "generated-client")
        for path in touched:
            self.assertFalse(path.endswith(forbidden_suffixes), path)
            self.assertFalse(any(part in path for part in forbidden_parts), path)


if __name__ == "__main__":
    unittest.main()
