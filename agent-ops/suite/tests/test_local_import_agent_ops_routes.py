from __future__ import annotations

import json
import unittest
from pathlib import Path


IMPORT_PATH = (
    Path(__file__).resolve().parents[3]
    / "documentation"
    / "imports"
    / "2026-06-01-agent-ops-canonical-agent-chrome-import.json"
)


class AgentOpsCanonicalAgentChromeImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.payload = json.loads(IMPORT_PATH.read_text())

    def test_import_has_expected_features_and_counts(self) -> None:
        features = {feature["feature_id"]: feature for feature in self.payload["features"]}
        self.assertEqual(
            set(features),
            {
                "agentops-canonical-editor",
                "agentops-talk-to-agent",
                "agentops-talk-to-chrome",
                "agentops-agent-names-timestamps",
                "agentops-start-md",
            },
        )
        self.assertEqual(features["agentops-canonical-editor"]["counts"]["old_jsonl_rows"], 24)
        self.assertEqual(features["agentops-canonical-editor"]["counts"]["old_jsonl_bad_rows"], 0)
        self.assertEqual(features["agentops-agent-names-timestamps"]["counts"]["timestamped_rows"], 24)
        self.assertEqual(features["agentops-start-md"]["counts"]["start_md_lines"], 5)
        self.assertEqual(self.payload["aggregate_counts"]["features_imported"], 5)

    def test_unproven_routes_stay_hold(self) -> None:
        features = {feature["feature_id"]: feature for feature in self.payload["features"]}
        self.assertEqual(features["agentops-talk-to-agent"]["ui_gate"], "HOLD")
        self.assertEqual(features["agentops-talk-to-chrome"]["ui_gate"], "HOLD")
        self.assertEqual(features["agentops-talk-to-chrome"]["counts"]["chrome_plugin_proof_runs"], 0)
        self.assertFalse(self.payload["chrome_or_web_opened"])
        self.assertEqual(self.payload["aggregate_counts"]["ui_hold"], 2)

    def test_import_excludes_raw_payloads_and_secrets(self) -> None:
        self.assertFalse(self.payload["raw_payload_committed"])
        self.assertFalse(self.payload["raw_session_text_committed"])
        self.assertFalse(self.payload["raw_chrome_or_gpt_content_committed"])
        self.assertFalse(self.payload["cookies_tokens_envs_or_secrets_committed"])
        text = json.dumps(self.payload).lower()
        forbidden = [
            "raw_text",
            "conversation_payload",
            "message_text",
            "prompt_text",
            "cookie_value",
            "token_value",
            "env_value",
            "secret_value",
        ]
        for token in forbidden:
            self.assertNotIn(token, text)

    def test_source_refs_are_path_hash_count_only(self) -> None:
        allowed_import_modes = {
            "path_hash_count_only",
            "jsonl_counts_only",
            "agent_label_and_timestamp_counts_only",
        }
        for feature in self.payload["features"]:
            for source in feature["source_status"]:
                self.assertIn(source["imported"], allowed_import_modes)
                self.assertIn("source_ref", source)
                self.assertIn("hash", source)
                self.assertNotIn("content", source)
                self.assertNotIn("records", source)
                self.assertNotIn("payload", source)


if __name__ == "__main__":
    unittest.main()
