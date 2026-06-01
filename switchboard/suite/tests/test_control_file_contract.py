from __future__ import annotations

import json
import unittest
from unittest import mock

from suite.walls.control_file.control_file import (
    ALLOWED_NODE_ACTIONS,
    ControlFileError,
    build_project_note,
    validate_node_action,
)


GENERATED_AT = "2026-06-02T09:00:00+05:30"


class ControlFileContractTests(unittest.TestCase):
    def note(self, **overrides):
        data = {
            "project_id": "project:suite:switchboard",
            "company_id": "company:suite",
            "frontend_ports": [5173, "3000", 5173],
            "backend_ports": [8009, 8010],
            "dependency_notes": "Needs Palimpsest export and local git metadata.",
            "agent_note": "One place for agents to update current project state.",
            "node_health": {"status": "healthy", "last_check": GENERATED_AT},
            "source_refs": [
                {"source_ref_id": "agent-ops-row:control-file", "label": "Agent Ops source row"},
                {"source_ref_id": "project-tree:switchboard", "label": "Project tree metadata"},
            ],
            "generated_at": GENERATED_AT,
            "updated_at": GENERATED_AT,
        }
        data.update(overrides)
        return data

    def test_valid_control_file_project_note_contract(self):
        note = build_project_note(self.note())

        self.assertEqual(note["schema_version"], "switchboard-control-file-project-note-v1")
        self.assertEqual(note["project_id"], "project:suite:switchboard")
        self.assertEqual(note["company_id"], "company:suite")
        self.assertEqual(note["frontend_ports"], [3000, 5173])
        self.assertEqual(note["backend_ports"], [8009, 8010])
        self.assertEqual(note["node_health"]["status"], "healthy")
        self.assertEqual(note["node_action_contract"]["allowed_actions"], list(ALLOWED_NODE_ACTIONS))

    def test_node_actions_allow_only_sync_and_check(self):
        self.assertEqual(validate_node_action("sync_node"), "sync_node")
        self.assertEqual(validate_node_action("Check Node"), "check_node")

        for action in ("deploy", "restart", "ssh", "sftp", "scp", "rsync", "scheduler", "execute", "run_command"):
            with self.subTest(action=action):
                with self.assertRaises(ControlFileError):
                    validate_node_action(action)

    def test_port_validation_rejects_invalid_ports(self):
        invalid_values = [0, 65536, "abc", True]
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(ControlFileError):
                    build_project_note(self.note(frontend_ports=[value]))

    def test_redacts_secret_keys_and_rejects_secret_shaped_text(self):
        note = build_project_note(self.note(node_health={"status": "ok", "token": "sk-not-serialized"}))
        self.assertEqual(note["node_health"]["token"], "[redacted]")
        self.assertNotIn("sk-not-serialized", json.dumps(note))

        with self.assertRaises(ControlFileError):
            build_project_note(self.note(agent_note="OPENAI_API_KEY=abc123"))

    def test_deterministic_output_and_no_io_side_effects(self):
        source_refs = [
            {"source_ref_id": "z-ref", "label": "Z"},
            {"source_ref_id": "a-ref", "label": "A"},
            {"source_ref_id": "z-ref", "label": "Z duplicate"},
        ]
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    first = build_project_note(self.note(source_refs=source_refs, backend_ports=[8010, 8009]))
                    second = build_project_note(self.note(source_refs=list(reversed(source_refs)), backend_ports=[8009, 8010]))

        self.assertEqual(first, second)
        self.assertEqual([item["source_ref_id"] for item in first["source_refs"]], ["a-ref", "z-ref"])


if __name__ == "__main__":
    unittest.main()
