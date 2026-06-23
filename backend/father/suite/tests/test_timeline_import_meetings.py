from __future__ import annotations

import copy
import json
import unittest

from suite.walls.timeline_import_meetings import DEFAULT_SWEEP_PATH, build_meeting_timeline_import, import_meeting_timeline_file


RAW_PAYLOAD_KEYS = {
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
}


def _payload() -> dict:
    return json.loads(DEFAULT_SWEEP_PATH.read_text())


def _raw_payload_keys(value) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in RAW_PAYLOAD_KEYS and item not in (None, "", [], {}, ()):
                found.append(key)
            found.extend(_raw_payload_keys(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_raw_payload_keys(item))
    return found


class MeetingTimelineImportTests(unittest.TestCase):
    def test_current_sweep_converts_eight_records_without_rejects(self) -> None:
        result = import_meeting_timeline_file()
        self.assertEqual(result["counts"], {"source_records": 8, "timeline_rows": 8, "rejects": 0})
        self.assertEqual(len(result["rows"]), 8)
        self.assertEqual(result["rejects"], [])
        self.assertTrue(all(row["data_type"] == "meeting" for row in result["rows"]))

    def test_rows_are_metadata_only_and_preserve_contract_fields(self) -> None:
        rows = import_meeting_timeline_file()["rows"]
        self.assertEqual(_raw_payload_keys(rows), [])
        dumped = json.dumps(rows).lower()
        for forbidden in ("raw_storage_ref", "/users/p/", ".mp4", ".mov"):
            self.assertNotIn(forbidden, dumped)
        expected_meta = {
            "display_name",
            "source_record_id",
            "raw_source_ref_id",
            "uri",
            "project_id",
            "source_owner_id",
            "source_type",
            "raw_source_type",
            "source_status",
            "sync_status",
            "exposure",
            "privacy",
            "prompt_use_policy",
            "raw_prompt_use_policy",
            "summary_ref",
            "raw_summary_ref",
            "review_status",
            "summary_review_status",
            "manual_review_required",
            "raw_manual_review_required",
            "content_embedded",
            "raw_content_included",
            "media_omitted",
            "artifact_count",
            "artifact_keys",
            "artifact_key_count",
            "media_artifact_refs",
            "media_artifact_count",
            "transcript_artifact_refs",
            "transcript_artifact_count",
            "source_size_bytes",
            "duration_sec",
        }
        for row in rows:
            metadata = row["metadata"]
            self.assertEqual(row["privacy"], "private_default")
            self.assertEqual(row["data_health"], "ready")
            self.assertIn(f"meeting:{metadata['meeting_id']}", row["lineage_refs"])
            self.assertTrue(expected_meta <= metadata.keys())
            self.assertEqual(metadata["display_name"], metadata["meeting_id"])
            self.assertTrue(metadata["uri"].startswith("palimpsest://meeting/"))
            self.assertEqual(metadata["project_id"], "palimpsest")
            self.assertEqual(metadata["source_owner_id"], "palimpsest")
            self.assertEqual(metadata["source_type"], "meeting")
            self.assertEqual(metadata["raw_source_type"], "other")
            self.assertEqual(metadata["sync_status"], "ready")
            self.assertEqual(metadata["exposure"], "private_default")
            self.assertEqual(metadata["prompt_use_policy"], "private_no_prompt")
            self.assertEqual(metadata["raw_prompt_use_policy"], "private_no_prompt")
            self.assertEqual(metadata["review_status"], "pending")
            self.assertEqual(metadata["summary_review_status"], "pending")
            self.assertTrue(metadata["manual_review_required"])
            self.assertTrue(metadata["raw_manual_review_required"])
            self.assertFalse(metadata["content_embedded"])
            self.assertFalse(metadata["raw_content_included"])
            self.assertTrue(metadata["media_omitted"])
            self.assertEqual(metadata["artifact_count"], len(metadata["artifact_keys"]))
            self.assertEqual(metadata["artifact_key_count"], len(metadata["artifact_keys"]))
            self.assertEqual(metadata["media_artifact_count"], len(metadata["media_artifact_refs"]))
            self.assertEqual(metadata["transcript_artifact_count"], len(metadata["transcript_artifact_refs"]))
            self.assertGreater(metadata["source_size_bytes"], 0)
            self.assertGreater(metadata["duration_sec"], 0)

    def test_event_capture_and_ingest_timestamps_follow_meeting_gate(self) -> None:
        result = import_meeting_timeline_file()
        rows = {row["metadata"]["meeting_id"]: row for row in result["rows"]}
        precise = rows["2026-06-01_screen-recording-2026-06-01-at-11-03-57-am"]
        self.assertEqual(precise["event_at"], "2026-06-01T11:03:57+05:30")
        self.assertEqual(precise["metadata"]["event_at_precision"], "second")
        self.assertEqual(precise["captured_at"], "2026-06-01T13:10:00+05:30")
        self.assertEqual(precise["ingested_at"], "2026-06-01T13:10:00+05:30")

        date_only = rows["2026-05-04_meeting-1-screen-recording-2026-05-04-compressed"]
        self.assertEqual(date_only["event_at"], "2026-05-04T00:00:00+05:30")
        self.assertEqual(date_only["metadata"]["event_at_precision"], "date")

    def test_caller_supplied_ingested_at_overrides_manifest_generated_at(self) -> None:
        result = import_meeting_timeline_file(ingested_at="2026-06-01T14:00:00+05:30")
        self.assertEqual({row["ingested_at"] for row in result["rows"]}, {"2026-06-01T14:00:00+05:30"})
        self.assertEqual(result["ingested_at"], "2026-06-01T14:00:00+05:30")

    def test_stable_ids_are_recomputed_from_source_fields(self) -> None:
        first = import_meeting_timeline_file()["rows"]
        second = import_meeting_timeline_file()["rows"]
        first_ids = [row["timeline_id"] for row in first]
        self.assertEqual(first_ids, [row["timeline_id"] for row in second])
        self.assertEqual(len(first_ids), len(set(first_ids)))

    def test_record_without_derivable_event_time_is_rejected(self) -> None:
        payload = _payload()
        record = copy.deepcopy(payload["records"][0])
        record["meeting_id"] = "meeting-without-date"
        record["manifest_ref"] = "old-palimpsest-meeting-library/no-date/manifest.json"
        record["source_record"]["display_name"] = "meeting without date"
        record["source_record"]["raw_storage_ref"] = "palimpsest-meeting-manifest:no-date"
        record["source_record"]["metadata"]["meeting_id"] = "meeting-without-date"
        record["raw_source_ref"]["raw_storage_ref"] = "raw-storage:palimpsest-meeting-source:no-date"
        payload["records"] = [record]
        result = build_meeting_timeline_import(payload)
        self.assertEqual(result["counts"], {"source_records": 1, "timeline_rows": 0, "rejects": 1})
        self.assertIn("event_at not safely derivable", result["rejects"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
