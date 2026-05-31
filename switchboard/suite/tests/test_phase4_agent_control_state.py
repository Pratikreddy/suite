from __future__ import annotations

import json
import unittest
from unittest import mock

from suite.tests.paths import contract_path
from switchboard.agent_control_adapter import build_agent_control_state


class Phase4AgentControlStateTests(unittest.TestCase):
    def work_item(self):
        return {"work_item_id": "work:p4-b07", "project_id": "switchboard"}

    def bric(self):
        return {"id": "suite-v1-p4-b07-agent-control-state", "project_id": "switchboard"}

    def state(self, **overrides):
        args = {
            "work_item": self.work_item(),
            "bric_record": self.bric(),
            "approval_state": {"allowed": True, "approval_ref": "approval:p4-b07"},
            "assigned_role": "builder",
            "context_packet_ref": "context:p4-b07",
            "ledger_refs": ("work-ledger:p4-b07", "approval-ledger:p4-b07"),
            "last_evidence_ref": "test:p4-b07",
            "human_gate_state": {"required": False, "satisfied": True},
        }
        args.update(overrides)
        return build_agent_control_state(**args)

    def test_schema_declares_evidence_only_state(self):
        schema = json.loads(contract_path("agent-control-state.schema.json").read_text())
        self.assertEqual(schema["properties"]["execution_enabled"]["const"], False)
        self.assertIn("blocked_actions", schema["required"])
        self.assertIn("state_ref", schema["properties"])
        self.assertEqual(schema["properties"]["allowed_actions"]["minItems"], 1)
        self.assertEqual(schema["properties"]["blocked_actions"]["minItems"], 1)
        self.assertEqual(schema["properties"]["blocked_actions"]["items"]["properties"]["reason"]["minLength"], 1)
        self.assertEqual(schema["properties"]["ledger_refs"]["minItems"], 1)

    def test_builds_deterministic_control_state_without_execution(self):
        first = self.state()
        second = self.state()
        self.assertEqual(first, second)
        self.assertFalse(first["execution_enabled"])
        self.assertEqual(first["assigned_role"], "builder")
        self.assertIn("edit_assigned_files", first["allowed_actions"])
        self.assertTrue(first["state_ref"].startswith("agent-control:"))

    def test_blocked_actions_are_explicit_and_old_context_reuse_is_blocked(self):
        blocked = {row["action"]: row["reason"] for row in self.state()["blocked_actions"]}
        self.assertEqual(blocked["spawn_agent"], "state_is_not_command_authority")
        self.assertEqual(blocked["schedule_background_work"], "state_is_not_scheduler")
        self.assertEqual(blocked["reuse_polluted_agent"], "fresh_agent_required_for_new_work")
        self.assertEqual(blocked["self_promote_scope"], "assigned_role_is_fixed_by_manager")

    def test_human_gate_and_approval_blocks_are_state_only(self):
        state = self.state(approval_state={"allowed": False}, human_gate_state={"required": True, "satisfied": False})
        blocked = {row["action"]: row["reason"] for row in state["blocked_actions"]}
        self.assertEqual(blocked["write_or_complete"], "approval_gate_not_satisfied")
        self.assertEqual(blocked["human_gated_action"], "human_gate_required")
        self.assertTrue(state["requires_human_gate"])

    def test_role_cannot_self_promote_and_required_refs_are_enforced(self):
        self.assertEqual(self.state(assigned_role="admin")["assigned_role"], "observer")
        with self.assertRaises(ValueError):
            self.state(context_packet_ref="")
        with self.assertRaises(ValueError):
            self.state(ledger_refs=())

    def test_adapter_has_no_io_or_subprocess_side_effects(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                    state = self.state()
        self.assertFalse(state["execution_enabled"])


if __name__ == "__main__":
    unittest.main()
