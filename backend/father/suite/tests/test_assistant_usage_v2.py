from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from suite.walls.assistant_usage.adapters import (
    chatgpt_web_export_rows,
    claude_local_rows,
    claude_web_export_rows,
    codex_local_rows,
)
from suite.walls.assistant_usage.index import build_incremental_index_payload, build_index_payload, materialize_index, query_usage


class AssistantUsageV2Tests(unittest.TestCase):
    def test_codex_total_tokens_are_reported_total_not_additive_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "2026" / "06" / "04"
            path.mkdir(parents=True)
            session = path / "rollout-test.jsonl"
            self.write_jsonl(
                session,
                [
                    {"timestamp": "2026-06-04T19:00:00Z", "type": "turn_context", "payload": {"model": "gpt-5.5"}},
                    {
                        "timestamp": "2026-06-04T19:00:01Z",
                        "type": "response_item",
                        "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "redacted"}]},
                    },
                    {
                        "timestamp": "2026-06-04T19:00:02Z",
                        "type": "event_msg",
                        "payload": {
                            "type": "token_count",
                            "info": {
                                "last_token_usage": {
                                    "input_tokens": 100,
                                    "cached_input_tokens": 900,
                                    "output_tokens": 20,
                                    "reasoning_output_tokens": 5,
                                    "total_tokens": 120,
                                }
                            },
                        },
                    },
                ],
            )
            rows = codex_local_rows(Path(tmp))
        token = next(row for row in rows if row["record_kind"] == "token_receipt")
        message = next(row for row in rows if row["record_kind"] == "message")
        self.assertEqual(token["provider_total_tokens"], 120)
        self.assertEqual(token["cached_input_tokens"], 900)
        self.assertEqual(token["reasoning_tokens"], 5)
        self.assertEqual(token["model"], "gpt-5.5")
        self.assertEqual(message["model"], "gpt-5.5")

    def test_claude_local_recovers_nested_model_and_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "project"
            path.mkdir()
            session = path / "session.jsonl"
            self.write_jsonl(
                session,
                [
                    {
                        "timestamp": "2026-06-04T10:00:00Z",
                        "type": "assistant",
                        "uuid": "msg-1",
                        "message": {
                            "role": "assistant",
                            "model": "claude-opus-4-8",
                            "usage": {
                                "input_tokens": 10,
                                "output_tokens": 3,
                                "cache_creation_input_tokens": 2,
                                "cache_read_input_tokens": 5,
                            },
                            "content": "private",
                        },
                    }
                ],
            )
            rows = claude_local_rows(Path(tmp))
        self.assertEqual(rows[0]["model"], "claude-opus-4-8")
        self.assertEqual(rows[0]["provider_total_tokens"], 20)
        self.assertEqual(rows[0]["token_source"], "provider_usage_synthesized")

    def test_web_export_adapters_parse_metadata_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "chatgpt").mkdir()
            (root / "chatgpt" / "conversations-000.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "chat-1",
                            "create_time": 1714415458,
                            "default_model_slug": "gpt-4",
                            "mapping": {
                                "a": {"message": {"author": {"role": "user"}, "content": {"parts": ["private"]}}},
                                "b": {"message": {"author": {"role": "assistant"}, "metadata": {"model_slug": "gpt-4"}}},
                            },
                            "title": "private",
                        }
                    ]
                )
            )
            (root / "claude").mkdir()
            (root / "claude" / "conversations.json").write_text(
                json.dumps(
                    [
                        {
                            "uuid": "claude-web-1",
                            "created_at": "2026-06-04T00:00:00Z",
                            "updated_at": "2026-06-04T00:01:00Z",
                            "chat_messages": [{"role": "assistant", "model": "claude-sonnet"}],
                            "name": "private",
                        }
                    ]
                )
            )
            gpt = chatgpt_web_export_rows(root)
            claude = claude_web_export_rows(root)
        self.assertEqual(gpt[0]["source"], "ChatGPT web export")
        self.assertEqual(gpt[0]["model"], "gpt-4")
        self.assertEqual(gpt[0]["message_count"], 2)
        self.assertEqual(claude[0]["source"], "Claude web export")
        self.assertEqual(claude[0]["model"], "claude-sonnet")
        self.assertNotIn("private", json.dumps(gpt + claude))

    def test_incremental_web_zip_uses_contents_and_replaces_snapshot_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex = root / "codex"
            claude_projects = root / "claude-projects"
            web = root / "web"
            index_root = root / "index"
            codex.mkdir()
            claude_projects.mkdir()
            old_export = web / "old"
            old_export.mkdir(parents=True)
            (old_export / "conversations.json").write_text(
                json.dumps(
                    [
                        {
                            "uuid": "claude-web-1",
                            "created_at": "2026-06-01T00:00:00Z",
                            "updated_at": "2026-06-01T00:01:00Z",
                            "chat_messages": [{"sender": "human"}, {"sender": "assistant"}],
                        }
                    ]
                )
            )
            old_time = time.time() - 60
            os.utime(old_export / "conversations.json", (old_time, old_time))
            materialize_index(
                build_index_payload(codex_sessions=codex, claude_projects=claude_projects, web_export_dir=web),
                index_root,
            )

            time.sleep(1)
            new_zip = web / "data-export-batch-0000.zip"
            with zipfile.ZipFile(new_zip, "w") as archive:
                archive.writestr(
                    "conversations.json",
                    json.dumps(
                        [
                            {
                                "uuid": "claude-web-1",
                                "created_at": "2026-06-01T00:00:00Z",
                                "updated_at": "2026-06-02T00:01:00Z",
                                "chat_messages": [
                                    {"sender": "human"},
                                    {"sender": "assistant"},
                                    {"sender": "human"},
                                    {"sender": "assistant"},
                                ],
                            },
                            {
                                "uuid": "claude-web-2",
                                "created_at": "2026-06-03T00:00:00Z",
                                "updated_at": "2026-06-03T00:01:00Z",
                                "chat_messages": [{"sender": "human"}],
                            },
                        ]
                    ),
                )
            now = time.time() + 5
            os.utime(new_zip, (now, now))

            payload = build_incremental_index_payload(
                codex_sessions=codex,
                claude_projects=claude_projects,
                web_export_dir=web,
                index_root=index_root,
            )
        self.assertEqual(payload["incremental"]["mode"], "append_changed_sources")
        self.assertEqual(payload["incremental"]["changed_files"], 1)
        self.assertEqual(payload["incremental"]["changed_rows"], 2)
        self.assertEqual(payload["incremental"]["net_new_rows"], 1)
        self.assertEqual(payload["quality"]["source_counts"]["Claude web export"], 2)
        rows = {row["source_record_id"]: row for row in payload["rows"]}
        self.assertEqual(rows["claude-web-1"]["message_count"], 4)
        self.assertEqual(rows["claude-web-2"]["message_count"], 1)

    def test_query_breakdown_combines_messages_and_tokens_per_source_model(self):
        # The breakdown is one row per (source, model) with both activity and
        # token usage. A model-less prompt inherits its session model so its
        # message is counted under that model rather than dropped.
        with tempfile.TemporaryDirectory() as tmp:
            index_root = Path(tmp) / "index"
            payload = {
                "schema_version": "suite-palimpsest-assistant-usage-index-v2",
                "generated_at": "2026-06-04T00:00:00Z",
                "timezone": "Asia/Kolkata",
                "row_count": 2,
                "sources": [],
                "quality": {
                    "schema_version": "suite-palimpsest-assistant-usage-quality-v2",
                    "row_count": 2,
                    "source_counts": {"Codex local": 2},
                    "record_kind_counts": {"message": 1, "token_receipt": 1},
                    "missing_model_token_rows": 0,
                    "raw_payload_field_count": 0,
                    "input_hash": "sha256:" + "0" * 64,
                    "ok": True,
                },
                "rows": [
                    self.row("message", provider_total_tokens=0, model="", role="user", thread_key="t1"),
                    self.row("token_receipt", provider_total_tokens=120, input_tokens=100, output_tokens=20, model="gpt-5.5", thread_key="t1"),
                ],
            }
            materialize_index(payload, index_root)
            response = query_usage({"date": ["2026-06-04"]}, index_root=index_root)
        self.assertEqual(response["schema_version"], "suite-palimpsest-ai-period-usage-v2")
        # one combined row under gpt-5.5 with the inherited prompt message and
        # the receipt's tokens.
        self.assertEqual([row["model"] for row in response["models"]], ["gpt-5.5"])
        row = response["models"][0]
        self.assertEqual(row["input_messages"], 1)
        self.assertEqual(row["input_tokens"], 100)
        self.assertEqual(row["threads"], 1)
        self.assertEqual([row["source"] for row in response["sources"]], ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"])

    def row(self, record_kind: str, **overrides):
        row = {
            "event_id": f"usage_{record_kind}",
            "event_at_utc": "2026-06-03T19:00:00Z",
            "event_date_local": "2026-06-04",
            "source": "Codex local",
            "internal_source_type": "codex_usage_event" if record_kind == "token_receipt" else "codex_session_jsonl",
            "record_kind": record_kind,
            "role": "",
            "model": "",
            "model_source": "",
            "source_record_id": f"record-{record_kind}",
            "source_path_hash": "sha256:" + "1" * 64,
            "input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "cached_input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "tool_tokens": 0,
            "provider_total_tokens": 0,
            "token_source": "unavailable",
            "message_count": 0,
            "provider_total_reported": False,
        }
        row.update(overrides)
        if row["provider_total_tokens"]:
            row["token_source"] = "provider_total_tokens"
            row["provider_total_reported"] = True
        return row

    def write_jsonl(self, path: Path, rows):
        path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")


if __name__ == "__main__":
    unittest.main()
