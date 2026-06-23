from __future__ import annotations

import json
import unittest

from suite.walls.source_registry.meeting_metadata import build_meeting_backfill_report, build_meeting_metadata_record
from suite.walls.source_registry.registry import SourceRegistryError, SourceRecord, validate_source_record


CREATED = "2026-06-01T11:40:00+05:30"


class Phase3MeetingMetadataTests(unittest.TestCase):
    def manifest(self, **overrides):
        data = {
            "meeting_id": "2026-06-01_screen-recording",
            "status": "transcript_complete_whisper_fallback",
            "updated_at_local": CREATED,
            "source": {
                "path": "/Users/p/Desktop/Screen Recording 2026-06-01 at 11.03.57 AM.mov",
                "preserved_original": True,
                "metadata": {"duration_sec": 993.2, "size_bytes": 1375958741},
            },
            "artifacts": {
                "compressed_proxy": "/local/compressed/source_proxy.mp4",
                "transcript_text": "/local/transcripts/source_proxy.txt",
                "screenshots_mlx": "/local/screenshots",
            },
        }
        data.update(overrides)
        return data

    def test_manifest_emits_source_record_and_raw_ref_without_payload(self):
        row = build_meeting_metadata_record(self.manifest(), manifest_ref="old-meetings/2026-06-01/manifest.json")
        record = SourceRecord.from_mapping(row["source_record"])
        validate_source_record(record)
        self.assertEqual(record.source_type, "meeting")
        self.assertEqual(record.sync_status, "ready")
        self.assertEqual(record.prompt_use_policy, "private_no_prompt")
        self.assertTrue(record.manual_review_required)
        self.assertTrue(record.metadata["media_omitted"])
        self.assertFalse(record.metadata["content_embedded"])
        self.assertTrue(row["raw_source_ref"]["media_omitted"])
        dumped = json.dumps(row)
        self.assertNotIn("raw_text", dumped)
        self.assertNotIn("binary_media", dumped)

    def test_running_manifest_is_partial_not_default_context(self):
        row = build_meeting_metadata_record(
            self.manifest(status="running", artifacts={}),
            manifest_ref="old-meetings/running/manifest.json",
        )
        record = SourceRecord.from_mapping(row["source_record"])
        self.assertEqual(record.sync_status, "partial")
        self.assertEqual(row["artifact_summary"]["artifact_count"], 0)

    def test_raw_transcript_payload_is_rejected(self):
        with self.assertRaises(SourceRegistryError):
            build_meeting_metadata_record(
                self.manifest(transcript="private words"),
                manifest_ref="old-meetings/bad/manifest.json",
            )

    def test_backfill_report_wraps_reconciliation_without_schema_pollution(self):
        rows = [
            build_meeting_metadata_record(self.manifest(), manifest_ref="old-meetings/ready/manifest.json"),
            build_meeting_metadata_record(
                self.manifest(meeting_id="2026-05-29_screen-recording", status="running"),
                manifest_ref="old-meetings/partial/manifest.json",
            ),
        ]
        report = build_meeting_backfill_report(rows, input_refs=["old-palimpsest-meeting-library"])
        self.assertEqual(report["schema_version"], "meeting-metadata-backfill-v0")
        self.assertEqual(report["meeting_backfill"]["meeting_count"], 2)
        self.assertEqual(report["meeting_backfill"]["media_omitted_count"], 2)
        self.assertNotIn("meeting_backfill", report["reconciliation"])
        self.assertTrue(report["input_hash"].startswith("sha256:"))


if __name__ == "__main__":
    unittest.main()
