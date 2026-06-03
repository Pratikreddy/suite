from __future__ import annotations

import json
import unittest
from pathlib import Path

from switchboard.project_projection_adapter import build_project_projection


GENERATED_AT = "2026-06-03T20:50:00+05:30"


class SwitchboardUiProjectProjectionTests(unittest.TestCase):
    def test_builds_redacted_company_project_projection_with_personal_p(self):
        projection = build_project_projection(
            workspaces=[
                {"workspace_id": "1", "name": "P", "services": ["switch"], "servers": [], "tags": ["company", "personal-systems"]},
                {"workspace_id": "pesu", "name": "PESU", "services": ["aichat"], "servers": ["local_mac", "pesu_dev_47"]},
            ],
            projects=[{"workspace_id": "pesu", "project_id": "aichat_project", "display_name": "aichat", "service_ids": ["aichat"], "tags": [".47", "runtime"]}],
            services=[{"workspace_id": "1", "service_id": "switch", "display_name": "switchboard"}, {"workspace_id": "pesu", "service_id": "aichat", "display_name": "aichat"}],
            tasks=[{"title": "old task", "timestamp": "2026-04-06T00:00:00+00:00", "changed_paths": ["x"], "notes": ["n"]}],
            generated_at=GENERATED_AT,
        )
        p = next(item for item in projection["companies"] if item["company_id"] == "company:p")
        pesu = next(item for item in projection["companies"] if item["company_id"] == "company:pesu")
        self.assertEqual(p["service_only_refs"][0]["name"], "switchboard")
        self.assertEqual(p["service_only_refs"][0]["source_kind"], "old_switchboard_service_only_ref")
        self.assertEqual(p["counts"]["project_count"], 0)
        self.assertEqual(p["counts"]["service_only_count"], 1)
        self.assertEqual(pesu["projects"][0]["tags"], ["runtime"])
        self.assertEqual(pesu["projects"][0]["server_labels"], ["local", ".47"])
        self.assertEqual(projection["task_activity"]["truth_status"], "lineage_only_not_suite_completion_truth")
        self.assertEqual(projection["task_activity"]["global"]["total"], 1)
        self.assertEqual(projection["policy"]["local_pull_import_with_secret_findings"], "allowed_as_local_review_package")
        self.assertEqual(projection["policy"]["github_commit_push_pr_with_secret_findings"], "blocked_until_human_gate")

    def test_generated_projection_contains_old_manifest_truth_without_raw_hosts(self):
        root = Path(__file__).resolve().parents[3]
        payload = json.loads((root / "switchboard/switchboard/evidence/project-tree-projection.json").read_text())
        companies = {item["company_id"]: item for item in payload["companies"]}
        self.assertEqual(payload["schema_version"], "switchboard-ui-project-projection-v1")
        self.assertEqual(set(companies), {"company:excelcare", "company:p", "company:pesu", "company:zapp"})
        self.assertEqual(payload["summary"]["old_switchboard_task_count"], 96)
        self.assertEqual(payload["summary"]["project_count"], 14)
        self.assertEqual(payload["summary"]["service_only_count"], 6)
        self.assertEqual(payload["summary"]["missing_service_ref_count"], 7)
        self.assertIn("switchboard", {project["name"] for project in companies["company:p"]["service_only_refs"]})
        self.assertEqual(companies["company:excelcare"]["status"], "hold_classification")
        self.assertEqual(companies["company:excelcare"]["counts"]["project_count"], 0)
        self.assertIn("docgen", {item["service_id"] for item in companies["company:zapp"]["missing_service_refs"]})
        serialized = json.dumps(payload)
        self.assertNotRegex(serialized, r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
        self.assertNotIn("username", serialized.lower())
        self.assertNotIn("password", serialized.lower())


if __name__ == "__main__":
    unittest.main()
