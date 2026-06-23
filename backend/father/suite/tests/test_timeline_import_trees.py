from __future__ import annotations

from collections import Counter
import json
import unittest
from typing import Any

from suite.walls.timeline_import_trees import build_project_tree_item_timeline_rows, build_project_tree_sync_timeline_rows
from suite.walls.timeline_import_trees import AGENT_OPS_CANONICAL_LOG


RAW_FIELD_KEYS = {
    "raw_text",
    "content",
    "body",
    "transcript",
    "transcript_text",
    "messages",
    "message_text",
    "text",
    "media",
    "binary_media",
    "audio",
    "video",
    "image",
    "screenshot",
    "hold_reason",
    "status_note",
    "purpose",
    "proof",
    "import_policy",
    "raw_payload_committed",
    "raw_pratik_words_committed",
    "raw_session_text_committed",
    "raw_chrome_or_gpt_content_committed",
    "raw_source",
    "notes",
    "host",
    "username",
    "summary",
    "title",
    "command",
}

EXPECTED_ITEM_COUNTS = {
    "switchboard_workspace": 4,
    "switchboard_service": 18,
    "switchboard_server": 4,
    "switchboard_project": 14,
    "switchboard_project_environment": 9,
    "switchboard_environment_deployment": 9,
    "switchboard_manager_root": 11,
    "switchboard_node_repo_path": 1,
    "switchboard_node_docs_path": 28,
    "switchboard_node_exclude_pattern": 5,
    "switchboard_scope_entry": 8,
    "switchboard_scope_update": 88,
    "agent_ops_canonical_edit": 24,
}


class TimelineImportTreesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = build_project_tree_sync_timeline_rows()
        cls.item_rows = build_project_tree_item_timeline_rows()
        cls.all_rows = cls.rows + cls.item_rows
        cls.by_source = {row["metadata"]["source_key"]: row for row in cls.rows}

    def test_sync_rows_exist_for_switchboard_and_agent_ops_sources(self) -> None:
        self.assertEqual(
            set(self.by_source),
            {
                "switchboard_project_trees",
                "agent_ops_manager_files",
                "agent_ops_canonical_agent_chrome",
            },
        )
        self.assertEqual(len(self.rows), 3)
        for row in self.rows:
            self.assertEqual(row["data_type"], "project_tree_sync")
            self.assertEqual(row["source_system"], "suite-tree-sync")

    def test_item_rows_cover_detailed_switchboard_and_agent_ops_rows(self) -> None:
        counts = Counter(row["metadata"]["source_category"] for row in self.item_rows)

        expected = dict(EXPECTED_ITEM_COUNTS)
        if AGENT_OPS_CANONICAL_LOG.exists():
            with AGENT_OPS_CANONICAL_LOG.open() as handle:
                expected["agent_ops_canonical_edit"] = sum(
                    1 for line in handle if json.loads(line).get("id")
                )
        self.assertEqual(dict(counts), expected)
        self.assertEqual(sum(counts.values()), sum(expected.values()))
        self.assertEqual(len(self.rows), 3)
        self.assertEqual(len(self.all_rows), len(self.rows) + sum(expected.values()))
        self.assertEqual(len(self.item_rows), len({row["timeline_id"] for row in self.item_rows}))
        for row in self.item_rows:
            metadata = row["metadata"]
            self.assertEqual(row["data_type"], "project_tree_sync")
            self.assertEqual(row["source_system"], "suite-tree-sync")
            self.assertEqual(row["data_health"], "metadata_only")
            self.assertIn("source_category", metadata)
            self.assertIn("source_item_id", metadata)

    def test_summary_and_item_rows_have_unique_sql_keys(self) -> None:
        keys = {
            (row["project_id"], row["source_system"], row["source_ref"], row["data_type"], row["event_at"])
            for row in self.all_rows
        }
        self.assertEqual(len(keys), len(self.all_rows))

    def test_switchboard_tree_summary_keeps_counts_digests_and_statuses(self) -> None:
        row = self.by_source["switchboard_project_trees"]
        metadata = row["metadata"]
        self.assertEqual(metadata["counts"]["workspaces"], 4)
        self.assertEqual(metadata["counts"]["services"], 18)
        self.assertEqual(metadata["section_digests"]["services"]["count"], 18)
        self.assertEqual(metadata["status_counts"]["service_ownership_tiers"]["owned"], 18)
        self.assertTrue(metadata["validation_flags"]["server_hosts_redacted"])
        self.assertFalse(metadata["safety"]["server_connection_attempted"])

    def test_agent_ops_feature_lanes_are_summarized_without_bodies(self) -> None:
        manager = self.by_source["agent_ops_manager_files"]["metadata"]
        canonical = self.by_source["agent_ops_canonical_agent_chrome"]["metadata"]
        manager_lanes = {lane["feature_id"]: lane for lane in manager["feature_lanes"]}
        canonical_lanes = {lane["feature_id"]: lane for lane in canonical["feature_lanes"]}

        self.assertEqual(manager["aggregate_counts"]["features_indexed"], 4)
        self.assertEqual(canonical["aggregate_counts"]["features_imported"], 5)
        self.assertEqual(manager_lanes["agentops-md"]["import_status"], "active_import_metadata_only")
        self.assertEqual(canonical_lanes["agentops-talk-to-chrome"]["ui_gate"], "HOLD")
        self.assertEqual(canonical_lanes["agentops-agent-names-timestamps"]["counts"]["canonical_log_rows"], 24)
        self.assertTrue(manager_lanes["mistakes-md"]["source_digests"][0]["sha256"].startswith("sha256:"))
        self.assertTrue(canonical_lanes["agentops-start-md"]["source_digests"][0]["hash"].startswith("sha256:"))

    def test_lineage_privacy_and_data_health_are_present(self) -> None:
        for row in self.all_rows:
            self.assertTrue(row["lineage_refs"])
            self.assertTrue(row["lineage_refs"][0].startswith(("import:", "source-category:")))
            self.assertIn(row["privacy"], {"internal", "manager_private"})
            self.assertEqual(row["data_health"], "metadata_only")
            self.assertEqual(row["metadata"]["target_project_id"], "palimpsest")
            self.assertEqual(row["metadata"]["target_root_id"], "timeline-spine")

    def test_raw_payload_fields_are_absent(self) -> None:
        for row in self.all_rows:
            keys = _all_keys(row)
            self.assertTrue(RAW_FIELD_KEYS.isdisjoint(keys))
            for lane in row["metadata"].get("feature_lanes", []):
                self.assertNotIn("feature_name", lane)
                self.assertNotIn("source_ref", lane)

    def test_sensitive_item_values_are_hashed_or_omitted(self) -> None:
        by_category = {}
        for row in self.item_rows:
            by_category.setdefault(row["metadata"]["source_category"], []).append(row["metadata"])

        for server in by_category["switchboard_server"]:
            self.assertNotIn("name", server)
            self.assertNotIn("port", server)
            self.assertTrue(server["server_id_hash"].startswith("sha256:"))
        for category in ("switchboard_node_repo_path", "switchboard_node_docs_path", "switchboard_node_exclude_pattern"):
            for metadata in by_category[category]:
                self.assertFalse(metadata["raw_value_imported"])
                self.assertTrue((metadata.get("path_hash") or metadata.get("pattern_hash")).startswith("sha256:"))
        for update in by_category["switchboard_scope_update"]:
            self.assertFalse(update["raw_update_text_imported"])
            self.assertGreaterEqual(update["changed_path_count"], 0)
            self.assertTrue(update["update_digest"].startswith("sha256:"))
        for edit in by_category["agent_ops_canonical_edit"]:
            self.assertFalse(edit["raw_record_text_imported"])
            self.assertIn(edit["kind"], {"instruction", "task", "blocker", "handoff", "correction"})
            self.assertGreaterEqual(edit["target_count"], 0)


def _all_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        keys = set(value)
        for item in value.values():
            keys.update(_all_keys(item))
        return keys
    if isinstance(value, list):
        keys: set[str] = set()
        for item in value:
            keys.update(_all_keys(item))
        return keys
    return set()


if __name__ == "__main__":
    unittest.main()
