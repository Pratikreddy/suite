from __future__ import annotations

import json
import sqlite3
import unittest

from suite.walls.timeline_records import build_ai_chat_timeline_row, build_meeting_timeline_row
from suite.walls.timeline_spine import JSON_COLUMNS, TIMELINE_TABLE_NAME, TimelineSpineError
from suite.walls.timeline_sqlite import (
    connect_timeline_db,
    count_timeline_rows,
    count_timeline_rows_by_data_type,
    count_timeline_rows_by_data_type_source_system,
    count_timeline_rows_by_source_system,
    insert_timeline_row,
    insert_timeline_rows,
    migrate_timeline_db,
)


LINEAGE = ("source:manifest", "parser:sqlite-runner")


def meeting_row(**overrides):
    values = {
        "meeting_id": "meeting-2026-06-01",
        "source_ref": "meeting-manifest:2026-06-01",
        "event_at": "2026-06-01T09:00:00+05:30",
        "captured_at": "2026-06-01T09:32:00+05:30",
        "ingested_at": "2026-06-01T10:00:00+05:30",
        "lineage_refs": LINEAGE,
        "privacy": "private_default",
        "data_health": "metadata_only",
        "metadata": {"duration_sec": 1200, "content_embedded": False},
    }
    values.update(overrides)
    return build_meeting_timeline_row(**values)


def ai_chat_row(**overrides):
    values = {
        "provider": "OpenAI",
        "source_lane": "chatgpt-web",
        "conversation_id": "conv-1",
        "event_at": "2026-05-31T12:00:00Z",
        "captured_at": "2026-06-01T07:00:00+05:30",
        "ingested_at": "2026-06-01T08:00:00+05:30",
        "turn_count": 12,
        "lineage_refs": LINEAGE,
        "privacy": "private_default",
        "data_health": "metadata_only",
    }
    values.update(overrides)
    return build_ai_chat_timeline_row(**values)


class TimelineSqliteRunnerTests(unittest.TestCase):
    def connection(self):
        connection = connect_timeline_db()
        self.addCleanup(connection.close)
        return connection

    def test_migrates_table_only_when_called(self) -> None:
        connection = self.connection()
        with self.assertRaises(sqlite3.OperationalError):
            count_timeline_rows(connection)
        migrate_timeline_db(connection)
        self.assertEqual(count_timeline_rows(connection), 0)
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (TIMELINE_TABLE_NAME,),
        ).fetchone()
        self.assertEqual(table["name"], TIMELINE_TABLE_NAME)

    def test_inserts_normalized_converter_rows_and_counts_total(self) -> None:
        connection = self.connection()
        migrate_timeline_db(connection)
        inserted = insert_timeline_rows(connection, [meeting_row(), ai_chat_row()])
        self.assertEqual(inserted, 2)
        self.assertEqual(count_timeline_rows(connection), 2)

    def test_duplicate_insert_raises_stable_integrity_error(self) -> None:
        connection = self.connection()
        migrate_timeline_db(connection)
        row = meeting_row()
        insert_timeline_row(connection, row)
        with self.assertRaises(sqlite3.IntegrityError):
            insert_timeline_row(connection, row)
        self.assertEqual(count_timeline_rows(connection), 1)

    def test_json_columns_are_valid_json_text(self) -> None:
        connection = self.connection()
        migrate_timeline_db(connection)
        timeline_id = insert_timeline_row(connection, meeting_row())
        stored = connection.execute(
            f"SELECT lineage_refs, tags, metadata FROM {TIMELINE_TABLE_NAME} WHERE timeline_id = ?",
            (timeline_id,),
        ).fetchone()
        for column in JSON_COLUMNS:
            self.assertEqual(connection.execute("SELECT json_valid(?) AS ok", (stored[column],)).fetchone()["ok"], 1)
        self.assertEqual(json.loads(stored["lineage_refs"]), list(LINEAGE))
        self.assertFalse(json.loads(stored["metadata"])["content_embedded"])

    def test_runner_rejects_raw_payload_fields_before_insert(self) -> None:
        connection = self.connection()
        migrate_timeline_db(connection)
        row = meeting_row()
        row["metadata"] = {"messages": ["do not store raw chat"]}
        with self.assertRaisesRegex(TimelineSpineError, "raw timeline payload"):
            insert_timeline_row(connection, row)
        self.assertEqual(count_timeline_rows(connection), 0)

    def test_counts_by_data_type_and_source_system(self) -> None:
        connection = self.connection()
        migrate_timeline_db(connection)
        insert_timeline_rows(
            connection,
            [
                meeting_row(),
                meeting_row(meeting_id="meeting-2", source_ref="meeting-manifest:2"),
                ai_chat_row(),
            ],
        )
        self.assertEqual(count_timeline_rows_by_data_type(connection), {"ai_chat": 1, "meeting": 2})
        self.assertEqual(
            count_timeline_rows_by_source_system(connection),
            {"ai-chat-openai-chatgpt-web": 1, "palimpsest-meeting": 2},
        )
        self.assertEqual(
            count_timeline_rows_by_data_type_source_system(connection),
            [
                {"data_type": "ai_chat", "source_system": "ai-chat-openai-chatgpt-web", "count": 1},
                {"data_type": "meeting", "source_system": "palimpsest-meeting", "count": 2},
            ],
        )


if __name__ == "__main__":
    unittest.main()
