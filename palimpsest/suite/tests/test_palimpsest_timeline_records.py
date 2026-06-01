from __future__ import annotations

import inspect
import json
import unittest

from suite.walls.source_registry.registry import SourceRegistryError
from suite.walls.timeline_records import (
    build_ai_chat_timeline_row,
    build_meeting_timeline_row,
    build_project_tree_sync_timeline_row,
    build_x_comment_timeline_row,
    build_x_tweet_timeline_row,
)


LINEAGE = ("source:manifest", "parser:p3")


class PalimpsestTimelineRecordBuilderTests(unittest.TestCase):
    def test_meeting_uses_recording_capture_and_ingest_times_without_payload(self) -> None:
        row = build_meeting_timeline_row(
            meeting_id="meeting-2026-06-01",
            source_ref="meeting-manifest:2026-06-01",
            event_at="2026-06-01T09:00:00+05:30",
            captured_at="2026-06-01T09:32:00+05:30",
            ingested_at="2026-06-01T10:00:00+05:30",
            lineage_refs=LINEAGE,
            privacy="private_default",
            data_health="ready",
        )
        self.assertEqual(row["data_type"], "meeting")
        self.assertEqual(row["event_at"], "2026-06-01T09:00:00+05:30")
        self.assertEqual(row["captured_at"], "2026-06-01T09:32:00+05:30")
        self.assertEqual(row["ingested_at"], "2026-06-01T10:00:00+05:30")
        self.assertEqual(row["metadata"]["meeting_id"], "meeting-2026-06-01")
        self.assertNotIn("transcript", json.dumps(row).lower())
        self.assertNotIn("media", json.dumps(row).lower())

    def test_x_tweet_is_per_tweet_and_keeps_only_comment_count_metadata(self) -> None:
        row = build_x_tweet_timeline_row(
            tweet_id="181234567890",
            tweet_url="https://x.com/pratik/status/181234567890",
            event_at="2026-05-28T00:15:03Z",
            captured_at="2026-05-28T00:20:00Z",
            ingested_at="2026-06-01T08:00:00+05:30",
            comment_count=7,
            lineage_refs=LINEAGE,
            privacy="internal",
            data_health="ready",
        )
        self.assertEqual(row["data_type"], "x_tweet")
        self.assertEqual(row["metadata"], {"tweet_id": "181234567890", "comment_count": 7})
        self.assertIn("x-tweet:181234567890", row["source_refs"])

    def test_x_comment_marks_inferred_event_time_when_comment_time_is_missing(self) -> None:
        row = build_x_comment_timeline_row(
            comment_id="comment-1",
            tweet_id="tweet-1",
            tweet_event_at="2026-05-28T00:15:03Z",
            captured_at="2026-05-28T00:20:00Z",
            ingested_at="2026-06-01T08:00:00+05:30",
            lineage_refs=LINEAGE,
            privacy="internal",
            data_health="partial",
        )
        self.assertEqual(row["event_at"], "2026-05-28T00:15:03+00:00")
        self.assertTrue(row["metadata"]["event_at_inferred_from_tweet"])

        known = build_x_comment_timeline_row(
            comment_id="comment-2",
            tweet_id="tweet-1",
            tweet_event_at="2026-05-28T00:15:03Z",
            comment_event_at="2026-05-28T00:16:00Z",
            captured_at="2026-05-28T00:20:00Z",
            ingested_at="2026-06-01T08:00:00+05:30",
            lineage_refs=LINEAGE,
            privacy="internal",
            data_health="ready",
        )
        self.assertEqual(known["event_at"], "2026-05-28T00:16:00+00:00")
        self.assertFalse(known["metadata"]["event_at_inferred_from_tweet"])

    def test_ai_chat_uses_common_provider_lane_conversation_ref(self) -> None:
        row = build_ai_chat_timeline_row(
            provider="OpenAI",
            source_lane="chatgpt-web",
            conversation_id="conv 123",
            event_at="2026-05-31T12:00:00Z",
            captured_at="2026-06-01T07:00:00+05:30",
            ingested_at="2026-06-01T08:00:00+05:30",
            turn_count=12,
            lineage_refs=LINEAGE,
            privacy="private_default",
            data_health="ready",
        )
        self.assertEqual(row["data_type"], "ai_chat")
        self.assertEqual(row["source_refs"], ["ai-chat:openai:chatgpt-web:conv-123"])
        self.assertEqual(row["metadata"]["provider"], "openai")
        self.assertEqual(row["metadata"]["source_lane"], "chatgpt-web")
        self.assertEqual(row["metadata"]["turn_count"], 12)
        self.assertNotIn("message_text", json.dumps(row))

    def test_project_tree_sync_uses_synced_at_as_event_time(self) -> None:
        row = build_project_tree_sync_timeline_row(
            sync_id="sync-2026-06-01",
            source_project_id="switchboard",
            source_root_id="switchboard-root",
            target_project_id="agent-ops",
            target_root_id="agent-ops-root",
            synced_at="2026-06-01T08:30:00+05:30",
            captured_at="2026-06-01T08:31:00+05:30",
            ingested_at="2026-06-01T08:32:00+05:30",
            lineage_refs=LINEAGE,
            privacy="internal",
            data_health="ready",
        )
        self.assertEqual(row["data_type"], "project_tree_sync")
        self.assertEqual(row["event_at"], "2026-06-01T08:30:00+05:30")
        self.assertIn("project:switchboard", row["source_refs"])
        self.assertEqual(row["metadata"]["source_root_id"], "switchboard-root")

    def test_builders_require_lineage_privacy_and_data_health(self) -> None:
        signature = inspect.signature(build_meeting_timeline_row)
        self.assertEqual(signature.parameters["lineage_refs"].default, inspect.Parameter.empty)
        self.assertEqual(signature.parameters["privacy"].default, inspect.Parameter.empty)
        self.assertEqual(signature.parameters["data_health"].default, inspect.Parameter.empty)

        with self.assertRaises(SourceRegistryError):
            build_x_tweet_timeline_row(
                tweet_id="tweet-1",
                tweet_url="https://x.com/p/status/tweet-1",
                event_at="2026-05-28T00:15:03Z",
                captured_at="2026-05-28T00:20:00Z",
                ingested_at="2026-06-01T08:00:00+05:30",
                comment_count=0,
                lineage_refs=(),
                privacy="internal",
                data_health="ready",
            )

    def test_raw_payload_fields_are_rejected(self) -> None:
        with self.assertRaises(SourceRegistryError):
            build_ai_chat_timeline_row(
                provider="claude",
                source_lane="web",
                conversation_id="conv-1",
                event_at="2026-05-31T12:00:00Z",
                captured_at="2026-06-01T07:00:00+05:30",
                ingested_at="2026-06-01T08:00:00+05:30",
                turn_count=1,
                lineage_refs=LINEAGE,
                privacy="private_default",
                data_health="ready",
                metadata={"messages": ["do not commit chat text"]},
            )


if __name__ == "__main__":
    unittest.main()
