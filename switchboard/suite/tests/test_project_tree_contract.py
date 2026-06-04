from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from suite.walls.project_tree.project_tree import (
    ProjectTreeError,
    build_project_tree,
    source_refs_from_import_manifest,
    stable_company_id,
    stable_project_id,
)


GENERATED_AT = "2026-06-01T14:05:00+05:30"
FIXTURE = Path("sysdocs/documentation/imports/2026-06-01-switchboard-project-trees-import.json")


class ProjectTreeContractTests(unittest.TestCase):
    def seed(self, company: str, project: str, **overrides):
        data = {
            "company": company,
            "project": project,
            "updated_at": GENERATED_AT,
            "source_refs": [
                {
                    "source_ref_id": f"source:{company.lower()}:{project.lower().replace(' ', '-')}",
                    "source_kind": "git_metadata",
                    "label": f"{company} {project} redacted source",
                    "digest": "sha256:" + "1" * 64,
                    "observed_at": GENERATED_AT,
                }
            ],
            "tree_nodes": [
                {
                    "node_type": "repo",
                    "label": project,
                    "source_refs": [f"source:{company.lower()}:{project.lower().replace(' ', '-')}"],
                    "metadata": {"status": "known", "file_count": 4},
                }
            ],
        }
        data.update(overrides)
        return data

    def test_builds_company_project_hierarchy_with_stable_ids(self):
        tree = build_project_tree(
            [
                self.seed("P", "AI chat"),
                self.seed("Zapp", "Lambda scripts"),
                self.seed("PSU", "Switchboard"),
            ],
            generated_at=GENERATED_AT,
        )
        self.assertEqual(tree["schema_version"], "switchboard-project-tree-v2")
        self.assertEqual([item["company_id"] for item in tree["companies"]], ["company:p", "company:psu", "company:zapp"])
        zapp = next(item for item in tree["companies"] if item["company_id"] == stable_company_id("Zapp"))
        project = zapp["projects"][0]
        self.assertEqual(project["project_id"], stable_project_id("Zapp", "Lambda scripts"))
        self.assertEqual(project["tree_nodes"][0]["node_id"], "project:zapp:lambda-scripts:node:repo:lambda-scripts")

    def test_import_manifest_projects_as_redacted_source_refs(self):
        manifest = json.loads(FIXTURE.read_text())
        refs = source_refs_from_import_manifest(manifest, observed_at=manifest["generated_at"])
        source_ref_ids = {ref.source_ref_id for ref in refs}
        self.assertIn("source-hash:projects", source_ref_ids)
        self.assertIn("section-digest:services", source_ref_ids)
        tree = build_project_tree(
            [self.seed("P", "Project Tree", source_refs=[ref.__dict__ for ref in refs[:2]])],
            generated_at=manifest["generated_at"],
        )
        self.assertEqual(tree["companies"][0]["projects"][0]["source_refs"][0]["observed_at"], manifest["generated_at"])

    def test_duplicate_company_project_entries_reject(self):
        with self.assertRaises(ProjectTreeError):
            build_project_tree([self.seed("Zapp", "Lambda scripts"), self.seed("Zapp", "Lambda scripts")], generated_at=GENERATED_AT)

    def test_redacts_sensitive_metadata_and_rejects_raw_secret_values(self):
        tree = build_project_tree(
            [
                self.seed(
                    "P",
                    "AI chat",
                    tree_nodes=[
                        {
                            "node_type": "runtime",
                            "label": "api backend",
                            "metadata": {
                                "env": {"OPENAI_API_KEY": "sk-not-allowed"},
                                "command": "npm run dev",
                                "safe_count": 2,
                            },
                        }
                    ],
                )
            ],
            generated_at=GENERATED_AT,
        )
        metadata = tree["companies"][0]["projects"][0]["tree_nodes"][0]["metadata"]
        self.assertEqual(metadata["env"], "[redacted]")
        self.assertEqual(metadata["command"], "[redacted]")
        self.assertEqual(metadata["safe_count"], 2)
        serialized = json.dumps(tree)
        self.assertNotIn("sk-not-allowed", serialized)
        self.assertNotIn("npm run dev", serialized)

        bad = self.seed("P", "AI chat", tree_nodes=[{"node_type": "repo", "label": "TOKEN=abc", "metadata": {}}])
        with self.assertRaises(ProjectTreeError):
            build_project_tree([bad], generated_at=GENERATED_AT)

    def test_contract_has_no_io_or_subprocess_side_effects(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    tree = build_project_tree([self.seed("PSU", "AI chat")], generated_at=GENERATED_AT)
        self.assertEqual(tree["companies"][0]["projects"][0]["name"], "AI chat")


if __name__ == "__main__":
    unittest.main()
