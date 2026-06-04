from __future__ import annotations

import json
import unittest
from collections import Counter

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls.timeline_import_ai import (
    DEFAULT_CLAUDE_MANIFEST,
    DEFAULT_GPT_OPENAI_MANIFEST,
    DEFAULT_IMPORT_SUMMARY,
    build_ai_chat_timeline_rows,
    load_local_ai_chat_timeline_rows,
    provider_counts,
    source_lane_counts,
)


SUMMARY = {
    "generated_at": "2026-06-01T13:52:54+05:30",
    "providers": [
        {
            "provider": "gpt_openai",
            "bric_id": "palimpsest-ai-ingest-gpt-openai",
            "manifest_sha256": "sha256:test",
        }
    ],
}


def manifest(records=None):
    return {
        "bric_id": "palimpsest-ai-ingest-gpt-openai",
        "source_counts": {
            "assistant-gpt-web-export": 1,
            "codex-session-jsonl": 1,
        },
        "parsed_records": records
        or [
            {
                "chunk_id": "chunk-a",
                "event_at": "2026-05-01T00:00:00Z",
                "source_id": "source_chatgpt",
                "source_path": "/private/chatgpt/export.json",
                "source_record_id": "conversation-1",
                "source_type": "chatgpt_web_export",
            },
            {
                "chunk_id": "chunk-b",
                "event_at": "2026-05-02T00:00:00Z",
                "source_id": "source_codex",
                "source_path": "/private/codex/session.jsonl",
                "source_record_id": "session-1",
                "source_type": "codex_session_jsonl",
            },
        ],
    }


class AiChatTimelineImportTests(unittest.TestCase):
    def test_builds_metadata_only_ai_chat_rows(self) -> None:
        rows = build_ai_chat_timeline_rows(manifest(), provider="gpt_openai", import_summary=SUMMARY)

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["data_type"], "ai_chat")
        self.assertEqual(rows[0]["event_at"], "2026-05-01T00:00:00+00:00")
        self.assertEqual(rows[0]["captured_at"], "2026-06-01T13:52:54+05:30")
        self.assertEqual(rows[0]["ingested_at"], "2026-06-01T13:52:54+05:30")
        self.assertEqual(rows[0]["privacy"], "private_default")
        self.assertEqual(rows[0]["data_health"], "metadata_only")
        self.assertEqual(source_lane_counts(rows), manifest()["source_counts"])
        self.assertEqual(rows[0]["metadata"]["provider"], "gpt_openai")
        self.assertEqual(rows[0]["metadata"]["source_lane"], "assistant-gpt-web-export")
        self.assertEqual(rows[0]["metadata"]["source_record_id"], "conversation-1")
        self.assertTrue(rows[0]["metadata"]["source_path_private"])
        self.assertTrue(rows[0]["metadata"]["source_path_hash"].startswith("sha256:"))
        self.assertNotIn("source_path", rows[0]["metadata"])

        encoded = json.dumps(rows, sort_keys=True)
        for forbidden in ("messages", "content", "title", "export_payload"):
            self.assertNotIn(forbidden, encoded)

    def test_rejects_raw_fields_before_timeline_row_build(self) -> None:
        for key in ("messages", "content", "text", "title", "export_payload"):
            bad_record = dict(manifest()["parsed_records"][0], **{key: "forbidden"})
            with self.subTest(key=key), self.assertRaisesRegex(SourceRegistryError, "raw AI chat payload"):
                build_ai_chat_timeline_rows(
                    manifest([bad_record]),
                    provider="gpt_openai",
                    import_summary=SUMMARY,
                )

    def test_ids_are_stable_and_unique_for_repeated_metadata(self) -> None:
        rows = build_ai_chat_timeline_rows(manifest(), provider="gpt_openai", import_summary=SUMMARY)
        again = build_ai_chat_timeline_rows(manifest(), provider="gpt_openai", import_summary=SUMMARY)

        self.assertEqual([row["timeline_id"] for row in rows], [row["timeline_id"] for row in again])
        self.assertEqual(len(rows), len({row["timeline_id"] for row in rows}))
        self.assertNotEqual(rows[0]["timeline_id"], rows[1]["timeline_id"])

    def test_source_lane_mismatch_is_rejected(self) -> None:
        bad = manifest()
        bad["source_counts"] = {"assistant-gpt-web-export": 2}
        with self.assertRaisesRegex(SourceRegistryError, "source lane counts"):
            build_ai_chat_timeline_rows(bad, provider="gpt_openai", import_summary=SUMMARY)

    def test_local_private_manifests_convert_to_expected_counts_when_present(self) -> None:
        missing = [
            str(path)
            for path in (DEFAULT_GPT_OPENAI_MANIFEST, DEFAULT_CLAUDE_MANIFEST, DEFAULT_IMPORT_SUMMARY)
            if not path.exists()
        ]
        if missing:
            self.skipTest(f"local private import inputs not present: {missing}")

        rows = load_local_ai_chat_timeline_rows()
        counts = provider_counts(rows)
        lanes = source_lane_counts(rows)
        manifests = {
            "gpt_openai": json.loads(DEFAULT_GPT_OPENAI_MANIFEST.read_text()),
            "claude": json.loads(DEFAULT_CLAUDE_MANIFEST.read_text()),
        }
        expected_counts = {
            provider: len(payload.get("parsed_records") or ())
            for provider, payload in manifests.items()
        }
        expected_lanes = Counter()
        for payload in manifests.values():
            expected_lanes.update(payload.get("source_counts") or {})

        self.assertEqual(counts, expected_counts)
        self.assertEqual(len(rows), sum(expected_counts.values()))
        self.assertEqual(lanes, dict(expected_lanes))
        self.assertEqual(len(rows), len({row["timeline_id"] for row in rows}))
        self.assertTrue(all(row["metadata"]["raw_payload_imported"] is False for row in rows))
        self.assertTrue(all("source_path" not in row["metadata"] for row in rows))


if __name__ == "__main__":
    unittest.main()
