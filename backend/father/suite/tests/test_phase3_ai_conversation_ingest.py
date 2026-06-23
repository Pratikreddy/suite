from __future__ import annotations

import json
import unittest

from suite.tests.paths import contract_path
from suite.walls.source_registry.ai_conversation_ingest import build_ai_conversation_ingest_manifest
from suite.walls.source_registry.registry import SourceRegistryError


POLICY = {
    "allowed": True,
    "decision_ref": "source-policy:p3-b04:approved",
    "source_refs": ["source_palimpsest_chatgpt_export_001", "source_palimpsest_codex_session_001"],
    "lineage_refs": ["source-registry:p3-b03"],
}


class Phase3AiConversationIngestTests(unittest.TestCase):
    def test_schema_is_manifest_only_and_git_safe(self):
        schema = json.loads(contract_path("ai-conversation-source.schema.json").read_text())
        self.assertEqual(
            schema["required"],
            [
                "provider",
                "project_id",
                "counts",
                "earliest_timestamp",
                "latest_timestamp",
                "parser_version",
                "lineage_hash",
                "lineage_refs",
                "privacy_mode",
                "source_policy_ref",
                "conversation_refs",
            ],
        )
        schema_text = json.dumps(schema)
        self.assertNotIn('"raw_text"', schema["properties"])
        self.assertIn('"transcript"', schema_text)

    def test_builds_counts_and_lineage_from_supplied_metadata_rows(self):
        manifest = build_ai_conversation_ingest_manifest(
            ["chatgpt-export:2026-05-31", {"session_ref": "codex-session:abc123"}],
            [
                {"type": "conversation", "id": "chat-2", "created_at": "2026-05-31T11:00:00+05:30"},
                {"type": "sidecar", "id": "asset-1", "created_at": "2026-05-31T10:00:00+05:30"},
                {"type": "conversation", "id": "chat-1", "created_at": "2026-05-31T09:00:00+05:30"},
            ],
            provider="ChatGPT",
            project_id="palimpsest",
            source_policy_decision=POLICY,
        )
        self.assertEqual(manifest["provider"], "chatgpt")
        self.assertEqual(manifest["project_id"], "palimpsest")
        self.assertEqual(
            manifest["counts"], {"discovered": 3, "parsed": 2, "rejected": 1, "blocked": 0, "ingested": 2}
        )
        self.assertEqual(manifest["earliest_timestamp"], "2026-05-31T09:00:00+05:30")
        self.assertEqual(manifest["latest_timestamp"], "2026-05-31T11:00:00+05:30")
        self.assertEqual(manifest["source_policy_ref"], "source-policy:p3-b04:approved")
        self.assertEqual(manifest["conversation_refs"], ["ai-conversation:chat-2", "ai-conversation:chat-1"])
        self.assertIn("chatgpt-export:2026-05-31", manifest["lineage_refs"])
        self.assertIn("source_palimpsest_chatgpt_export_001", manifest["lineage_refs"])
        self.assertTrue(manifest["lineage_hash"].startswith("sha256:"))
        self.assertNotIn("content", json.dumps(manifest))

    def test_raw_transcript_content_rows_are_blocked_not_ingested(self):
        manifest = build_ai_conversation_ingest_manifest(
            ["chatgpt-export:2026-05-31"],
            [
                {"type": "conversation", "id": "safe", "created_at": "2026-05-31T09:00:00+05:30"},
                {"type": "conversation", "id": "bad", "transcript": "private raw transcript"},
            ],
            provider="chatgpt",
            project_id="palimpsest",
            source_policy_decision={
                "allowed": True,
                "source_refs": ["source_palimpsest_chatgpt_export_001"],
                "lineage_refs": [],
            },
        )
        self.assertEqual(manifest["counts"]["blocked"], 1)
        self.assertEqual(manifest["counts"]["parsed"], 1)
        self.assertEqual(manifest["counts"]["ingested"], 1)
        self.assertEqual(manifest["conversation_refs"], ["ai-conversation:safe"])

    def test_policy_must_allow_supplied_refs_before_parseable_ingest(self):
        with self.assertRaises(SourceRegistryError):
            build_ai_conversation_ingest_manifest(
                ["claude-export:ref"],
                [{"type": "conversation", "id": "chat-1", "created_at": "2026-05-31T09:00:00+05:30"}],
                provider="claude",
                project_id="palimpsest",
                source_policy_decision={"allowed": False, "source_refs": ["claude-export:ref"]},
            )

    def test_export_refs_are_artifacts_not_policy_source_refs(self):
        manifest = build_ai_conversation_ingest_manifest(
            ["claude-export:ref"],
            [{"type": "conversation", "id": "chat-1", "created_at": "2026-05-31T09:00:00+05:30"}],
            provider="claude",
            project_id="palimpsest",
            source_policy_decision={"allowed": True, "source_refs": ["source_palimpsest_claude_export_001"]},
        )
        self.assertIn("claude-export:ref", manifest["lineage_refs"])
        self.assertIn("source_palimpsest_claude_export_001", manifest["lineage_refs"])

    def test_policy_source_refs_must_be_suite_source_ids(self):
        with self.assertRaises(SourceRegistryError):
            build_ai_conversation_ingest_manifest(
                ["claude-export:ref"],
                [{"type": "conversation", "id": "chat-1"}],
                provider="claude",
                project_id="palimpsest",
                source_policy_decision={"allowed": True, "source_refs": ["claude-export:ref"]},
            )

    def test_zero_ingest_is_allowed_only_when_no_parseable_rows_exist(self):
        manifest = build_ai_conversation_ingest_manifest(
            ["codex-session:empty"],
            [{"type": "sidecar", "id": "index"}],
            provider="codex",
            project_id="palimpsest",
            source_policy_decision={"allowed": True, "source_refs": ["source_palimpsest_codex_session_empty"]},
        )
        self.assertEqual(
            manifest["counts"], {"discovered": 1, "parsed": 0, "rejected": 1, "blocked": 0, "ingested": 0}
        )
        self.assertIsNone(manifest["earliest_timestamp"])
        self.assertEqual(manifest["conversation_refs"], [])


if __name__ == "__main__":
    unittest.main()
