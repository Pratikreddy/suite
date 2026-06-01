from __future__ import annotations

import unittest
from dataclasses import dataclass

from suite.walls.timeline_query import count_suite_item_lines, filter_project_timeline_rows
from suite.walls.timeline_records import build_ai_chat_timeline_row


@dataclass(frozen=True)
class TimelineRow:
    project_id: str
    data_type: str
    privacy: str
    prompt_use_policy: str
    row_id: str


class PalimpsestTimelineQueryTests(unittest.TestCase):
    def test_filters_to_one_project_and_allowed_metadata_only(self) -> None:
        rows = [
            {"project_id": "alpha", "data_type": "summary", "privacy": "internal", "prompt_use_policy": "summary_only", "row_id": "keep"},
            {"project_id": "beta", "data_type": "summary", "privacy": "internal", "prompt_use_policy": "summary_only", "row_id": "other-project"},
            {"project_id": "alpha", "data_type": "raw_text", "privacy": "internal", "prompt_use_policy": "summary_only", "row_id": "raw"},
            {"project_id": "alpha", "data_type": "summary", "privacy": "private_default", "prompt_use_policy": "summary_only", "row_id": "private"},
            {"project_id": "alpha", "data_type": "summary", "privacy": "internal", "prompt_use_policy": "private_no_prompt", "row_id": "prompt-blocked"},
        ]
        result = filter_project_timeline_rows(rows, project_id="alpha")
        self.assertEqual([row["row_id"] for row in result], ["keep"])

    def test_accepts_row_objects_and_prompt_policy_alias(self) -> None:
        object_row = TimelineRow("palimpsest", "bric_metadata", "manager-private", "metadata_only", "object")
        alias_row = {"project_id": "palimpsest", "data_type": "metadata", "privacy": "public", "prompt_policy": "no_raw", "row_id": "alias"}
        result = filter_project_timeline_rows([object_row, alias_row], project_id="palimpsest")
        self.assertEqual(result, [object_row, alias_row])

    def test_defaults_allow_metadata_only_timeline_builder_rows(self) -> None:
        row = build_ai_chat_timeline_row(
            provider="openai",
            source_lane="chatgpt-web",
            conversation_id="conv-1",
            event_at="2026-06-01T09:00:00+05:30",
            captured_at="2026-06-01T09:01:00+05:30",
            ingested_at="2026-06-01T09:02:00+05:30",
            turn_count=2,
            lineage_refs=("source:chat-export",),
            privacy="internal",
            data_health="ready",
        )
        self.assertEqual(filter_project_timeline_rows([row], project_id="palimpsest"), [row])

    def test_blank_project_id_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            filter_project_timeline_rows([], project_id=" ")

    def test_counts_lines_by_suite_sub_subsub_and_bric(self) -> None:
        stats = [
            {"suite_item": "palimpsest", "sub": "timeline", "subsub": "query", "bric_id": "P-TQ", "line_count": 20},
            {"suite_item": "palimpsest", "sub": "timeline", "subsub": "query", "bric_id": "P-TQ", "line_count": 7},
            {"suite_item": "palimpsest", "sub": "timeline", "subsub": "counters", "bric_id": "P-LOC", "lines": 11},
            {"suite_item": "switchboard", "subsuite": "registry", "bric": "S-REG", "loc": 5},
        ]
        counts = count_suite_item_lines(stats)
        self.assertEqual(counts["line_count"], 43)
        self.assertEqual(counts["file_count"], 4)
        palimpsest = counts["suite_items"]["palimpsest"]
        self.assertEqual(palimpsest["line_count"], 38)
        self.assertEqual(palimpsest["subs"]["timeline"]["subsubs"]["query"]["brics"]["P-TQ"], {"line_count": 27, "file_count": 2})
        self.assertEqual(palimpsest["subs"]["timeline"]["subsubs"]["counters"]["brics"]["P-LOC"]["line_count"], 11)
        self.assertEqual(counts["suite_items"]["switchboard"]["subs"]["registry"]["subsubs"]["none"]["brics"]["S-REG"]["line_count"], 5)

    def test_counter_rejects_missing_or_negative_lines(self) -> None:
        with self.assertRaises(ValueError):
            count_suite_item_lines([{"suite_item": "palimpsest"}])
        with self.assertRaises(ValueError):
            count_suite_item_lines([{"suite_item": "palimpsest", "line_count": -1}])


if __name__ == "__main__":
    unittest.main()
