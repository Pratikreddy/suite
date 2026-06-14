from __future__ import annotations

import json
from pathlib import Path
import unittest
from unittest import mock

from switchboard.bric_registry_adapter import bric_from_semantic, migrate_legacy_bric, registry_from_legacy_rows
from switchboard.brics.registry_v2 import BricRegistryError, build_registry


def contract_path(name: str) -> Path:
    return Path(__file__).resolve().parents[1] / "core" / "contracts" / name


class Phase4BricRegistryTests(unittest.TestCase):
    def semantic(self, **overrides):
        data = {
            "id": "suite-v1-p4-b03-bric-registry-v2-adapter",
            "owner": "switchboard",
            "wall_id": "suite-v1-switchboard-bric-registry",
            "project_id": "switchboard",
            "intent": "Register v2 brics without agent-controlled computed fields",
            "inputs": ("semantic-bric-row",),
            "outputs": ("suite-bric-registry-v2",),
            "allowed_paths": ("switchboard/suite/core/contracts/bric.schema.json", "switchboard/switchboard/brics/registry_v2.py", "switchboard/switchboard/bric_registry_adapter.py", "switchboard/suite/tests/test_phase4_bric_registry.py"),
            "forbidden_paths": ("switchboard/switchboard/evidence/brick-registry.json", "switchboard/switchboard/local/tasks-completed.md"),
            "tests": ("suite.tests.test_phase4_bric_registry",),
            "evidence_refs": ("test:phase4-bric-registry",),
            "approval_gate": "P4-B03-only",
            "rollback_plan": "Remove the four P4-B03 files from this branch.",
            "drift_budget": {"max_files": 4, "stdlib_only": True},
            "status": "active",
        }
        data.update(overrides)
        return data

    def legacy(self, **overrides):
        data = {
            "brick_id": "suite-v1-p2-b01-git-transaction-contract",
            "project": "switchboard",
            "family": "git-gateway",
            "status": "done",
            "source_record": "suite-v1-clean-branch-20260531",
            "next_action": "Git transaction contract present under switchboard",
            "wall_id": "suite-v1-switchboard-git",
            "evidence_path": "switchboard/suite/walls/git_gateway/transactions.py",
            "evidence_refs": ("switchboard/local/tasks-completed.md",),
            "output_schema": "switchboard-brick-registry-v0",
            "lineage_key": "0e853d092bda4e89",
            "fingerprint": "2d865cd573fad299",
        }
        data.update(overrides)
        return data

    def test_schema_captures_v2_semantic_and_computed_boundary(self):
        schema = json.loads(contract_path("bric.schema.json").read_text())
        for field in ("id", "owner", "wall_id", "project_id", "intent", "tests", "rollback_plan", "fingerprint"):
            self.assertIn(field, schema["required"])
        self.assertEqual(schema["properties"]["fingerprint"]["pattern"], "^[0-9a-f]{16}$")

    def test_registers_v2_record_with_deterministic_fingerprint(self):
        bric = bric_from_semantic(self.semantic(), lineage=("source:p4-b03",))
        again = bric_from_semantic(self.semantic(), lineage=("different-lineage",))
        self.assertEqual(bric.fingerprint, again.fingerprint)
        row = bric.to_mapping()
        self.assertEqual(row["lineage"], ["source:p4-b03"])
        self.assertEqual(row["fingerprint"], bric.fingerprint)
        self.assertNotIn("computed_at", row)

    def test_rejects_agent_supplied_computed_fields_missing_tests_and_missing_rollback(self):
        with self.assertRaises(BricRegistryError):
            bric_from_semantic(self.semantic(fingerprint="agent-picked"))
        with self.assertRaises(BricRegistryError):
            bric_from_semantic(self.semantic(tests=()))
        with self.assertRaises(BricRegistryError):
            bric_from_semantic(self.semantic(rollback_plan=""))

    def test_migrates_legacy_rows_with_lineage_without_second_ledger(self):
        bric = migrate_legacy_bric(self.legacy(), tests=("legacy-migration-test",), rollback_plan="Restore the v0 row.")
        row = bric.to_mapping()
        self.assertEqual(row["id"], self.legacy()["brick_id"])
        self.assertEqual(row["status"], "done")
        self.assertIn("legacy:brick_id:suite-v1-p2-b01-git-transaction-contract", row["lineage"])
        self.assertIn("legacy:fingerprint:2d865cd573fad299", row["lineage"])
        self.assertIn("switchboard/suite/walls/git_gateway/transactions.py", row["allowed_paths"])
        self.assertEqual(row["tests"], ["legacy-migration-test"])

    def test_registry_dedupes_and_sorts_without_io_or_subprocess(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    registry = build_registry([bric_from_semantic(self.semantic(id="z")), bric_from_semantic(self.semantic(id="a"))])
                    migrated = registry_from_legacy_rows([self.legacy()], tests=("legacy-test",), rollback_plan="Restore v0.")
        self.assertEqual([row["id"] for row in registry["brics"]], ["a", "z"])
        self.assertEqual(migrated["schema_version"], "suite-bric-registry-v2")
        with self.assertRaises(BricRegistryError):
            build_registry([bric_from_semantic(self.semantic(id="dup")), bric_from_semantic(self.semantic(id="dup"))])

    def test_generated_registry_has_backend_lineage_and_no_stale_rows(self):
        root = Path(__file__).resolve().parents[3]
        registry_path = root / "switchboard/switchboard/evidence/brick-registry.json"
        payload = json.loads(registry_path.read_text())
        brics = {row["brick_id"]: row for row in payload["bricks"]}

        self.assertEqual(payload["summary"]["brick_count"], len(payload["bricks"]))
        self.assertEqual(payload["summary"]["registered_bric_count"], 64)
        self.assertEqual(payload["summary"]["code_backed_bric_count"], 64)
        self.assertEqual(payload["summary"]["branch_event_count"], 1)
        self.assertEqual(payload["summary"]["member_path_count"], 11)
        self.assertEqual(payload["summary"]["done_count"], 65)
        self.assertEqual(payload["summary"]["stale_count"], 0)
        self.assertEqual([row["brick_id"] for row in brics.values() if row["computed_status"] == "pending_commit"], [])

        edge_count = sum(len(row.get("depends_on", ())) for row in brics.values())
        self.assertEqual(payload["summary"]["depends_on_count"], edge_count)
        self.assertEqual(payload["summary"]["dependency_count"], edge_count)
        self.assertEqual(len(payload["data_flow"]), edge_count)
        self.assertEqual(payload["summary"]["data_flow_count"], edge_count)
        self.assertEqual(sum(len(row["used_by_brick_ids"]) for row in payload["used_by"]), edge_count)
        self.assertEqual(payload["summary"]["used_by_count"], edge_count)

        branch_event = brics["switchboard-task-202605312046-suite-v1-clean-backend-branch"]
        self.assertEqual(branch_event["source_kind"], "branch-event")
        self.assertEqual(branch_event["family"], "branch-event")
        self.assertEqual(branch_event["evidence_path"], "switchboard/switchboard/local/tasks-completed.md")
        phase1 = brics["suite-v1-phase1-governance-foundation"]
        self.assertEqual(
            phase1["member_paths"],
            [
                "archive/2026-06-04-root-cleanup/agent-ops/suite/walls/work_ledger/ledger.py",
                "archive/2026-06-04-root-cleanup/agent-ops/suite/walls/approval_ledger/ledger.py",
                "archive/2026-06-04-root-cleanup/agent-ops/suite/walls/canonical_editor/adapter.py",
                "archive/2026-06-04-root-cleanup/agent-ops/suite/walls/projections/task_files.py",
                "archive/2026-06-04-root-cleanup/agent-ops/suite/walls/source_registry/registry.py",
            ],
        )
        for row in brics.values():
            if row["source_kind"] != "branch-event":
                self.assertTrue(row.get("evidence_path"), row["brick_id"])

        meeting = brics["suite-v1-p3-b08-meeting-metadata-backfill"]
        self.assertEqual(meeting["suite_root"], "Palimpsest")
        self.assertEqual(meeting["evidence_path"], "palimpsest/suite/walls/source_registry/meeting_metadata.py")
        self.assertEqual(
            meeting["depends_on"],
            ["suite-v1-p3-b02-raw-word-preservation", "suite-v1-p3-b07-source-reconciliation"],
        )

        newly_registered = {
            "suite-v1-common-line-counter": "archive/2026-06-04-root-cleanup/agent-ops/suite/walls/common_line_counter.py",
            "suite-v1-p2-b07-pull-bundle-secret-scan": "switchboard/suite/walls/git_gateway/secret_scan.py",
            "suite-v1-switchboard-project-tree-contract": "switchboard/suite/walls/project_tree/project_tree.py",
            "suite-v1-switchboard-task-activity-rollup": "switchboard/suite/walls/work_ledger/rollup.py",
            "suite-v1-switchboard-hook-injector-provider-gate": "switchboard/suite/walls/hook_injector/injector.py",
            "suite-v1-switchboard-control-file-node-actions": "switchboard/suite/walls/control_file/control_file.py",
            "suite-v1-palimpsest-git-event-timeline-importer": "palimpsest/suite/walls/timeline_import_git.py",
            "suite-v1-palimpsest-switchboard-project-tree-sync": "palimpsest/suite/walls/timeline_import_trees.py",
            "suite-v1-switchboard-ui-project-projection": "switchboard/switchboard/project_projection_adapter.py",
            "suite-v1-pratikr-resume-stream-pdf": "main/pratikr/frontend/src/app/page.tsx",
            "suite-v1-pratikr-reference-page-previews": "main/pratikr/frontend/public/data/reference-images.json",
            "suite-v1-pratikr-source-kanban-board": "main/pratikr/frontend/src/app/data/page.tsx",
        }
        for brick_id, evidence_path in newly_registered.items():
            self.assertIn(brick_id, brics)
            self.assertEqual(brics[brick_id]["evidence_path"], evidence_path)

        expected_lane_brics = {
            "suite-v1-lane-switchboard-pull-bundles",
            "suite-v1-lane-switchboard-project-trees",
            "suite-v1-lane-switchboard-brickboard",
            "suite-v1-lane-switchboard-hooks-record",
            "suite-v1-lane-switchboard-hooks-ingest",
            "suite-v1-lane-switchboard-canonical-editor",
            "suite-v1-lane-switchboard-git-backbone",
            "suite-v1-lane-palimpsest-dated-timeline",
            "suite-v1-lane-palimpsest-project-tree",
            "suite-v1-lane-palimpsest-x-scraper",
            "suite-v1-lane-palimpsest-meeting-transcriber",
            "suite-v1-lane-palimpsest-lineage-privacy-health",
            "suite-v1-lane-palimpsest-rag-sources",
            "suite-v1-lane-palimpsest-ai-chat-ingest",
            "suite-v1-lane-agent-ops-agentops-md",
            "suite-v1-lane-agent-ops-research-md",
            "suite-v1-lane-agent-ops-mistakes-md",
            "suite-v1-lane-agent-ops-insultbench-md",
            "suite-v1-lane-agent-ops-canonical-editor",
            "suite-v1-lane-agent-ops-talk-to-agent",
            "suite-v1-lane-agent-ops-talk-to-chrome",
            "suite-v1-lane-agent-ops-agent-timestamps",
            "suite-v1-lane-agent-ops-start-md",
        }
        self.assertEqual(
            {brick_id for brick_id in brics if brick_id.startswith("suite-v1-lane-")},
            expected_lane_brics,
        )
        for brick_id in expected_lane_brics:
            self.assertEqual(brics[brick_id]["family"], "suite-lane")
            self.assertEqual(brics[brick_id]["source_kind"], "suite-main-table-lane")
            self.assertIn(brics[brick_id]["suite_root"], {"Switchboard", "Palimpsest", "Agent Ops"})

        recent_service_brics = {
            "suite-v1-sqlite-read-api": "runtime/services/suite_read_api.py",
            "suite-v1-start-runtime-logs": "start.sh",
            "suite-v1-api-docs": "documentation/API.md",
            "suite-v1-readme-operator-guide": "documentation/README.md",
            "suite-v1-dot47-human-package-runbook": "sysdocs/deploy/dot47-human-run-deploy.md",
            "suite-v1-read-api-status-page": "runtime/services/suite_read_api.py",
        }
        for brick_id, evidence_path in recent_service_brics.items():
            self.assertIn(brick_id, brics)
            self.assertEqual(brics[brick_id]["evidence_path"], evidence_path)

        root_table_brics = {row["suite_root"] for row in brics.values()}
        self.assertEqual(root_table_brics, {"Switchboard", "Palimpsest", "Agent Ops", "Sys Docs"})

        for brick_id in (
            "suite-v1-p2-b02-git-account-routing",
            "suite-v1-p2-b03-pull-bundle-sync-lane",
            "suite-v1-p2-b04-commit-pr-lane",
            "suite-v1-p2-b05-no-pull-push-back-to-back-gate",
            "suite-v1-p2-b06-switchboard-git-gateway-adapter",
        ):
            row = brics[brick_id]
            self.assertEqual(row["suite_root"], "Switchboard")
            self.assertEqual(row["suite_layer"], "backend")
            self.assertEqual(row["source_kind"], "git-gateway")
            self.assertTrue(row["commit"])
            self.assertTrue(row["commit_subject"])

        for brick_id, row in brics.items():
            if brick_id.startswith("suite-v1-p4-b"):
                self.assertEqual(row["suite_root"], "Switchboard")
                self.assertEqual(row["suite_layer"], "backend")
                self.assertEqual(row["source_kind"], "switchboard-control")
                self.assertTrue(row["commit"])
                self.assertTrue(row["commit_subject"])

        self.assertNotIn("ps41066", json.dumps(payload))


if __name__ == "__main__":
    unittest.main()
