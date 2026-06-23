from __future__ import annotations

import json
import unittest

from suite.walls.timeline_spine import (
    COMMON_COLUMNS,
    JSON_COLUMNS,
    TIMELINE_TABLE_NAME,
    TimelineSpineError,
    generate_timeline_id,
    normalize_timeline_row,
    timeline_spine_ddl,
    timeline_spine_ddl_statements,
)


def row(**overrides):
    values = {
        "project_id": "palimpsest",
        "source_system": "meeting_bric",
        "source_ref": "meeting:2026-06-01-screen-recording",
        "data_type": "meeting",
        "event_at": "2026-06-01T11:03:57+05:30",
        "captured_at": "2026-06-01T11:24:00+05:30",
        "ingested_at": "2026-06-01T13:00:00+05:30",
        "lineage_refs": ["manifest:meeting-2026-06-01", "raw-source:screen-recording"],
        "privacy": "private_default",
        "data_health": "metadata_only",
        "tags": ["meeting", "suite"],
        "metadata": {"content_embedded": False, "duration_sec": 1200},
    }
    values.update(overrides)
    return values


class PalimpsestTimelineSpineTests(unittest.TestCase):
    def test_normalizes_row_and_generates_stable_timeline_id(self):
        normalized = normalize_timeline_row(row())
        expected_id = generate_timeline_id(
            project_id="palimpsest",
            source_system="meeting_bric",
            source_ref="meeting:2026-06-01-screen-recording",
            data_type="meeting",
            event_at="2026-06-01T11:03:57+05:30",
        )
        self.assertEqual(normalized.timeline_id, expected_id)
        self.assertEqual(normalized.lineage_refs, ("manifest:meeting-2026-06-01", "raw-source:screen-recording"))
        self.assertEqual(normalized.tags, ("meeting", "suite"))

        sql_row = normalized.to_sql_row()
        self.assertEqual(tuple(sql_row), COMMON_COLUMNS)
        self.assertEqual(json.loads(sql_row["lineage_refs"]), list(normalized.lineage_refs))
        self.assertEqual(json.loads(sql_row["tags"]), list(normalized.tags))
        self.assertEqual(json.loads(sql_row["metadata"])["content_embedded"], False)

    def test_z_timestamp_is_normalized_and_duplicate_tags_are_removed(self):
        normalized = normalize_timeline_row(row(event_at="2026-06-01T05:33:57Z", tags=["tweet", "tweet", "x"]))
        self.assertEqual(normalized.event_at, "2026-06-01T05:33:57+00:00")
        self.assertEqual(normalized.tags, ("tweet", "x"))

    def test_supplied_matching_id_is_allowed_but_wrong_id_is_rejected(self):
        normalized = normalize_timeline_row(row())
        self.assertEqual(normalize_timeline_row(row(timeline_id=normalized.timeline_id)).timeline_id, normalized.timeline_id)
        with self.assertRaisesRegex(TimelineSpineError, "software-generated"):
            normalize_timeline_row(row(timeline_id="timeline_agent_written"))

    def test_rejects_missing_or_invalid_required_fields(self):
        for key in ("project_id", "source_system", "source_ref", "data_type", "privacy", "data_health"):
            with self.subTest(key=key), self.assertRaisesRegex(TimelineSpineError, f"{key} is required"):
                normalize_timeline_row(row(**{key: ""}))
        with self.assertRaisesRegex(TimelineSpineError, "lineage_refs is required"):
            normalize_timeline_row(row(lineage_refs=[]))

    def test_rejects_missing_invalid_or_timezone_free_timestamps(self):
        bad_values = {
            "missing": "",
            "invalid": "next Tuesday",
            "timezone_free": "2026-06-01T11:03:57",
        }
        for key in ("event_at", "captured_at", "ingested_at"):
            for label, value in bad_values.items():
                with self.subTest(key=key, label=label), self.assertRaises(TimelineSpineError):
                    normalize_timeline_row(row(**{key: value}))

    def test_rejects_non_json_metadata(self):
        with self.assertRaisesRegex(TimelineSpineError, "JSON serializable"):
            normalize_timeline_row(row(metadata={"bad": {object()}}))

    def test_rejects_raw_payload_metadata(self):
        with self.assertRaisesRegex(TimelineSpineError, "raw timeline payload"):
            normalize_timeline_row(row(metadata={"messages": ["private chat text"]}))
        for key in ("transcript_text", "media", "audio", "video", "image", "screenshot"):
            with self.subTest(key=key), self.assertRaisesRegex(TimelineSpineError, "raw timeline payload"):
                normalize_timeline_row(row(metadata={key: "/local/private-artifact"}))

    def test_exposes_sqlite_table_shape_without_opening_a_database(self):
        ddl = timeline_spine_ddl()
        statements = timeline_spine_ddl_statements()
        self.assertIn(f"CREATE TABLE IF NOT EXISTS {TIMELINE_TABLE_NAME}", ddl)
        for column in COMMON_COLUMNS:
            self.assertIn(column, ddl)
        for column in JSON_COLUMNS:
            self.assertIn(f"CHECK (json_valid({column}))", ddl)
        self.assertIn("UNIQUE (project_id, source_system, source_ref, data_type, event_at)", ddl)
        self.assertEqual(len(statements), 3)
        self.assertTrue(all(statement.endswith(";") for statement in statements))


if __name__ == "__main__":
    unittest.main()
