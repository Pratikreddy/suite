from __future__ import annotations

import json
import unittest
from unittest import mock

from suite.walls.context_assembler.assembler import assemble_context_packet
from suite.walls.hook_injector.injector import (
    HookInjectorError,
    build_hook_injection_packet,
    build_provider_rejection,
    validate_provider,
)


class HookInjectorContractTests(unittest.TestCase):
    def context_packet(self):
        return assemble_context_packet(
            project_id="switchboard",
            active_work_item={
                "work_item_id": "work:hook-injector",
                "status": "active",
                "intent": "Build hook injector provider gate",
                "approval_gate": "suite-v1-provider-gate",
                "evidence_refs": ("test:hook-injector",),
            },
            bric_id="switchboard-v2-hook-injector",
            source_policy_decisions=(
                {
                    "source_record_id": "approved-context",
                    "project_id": "switchboard",
                    "privacy": "internal",
                    "prompt_use_policy": "summary_only",
                    "summary_ref": "summary:approved-context",
                    "policy_ref": "policy:approved-context",
                },
            ),
            complaint_pattern_summaries=({"pattern_id": "pattern:hook-scope", "summary_ref": "summary:hook-scope"},),
            mistake_guardrail_refs=("MISTAKES.md#hooks",),
        )

    def packet(self, provider="codex"):
        return build_hook_injection_packet(
            provider=provider,
            context_packet=self.context_packet(),
            context_items=(
                {
                    "ref": "context:item:1",
                    "content": "raw conversation text that must never be emitted",
                    "redaction_mode": "redacted_summary_only",
                },
            ),
        )

    def test_claude_and_codex_are_active_providers(self):
        for provider in ("claude", "codex", "Claude-Code"):
            with self.subTest(provider=provider):
                gate = validate_provider(provider)
                self.assertTrue(gate.active)
                self.assertIn(gate.normalized_provider, {"claude", "codex"})
                packet = self.packet(provider)
                self.assertEqual(packet["provider_gate"]["reason"], "active_provider")
                self.assertEqual(packet["mode"], "hook_injector_only")

    def test_gpt_openai_and_other_providers_are_archived(self):
        for provider, reason in (
            ("gpt", "gpt_openai_archived_for_now_palimpsest_ingests_conversations"),
            ("openai", "gpt_openai_archived_for_now_palimpsest_ingests_conversations"),
            ("gemini", "provider_archived_until_explicit_gate"),
        ):
            with self.subTest(provider=provider):
                gate_only = build_provider_rejection(provider)
                self.assertFalse(gate_only["accepted"])
                self.assertEqual(gate_only["provider_gate"]["reason"], reason)
                with self.assertRaisesRegex(HookInjectorError, reason):
                    self.packet(provider)

    def test_output_disables_ingest_storage_network_and_rag(self):
        packet = self.packet()
        self.assertEqual(
            packet["capabilities"],
            {
                "ingest_enabled": False,
                "storage_enabled": False,
                "network_enabled": False,
                "rag_enabled": False,
            },
        )
        self.assertFalse(packet["privacy"]["raw_conversation_stored"])
        self.assertFalse(packet["privacy"]["raw_payload_included"])

    def test_raw_payload_is_not_stored_or_emitted(self):
        packet = self.packet()
        encoded = json.dumps(packet, sort_keys=True)
        self.assertNotIn("raw conversation text that must never be emitted", encoded)
        self.assertNotIn('"content"', encoded)
        self.assertNotIn('"messages"', encoded)
        self.assertIn("SWITCHBOARD HOOK CONTEXT", packet["body"])
        self.assertIn("content_sha256", encoded)

    def test_output_is_deterministic(self):
        self.assertEqual(self.packet(), self.packet())

    def test_no_network_io_or_subprocess_side_effects(self):
        with mock.patch("builtins.open", side_effect=AssertionError("no open")):
            with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
                with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                    with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
                        with mock.patch("socket.socket", side_effect=AssertionError("no network")):
                            packet = self.packet()
        self.assertEqual(packet["generated"]["side_effects"], "none")


if __name__ == "__main__":
    unittest.main()
