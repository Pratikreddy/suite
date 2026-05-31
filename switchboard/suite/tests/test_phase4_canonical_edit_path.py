from __future__ import annotations

import unittest
from unittest import mock

from suite.walls.canonical_editor.backend_paths import validate_backend_edit
from switchboard.canonical_edit_adapter import validate_switchboard_backend_edit


class Phase4CanonicalEditPathTests(unittest.TestCase):
    def decision(self, **overrides):
        data = {"allowed": True, "blocked": False, "approval_ref": "approval:p4-b06", "reviewer_id": "reviewer"}
        data.update(overrides)
        return data

    def candidate(self, **overrides):
        data = {
            "path_class": "work_ledger",
            "path": "suite/walls/work_ledger/switchboard_bridge.py",
            "before": "old line\n",
            "after": "new line\n",
            "work_item_id": "work:p4-b06",
            "approval_ref": "approval:p4-b06",
            "source_refs": ("source:p4-b06",),
        }
        data.update(overrides)
        return data

    def test_validates_approved_backend_edit_without_writing(self):
        result = validate_backend_edit(self.candidate(), self.decision())
        self.assertTrue(result["allowed"])
        self.assertEqual(result["normalized_path"], "suite/walls/work_ledger/switchboard_bridge.py")
        self.assertEqual(result["write_request"]["approval_ref"], "approval:p4-b06")

    def test_rejects_unsafe_path_secret_and_raw_block_edits(self):
        self.assertTrue(validate_backend_edit(self.candidate(path="../outside.py"), self.decision())["blocked"])
        secret = self.candidate(after="sk-" + "x" * 24)
        self.assertIn("secret-like", validate_backend_edit(secret, self.decision())["rejected_reason"])
        before = "## Raw\n```text\nprivate words\n```\n"
        raw = self.candidate(before=before, after=before.replace("private", "changed"))
        self.assertIn("raw protected", validate_backend_edit(raw, self.decision())["rejected_reason"])

    def test_path_class_and_approval_ref_must_match(self):
        wrong_class = self.candidate(path_class="approval_ledger")
        self.assertIn("path does not match", validate_backend_edit(wrong_class, self.decision())["rejected_reason"])
        denied = validate_backend_edit(self.candidate(), self.decision(allowed=False))
        self.assertIn("approved action gate", denied["rejected_reason"])
        mismatch = validate_backend_edit(self.candidate(), self.decision(approval_ref="other"))
        self.assertIn("approved action gate", mismatch["rejected_reason"])
        for decision in ({}, {"allowed": True}, {"approval_ref": "approval:p4-b06"}, {"allowed": "false", "approval_ref": "approval:p4-b06"}, None, "bad"):
            self.assertIn("approved action gate", validate_backend_edit(self.candidate(), decision)["rejected_reason"])

    def test_sensitive_allowlist_growth_requires_reviewer_note(self):
        item = self.candidate(path_class="canonical_editor", path="suite/walls/canonical_editor/backend_paths.py")
        self.assertIn("reviewer_note required", validate_backend_edit(item, self.decision())["rejected_reason"])
        self.assertTrue(validate_backend_edit({**item, "reviewer_note": "reviewed allowlist"}, self.decision())["allowed"])

    def test_generated_projection_writes_require_generator_metadata(self):
        item = self.candidate(path_class="projection", path="suite/projections/generated/task-list.md")
        self.assertIn("generated_by", validate_backend_edit(item, self.decision())["rejected_reason"])
        result = validate_backend_edit({**item, "generated_by": "suite-projection-generator"}, self.decision())
        self.assertEqual(result["write_request"]["kind"], "generated_projection")
        broad = self.candidate(
            path_class="projection",
            path="suite/projections/generated/arbitrary/deep/free_bloat.md",
            generated_by="suite-projection-generator",
        )
        self.assertIn("not allowlisted", validate_backend_edit(broad, self.decision())["rejected_reason"])

    def test_switchboard_adapter_is_thin_and_no_io(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    result = validate_switchboard_backend_edit(self.candidate(), self.decision())
        self.assertTrue(result["allowed"])


if __name__ == "__main__":
    unittest.main()
