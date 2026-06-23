from __future__ import annotations

import copy
import unittest

from suite.walls.project_tree.project_tree import build_project_tree
from suite.walls.timeline_import_trees import build_switchboard_project_tree_timeline_rows


GENERATED_AT = "2026-06-01T14:05:00+05:30"


def seed(company: str, project: str) -> dict:
    source_ref_id = f"old-local:{company.lower()}:{project.lower().replace(' ', '-')}"
    return {
        "company": company,
        "project": project,
        "updated_at": GENERATED_AT,
        "source_refs": [
            {
                "source_ref_id": source_ref_id,
                "source_kind": "old_local_manifest",
                "label": f"{company} {project} local tree source",
                "digest": "sha256:" + "1" * 64,
                "observed_at": GENERATED_AT,
            }
        ],
        "tree_nodes": [
            {
                "node_type": "repo",
                "label": project,
                "source_refs": [source_ref_id],
                "metadata": {"status": "known", "file_count": 4},
            },
            {
                "node_type": "runtime",
                "label": f"{project} service",
                "source_refs": [source_ref_id],
                "metadata": {"ownership": "local", "command": "[redacted]"},
            },
        ],
    }


class SwitchboardProjectTreeTimelineImportTests(unittest.TestCase):
    def test_builds_project_tree_sync_rows_from_switchboard_contract(self) -> None:
        payload = build_project_tree(
            [
                seed("P", "AI chat"),
                seed("Zapp", "Lambda scripts"),
            ],
            generated_at=GENERATED_AT,
        )

        rows = build_switchboard_project_tree_timeline_rows(payload)

        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows), len({row["timeline_id"] for row in rows}))
        self.assertEqual([row["data_type"] for row in rows], ["project_tree_sync", "project_tree_sync"])
        first = rows[0]
        self.assertEqual(first["source_system"], "suite-tree-sync")
        self.assertEqual(first["event_at"], GENERATED_AT)
        self.assertEqual(first["captured_at"], GENERATED_AT)
        self.assertEqual(first["ingested_at"], GENERATED_AT)
        self.assertEqual(first["privacy"], "internal")
        self.assertEqual(first["data_health"], "metadata_only")
        self.assertIn("schema:switchboard-project-tree-v2", first["lineage_refs"])
        self.assertTrue(any(ref.startswith("source-ref:old-local:") for ref in first["lineage_refs"]))
        self.assertEqual(first["metadata"]["source_key"], "switchboard_project_tree_v2")
        self.assertEqual(first["metadata"]["schema_version"], "switchboard-project-tree-v2")
        self.assertEqual(first["metadata"]["target_project_id"], "palimpsest")
        self.assertEqual(first["metadata"]["target_root_id"], "timeline-spine")
        self.assertEqual(first["metadata"]["source_ref_count"], 1)
        self.assertEqual(first["metadata"]["tree_node_count"], 2)
        self.assertEqual(first["metadata"]["tree_node_type_counts"], {"repo": 1, "runtime": 1})
        self.assertEqual(first["metadata"]["tree_node_metadata_keys"], ["command", "file_count", "ownership", "status"])
        self.assertFalse(first["metadata"]["raw_payload_imported"])

    def test_ids_are_stable_for_same_switchboard_payload(self) -> None:
        payload = build_project_tree([seed("P", "AI chat")], generated_at=GENERATED_AT)

        first = build_switchboard_project_tree_timeline_rows(payload)
        second = build_switchboard_project_tree_timeline_rows(copy.deepcopy(payload))

        self.assertEqual([row["timeline_id"] for row in first], [row["timeline_id"] for row in second])

    def test_rejects_wrong_schema_and_missing_generated_at(self) -> None:
        payload = build_project_tree([seed("P", "AI chat")], generated_at=GENERATED_AT)

        bad_schema = {**payload, "schema_version": "switchboard-project-tree-v1"}
        with self.assertRaisesRegex(ValueError, "switchboard-project-tree-v2"):
            build_switchboard_project_tree_timeline_rows(bad_schema)

        missing_generated_at = dict(payload)
        missing_generated_at.pop("generated_at")
        with self.assertRaisesRegex(ValueError, "generated_at"):
            build_switchboard_project_tree_timeline_rows(missing_generated_at)

    def test_rejects_missing_company_and_project_ids(self) -> None:
        payload = build_project_tree([seed("P", "AI chat")], generated_at=GENERATED_AT)

        missing_company = copy.deepcopy(payload)
        missing_company["companies"][0].pop("company_id")
        with self.assertRaisesRegex(ValueError, "company_id"):
            build_switchboard_project_tree_timeline_rows(missing_company)

        missing_project = copy.deepcopy(payload)
        missing_project["companies"][0]["projects"][0].pop("project_id")
        with self.assertRaisesRegex(ValueError, "project_id"):
            build_switchboard_project_tree_timeline_rows(missing_project)

    def test_rejects_unredacted_raw_or_secret_shaped_metadata(self) -> None:
        payload = build_project_tree([seed("P", "AI chat")], generated_at=GENERATED_AT)

        bad_raw_key = copy.deepcopy(payload)
        bad_raw_key["companies"][0]["projects"][0]["tree_nodes"][0]["metadata"]["raw_text"] = "source body"
        with self.assertRaisesRegex(ValueError, "raw or secret-shaped"):
            build_switchboard_project_tree_timeline_rows(bad_raw_key)

        bad_secret_value = copy.deepcopy(payload)
        bad_secret_value["companies"][0]["projects"][0]["tree_nodes"][0]["metadata"]["safe_note"] = "TOKEN=abc"
        with self.assertRaisesRegex(ValueError, "raw or secret-shaped"):
            build_switchboard_project_tree_timeline_rows(bad_secret_value)


if __name__ == "__main__":
    unittest.main()
