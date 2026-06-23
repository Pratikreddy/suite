from __future__ import annotations

import json
import unittest

from suite.tests.paths import contract_path
from suite.walls.source_registry.complaint_patterns import (
    LABELS,
    build_complaint_pattern_records,
    validate_complaint_pattern_record,
)
from suite.walls.source_registry.registry import SourceRegistryError


BASE_CANDIDATE = {
    "pattern_id": "P3-B05-001",
    "summary": "Builder kept widening approved scope after correction.",
    "affected_root": "agent_ops",
    "label": "autonomy",
    "recommended_guardrail": "Require explicit approval before expanding a manager-only task.",
    "confidence": 0.84,
    "source_refs": ["source_palimpsest_chatgpt_export_001"],
    "raw_source_refs": ["raw_agent-ops-notes_abc123"],
    "evidence_refs": ["ai-conversation:scope-correction-001"],
}


class Phase3ComplaintPatternTests(unittest.TestCase):
    def test_schema_is_ref_only_and_uses_strict_labels(self):
        schema = json.loads(contract_path("complaint-pattern.schema.json").read_text())
        self.assertCountEqual(schema["properties"]["label"]["enum"], LABELS)
        self.assertIn("raw_source_refs", schema["required"])
        self.assertIn("source_refs", schema["required"])
        self.assertNotIn("raw_text", schema["properties"])
        self.assertIn('"transcript"', json.dumps(schema))

    def test_builds_compact_pattern_records_from_supplied_refs(self):
        records = build_complaint_pattern_records(
            ["ai-ingest-manifest:p3-b04"],
            [BASE_CANDIDATE],
            reviewer_id="reviewer:codex-manager",
        )
        self.assertEqual(
            records,
            [
                {
                    "pattern_id": "p3-b05-001",
                    "summary": "Builder kept widening approved scope after correction.",
                    "affected_root": "agent_ops",
                    "label": "autonomy",
                    "recommended_guardrail": "Require explicit approval before expanding a manager-only task.",
                    "confidence": 0.84,
                    "reviewer_id": "reviewer:codex-manager",
                    "manifest_refs": ["ai-ingest-manifest:p3-b04"],
                    "source_refs": ["source_palimpsest_chatgpt_export_001"],
                    "raw_source_refs": ["raw_agent-ops-notes_abc123"],
                    "evidence_refs": ["ai-conversation:scope-correction-001"],
                }
            ],
        )
        self.assertNotIn("private venting", json.dumps(records))

    def test_accepts_common_supplied_source_refs(self):
        candidate = dict(BASE_CANDIDATE)
        del candidate["source_refs"]
        del candidate["raw_source_refs"]
        record = build_complaint_pattern_records(
            ["ai-ingest-manifest:p3-b04"],
            [candidate],
            reviewer_id="reviewer",
            source_refs=["source_common"],
            raw_source_refs=["raw_common"],
        )[0]
        self.assertEqual(record["source_refs"], ["source_common"])
        self.assertEqual(record["raw_source_refs"], ["raw_common"])

    def test_rejects_missing_reviewer_and_missing_source_refs(self):
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [BASE_CANDIDATE], reviewer_id="")
        missing_source = dict(BASE_CANDIDATE)
        missing_source["source_refs"] = []
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [missing_source], reviewer_id="reviewer")
        missing_raw = dict(BASE_CANDIDATE)
        missing_raw["raw_source_refs"] = []
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [missing_raw], reviewer_id="reviewer")

    def test_rejects_duplicate_ids_and_invalid_labels(self):
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(
                ["ai-ingest-manifest:p3-b04"],
                [BASE_CANDIDATE, dict(BASE_CANDIDATE)],
                reviewer_id="reviewer",
            )
        invalid = dict(BASE_CANDIDATE, pattern_id="other", label="feature_request")
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [invalid], reviewer_id="reviewer")

    def test_rejects_embedded_raw_content_anywhere(self):
        for key in ("raw_text", "content", "transcript", "messages"):
            bad = dict(BASE_CANDIDATE, pattern_id=f"bad-{key}", source_refs=[{"ref": "source_ok", key: "private"}])
            with self.assertRaises(SourceRegistryError):
                build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [bad], reviewer_id="reviewer")
            empty = dict(BASE_CANDIDATE, pattern_id=f"empty-{key}", **{key: ""})
            with self.assertRaises(SourceRegistryError):
                build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [empty], reviewer_id="reviewer")

    def test_clean_fields_do_not_copy_raw_venting_language(self):
        bad = dict(BASE_CANDIDATE, pattern_id="raw-language", summary="agent kept fucking widening scope")
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [bad], reviewer_id="reviewer")

    def test_task_like_candidates_need_work_ledger_ref(self):
        taskish = dict(BASE_CANDIDATE, pattern_id="taskish", type="task")
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [taskish], reviewer_id="reviewer")
        taskish["work_ledger_ref"] = "work-ledger:p3-b05-approved"
        record = build_complaint_pattern_records(["ai-ingest-manifest:p3-b04"], [taskish], reviewer_id="reviewer")[0]
        self.assertEqual(record["work_ledger_ref"], "work-ledger:p3-b05-approved")
        validate_complaint_pattern_record(record)

    def test_confidence_must_be_bounded(self):
        with self.assertRaises(SourceRegistryError):
            build_complaint_pattern_records(
                ["ai-ingest-manifest:p3-b04"],
                [dict(BASE_CANDIDATE, pattern_id="too-high", confidence=1.1)],
                reviewer_id="reviewer",
            )


if __name__ == "__main__":
    unittest.main()
