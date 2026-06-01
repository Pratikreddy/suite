from __future__ import annotations

import unittest

from suite.walls.work_ledger.rollup import build_task_activity_rollup


class WorkLedgerRollupTests(unittest.TestCase):
    def record(self, work_item_id, project_id, status, **overrides):
        data = {
            "work_item_id": work_item_id,
            "project_id": project_id,
            "status": status,
        }
        data.update(overrides)
        return data

    def test_project_rollup_counts_status_open_blocked_done_and_stale(self):
        rollup = build_task_activity_rollup(
            [
                self.record("work:1", "switchboard", "active"),
                self.record("work:2", "switchboard", "blocked", stale=True),
                self.record("work:3", "switchboard", "approved_done"),
            ],
            {"switchboard": "suite"},
        )

        project = rollup["projects"][0]
        self.assertEqual(project["id"], "switchboard")
        self.assertEqual(project["company_id"], "suite")
        self.assertEqual(project["status_counts"], {"active": 1, "approved_done": 1, "blocked": 1})
        self.assertEqual(project["open_count"], 2)
        self.assertEqual(project["blocked_count"], 1)
        self.assertEqual(project["done_like_count"], 1)
        self.assertEqual(project["stale_count"], 1)

    def test_company_rollup_adds_multiple_projects(self):
        rollup = build_task_activity_rollup(
            [
                self.record("work:s1", "switchboard", "active"),
                self.record("work:p1", "palimpsest", "done"),
            ],
            {"switchboard": "suite", "palimpsest": "suite"},
        )

        company = rollup["companies"][0]
        self.assertEqual(company["id"], "suite")
        self.assertEqual(company["total"], 2)
        self.assertEqual(company["open_count"], 1)
        self.assertEqual(company["done_like_count"], 1)
        self.assertEqual([project["id"] for project in company["projects"]], ["palimpsest", "switchboard"])

    def test_global_rollup_covers_all_companies(self):
        rollup = build_task_activity_rollup(
            [
                self.record("work:s1", "switchboard", "review_ready"),
                self.record("work:z1", "zapp", "blocked"),
                self.record("work:z2", "zapp", "completed"),
            ],
            {"switchboard": "suite", "zapp": "client"},
        )

        global_summary = rollup["global"]
        self.assertEqual(global_summary["total"], 3)
        self.assertEqual(global_summary["status_counts"], {"blocked": 1, "completed": 1, "review_ready": 1})
        self.assertEqual(global_summary["open_count"], 2)
        self.assertEqual(global_summary["blocked_count"], 1)
        self.assertEqual(global_summary["done_like_count"], 1)

    def test_unknown_company_handling_without_prose_inference(self):
        rollup = build_task_activity_rollup([self.record("work:1", "unmapped-project", "active")])

        self.assertEqual(rollup["projects"][0]["company_id"], "unknown")
        self.assertEqual(rollup["companies"][0]["id"], "unknown")
        self.assertEqual(rollup["companies"][0]["projects"][0]["id"], "unmapped-project")

    def test_deterministic_sort_for_statuses_projects_companies_and_items(self):
        rollup = build_task_activity_rollup(
            [
                self.record("work:3", "z-project", "blocked"),
                self.record("work:1", "a-project", "active", company_id="b-company"),
                self.record("work:2", "a-project", "approved_done", company_id="b-company"),
                self.record("work:0", "m-project", "review_ready", company_id="a-company"),
            ],
            {"z-project": "z-company"},
        )

        self.assertEqual([company["id"] for company in rollup["companies"]], ["a-company", "b-company", "z-company"])
        self.assertEqual([project["id"] for project in rollup["projects"]], ["a-project", "m-project", "z-project"])
        self.assertEqual(rollup["global"]["status_counts"], {"active": 1, "approved_done": 1, "blocked": 1, "review_ready": 1})
        self.assertEqual(rollup["global"]["work_item_ids"], ["work:0", "work:1", "work:2", "work:3"])


if __name__ == "__main__":
    unittest.main()
