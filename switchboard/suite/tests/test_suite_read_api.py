from __future__ import annotations

import importlib.util
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("suite_read_api", ROOT / "runtime" / "services" / "suite_read_api.py")
assert SPEC and SPEC.loader
api = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(api)
EXPECTED_STORAGE = {
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3",
    "path_template": "runtime/suite-v{suite_version}.sqlite3",
    "suite_version": "1.5",
}

EXPECTED_VISIBLE_TABLES = {
    "palimpsest",
    "x",
    "meetings",
    "switchboard",
    "agentops",
    "maps",
    "charts",
    "aichats",
    "articles",
    "youtube",
}


EXPECTED_LANES = {
    "palimpsest": {
        "dated_timeline": ("Palimpsest Timeline", "live"),
        "project_tree": ("Palimpsest Project Tree", "live"),
        "x_scraper": ("Palimpsest X Scraper", "live"),
        "meeting_transcriber": ("Palimpsest Meeting Transcriber", "live"),
        "lineage_privacy_health": ("Palimpsest Lineage / Privacy / Data Health", "live"),
        "rag_sources": ("Palimpsest RAG", "live"),
        "ai_chat_ingest": ("Palimpsest AI Chat Ingest", "live"),
        "newspaper": ("Palimpsest Newspaper", "live"),
    },
    "switchboard": {
        "task_ledger": ("Switchboard Task Ledger", "live"),
    },
    "agent_ops": {
        "agentops_md": ("Agent Ops agentops.md", "live"),
        "research_md": ("Agent Ops research.md", "live"),
        "mistakes_md": ("Agent Ops mistakes.md", "live"),
        "insultbench_md": ("Agent Ops insultbench.md", "live"),
        "canonical_editor": ("Agent Ops Canonical Editor", "live"),
        "talk_to_agent": ("Agent Ops Talk to Agent", "live"),
        "talk_to_chrome": ("Agent Ops Talk to Chrome", "live"),
        "agent_timestamps": ("Agent Ops Agent names + timestamps", "live"),
        "start_md": ("Agent Ops start.md", "live"),
    },
}

LANE_FIELDS = {
    "root_key",
    "lane_key",
    "label",
    "original_row",
    "state",
    "running",
    "exposure_state",
    "ui_visible",
    "api_path",
    "blocker",
    "make_running_action",
    "materialized_files",
    "actions",
    "freshness",
}


class SuiteReadApiTests(unittest.TestCase):
    def payload(self, path: str, params: dict[str, list[str]] | None = None) -> dict:
        status, payload = api.build_response(path, params or {})
        self.assertEqual(status, 200)
        return payload

    def test_node_endpoint_exposes_gate_contract(self) -> None:
        payload = self.payload("/api/node")
        self.assertEqual(payload["node_type"], "manager")
        self.assertEqual(payload["privacy_default"], "private")
        self.assertEqual(payload["ports"]["read_api"], 8790)
        self.assertEqual(payload["enabled_surfaces"], ["switchboard", "palimpsest", "agent_ops"])
        self.assertEqual(payload["storage"], EXPECTED_STORAGE)
        self.assertEqual(payload["lane_summary"]["palimpsest"]["total"], 8)
        self.assertEqual(payload["lane_summary"]["switchboard"]["total"], 1)
        self.assertEqual(payload["lane_summary"]["agent_ops"]["total"], 9)

    def test_health_endpoint_exposes_sqlite_backend(self) -> None:
        payload = self.payload("/api/health")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["schema_version"], "suite-node-read-api-v1")
        self.assertEqual(payload["node_id"], "suite-v1.5-local-manager")
        self.assertEqual(payload["storage"], EXPECTED_STORAGE)
        self.assertTrue(payload["install_layout"]["agent_ops_root_exists"])
        self.assertTrue(payload["install_layout"]["documentation_root_exists"])
        self.assertTrue(payload["install_layout"]["agent_ops_files_lazy"])
        self.assertEqual(payload["freshness"]["database"]["path"], "runtime/suite-v1.5.sqlite3")

    def test_visible_sqlite_schema_is_only_approved_data_tables_with_parent_joins(self) -> None:
        api.ensure_database()
        db_path = api.database_path()
        with closing(sqlite3.connect(db_path)) as conn:
            visible = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT name
                    FROM sqlite_master
                    WHERE type IN ('table', 'view')
                      AND name NOT LIKE 'sqlite_%'
                    """
                )
            }
            counts = {
                table_name: int(conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0] or 0)
                for table_name in EXPECTED_VISIBLE_TABLES
            }
            child_tables = EXPECTED_VISIBLE_TABLES - {"palimpsest"}
            foreign_keys = {
                table_name: [row for row in conn.execute(f'PRAGMA foreign_key_list("{table_name}")')]
                for table_name in child_tables
            }
        self.assertEqual(visible, EXPECTED_VISIBLE_TABLES)
        self.assertGreater(counts["palimpsest"], 0)
        self.assertGreater(counts["x"], 0)
        self.assertGreater(counts["meetings"], 0)
        self.assertGreater(counts["switchboard"], 0)
        self.assertGreater(counts["agentops"], 0)
        self.assertGreater(counts["aichats"], 0)
        self.assertGreater(counts["articles"], 0)
        for table_name, keys in foreign_keys.items():
            self.assertTrue(keys, table_name)
            self.assertTrue(any(row[2] == "palimpsest" and row[3] == "palimpsest_id" and row[4] == "palimpsest_id" for row in keys), table_name)

    def test_status_explains_live_and_materialized_sources(self) -> None:
        payload = self.payload("/api/status")
        self.assertIn("source_modes", payload)
        self.assertIn("live PID files", payload["source_modes"]["services"])
        self.assertIn("tool/control rows", payload["source_modes"]["lanes"])
        self.assertIn("palimpsest is the parent table", payload["source_modes"]["data_lines"])
        self.assertEqual(payload["data_model"]["parent_table"], "palimpsest")
        self.assertEqual(set(payload["data_model"]["approved_tables"]), EXPECTED_VISIBLE_TABLES)

    def test_process_elapsed_parser_supports_macos_ps_etime(self) -> None:
        self.assertEqual(api._parse_ps_elapsed("42"), 42)
        self.assertEqual(api._parse_ps_elapsed("00:33"), 33)
        self.assertEqual(api._parse_ps_elapsed("01:02:03"), 3723)
        self.assertEqual(api._parse_ps_elapsed("2-01:02:03"), 176523)
        self.assertEqual(api._format_duration(33), "33s")

    def test_all_original_lanes_are_served_from_contract(self) -> None:
        payload = self.payload("/api/lanes")
        self.assertEqual(payload["schema_version"], "suite-lane-status-v1")
        roots = {root["root_key"]: root for root in payload["roots"]}
        self.assertEqual(list(roots), ["switchboard", "palimpsest", "agent_ops"])

        total = 0
        for root_key, expected_lanes in EXPECTED_LANES.items():
            lanes = {lane["lane_key"]: lane for lane in roots[root_key]["lanes"]}
            self.assertEqual(set(lanes), set(expected_lanes))
            total += len(lanes)
            for lane_key, (label, state) in expected_lanes.items():
                lane = lanes[lane_key]
                self.assertEqual(set(lane), LANE_FIELDS)
                self.assertEqual(lane["root_key"], root_key)
                self.assertEqual(lane["label"], label)
                self.assertEqual(lane["original_row"], label)
                self.assertEqual(lane["state"], state)
                self.assertEqual(lane["api_path"], f"/api/lanes/{root_key}/{lane_key}")
                self.assertEqual(lane["running"], state == "live")
                self.assertIn(lane["freshness"]["status"], {"fresh", "stale", "missing"})
                if state in {"hold", "partial"}:
                    self.assertFalse(lane["running"])
                    self.assertNotIn("live", {action["state"] for action in lane["actions"]})
        self.assertEqual(total, 18)

    def test_lane_root_and_detail_endpoints(self) -> None:
        root_payload = self.payload("/api/lanes/switchboard")
        self.assertEqual(root_payload["summary"], {"live": 1, "partial": 0, "hold": 0, "total": 1})
        detail = self.payload("/api/lanes/switchboard/task_ledger")
        self.assertEqual(detail["lane"]["state"], "live")
        self.assertTrue(detail["lane"]["running"])

        agent_ops = self.payload("/api/lanes/agent_ops")
        palimpsest = self.payload("/api/lanes/palimpsest")
        self.assertEqual(agent_ops["summary"], {"live": 9, "partial": 0, "hold": 0, "total": 9})
        self.assertEqual(palimpsest["summary"], {"live": 8, "partial": 0, "hold": 0, "total": 8})
        self.assertTrue(all(item["state"] == "live" for item in agent_ops["lanes"]))
        self.assertTrue(all(item["state"] == "live" for item in palimpsest["lanes"]))
        self.assertTrue(all(item["exposure_state"] == "private" for item in agent_ops["lanes"]))
        self.assertTrue(all(item["exposure_state"] == "private" for item in palimpsest["lanes"]))

        status, payload = api.build_response("/api/lanes/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "unknown root")

        status, payload = api.build_response("/api/lanes/switchboard/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "unknown lane")

    def test_switchboard_exposes_only_task_ledger(self) -> None:
        task_ledger = self.payload("/api/switchboard/task-ledger")
        self.assertGreaterEqual(task_ledger["row_count"], 90)
        status, payload = api.build_response("/api/switchboard/companies", {})
        self.assertEqual(status, 410)
        self.assertEqual(payload["replacement"], "/api/switchboard/task-ledger")
        status, payload = api.build_response("/api/switchboard/bric-board", {})
        self.assertEqual(status, 410)
        self.assertEqual(payload["replacement"], "/api/switchboard/task-ledger")

    def test_palimpsest_endpoints_serve_streams_activities_and_calendar(self) -> None:
        streams = self.payload("/api/palimpsest/streams")
        activities = self.payload("/api/palimpsest/activities")
        calendar = self.payload("/api/palimpsest/calendar", {"year": ["2026"], "month": ["6"]})
        stream_keys = {item["key"] for item in streams["streams"]}
        self.assertEqual(stream_keys, {"meeting", "x", "ai_chat", "code"})
        self.assertEqual(
            {item["mode"] for item in streams["streams"] if item["key"] in {"meeting", "x", "ai_chat"}},
            {"dated"},
        )
        self.assertEqual(next(item["mode"] for item in streams["streams"] if item["key"] == "code"), "metric")
        self.assertGreaterEqual(len(activities["activities"]), 1)
        self.assertTrue(all("date" in item and "stream" in item for item in activities["activities"]))
        self.assertTrue(all("token_sanity" in item for item in activities["activities"]))
        self.assertTrue(all("source_type" in item for item in activities["activities"]))
        self.assertIsInstance(calendar["day_counts"], dict)

    def test_x_activity_hides_status_id_from_visible_title(self) -> None:
        activities = self.payload("/api/palimpsest/activities", {"date": ["2026-06-04"]})["activities"]
        x_rows = [item for item in activities if item["stream"] == "x"]
        self.assertTrue(x_rows)
        indian_row = next(item for item in x_rows if item["source_record_id"] == "2062451270355746930")
        self.assertEqual(indian_row["title"], "@Indianinfoguide post")
        self.assertNotIn(indian_row["source_record_id"], indian_row["title"])
        self.assertIn(indian_row["source_record_id"], indian_row["open_target"])
        self.assertTrue(indian_row["event_at"])
        self.assertTrue(indian_row["collected_at"])

    def test_meeting_activities_do_not_expose_old_library_refs(self) -> None:
        activities = self.payload("/api/palimpsest/activities", {"stream": ["meeting"], "limit": ["200"]})["activities"]
        meeting_rows = [item for item in activities if item["stream"] == "meeting"]
        self.assertTrue(meeting_rows)
        for row in meeting_rows:
            self.assertNotIn("old-palimpsest-meeting-library", row["source_path"])
            self.assertNotIn("old-palimpsest-meeting-library", row["open_target"])
        june_4 = [item for item in meeting_rows if item["source_record_id"].startswith("2026-06-04_")]
        self.assertTrue(june_4)
        self.assertIn("/palimpsest/meeting-extractor/library/", june_4[0]["source_path"])

    def test_activity_endpoint_can_filter_by_stream(self) -> None:
        payload = self.payload("/api/palimpsest/activities", {"stream": ["meeting"], "limit": ["200"]})
        self.assertTrue(payload["activities"])
        self.assertEqual({item["stream"] for item in payload["activities"]}, {"meeting"})

    def test_ai_chat_records_are_read_from_local_palimpsest_private_store(self) -> None:
        self.assertIn("/palimpsest/private/palimpsest-rag/", str(api.ASSISTANT_TIMELINE_RECORDS))
        self.assertTrue(api.ASSISTANT_TIMELINE_RECORDS.exists())
        activities = self.payload("/api/palimpsest/activities", {"date": ["2026-06-04"], "stream": ["ai_chat"]})["activities"]
        self.assertTrue(activities)

    def test_ai_usage_recovers_claude_nested_model_for_selected_day(self) -> None:
        payload = self.payload("/api/palimpsest/ai-usage", {"date": ["2026-06-04"]})
        self.assertEqual(payload["schema_version"], "suite-palimpsest-ai-period-usage-v2")
        rows = [item for item in payload["models"] if item["source"] == "Claude local"]
        self.assertTrue(rows)
        self.assertIn("claude-opus-4-8", {item["model"] for item in rows})
        self.assertNotIn(
            ("Codex local", "model not recorded in source"),
            {(item["source"], item["model"]) for item in payload["models"]},
        )
        self.assertEqual([item["source"] for item in payload["sources"]], ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"])
        self.assertGreaterEqual(payload["totals"]["input_messages"], 1)
        self.assertGreaterEqual(payload["totals"]["output_messages"], 1)

    def test_meeting_detail_exposes_real_output_artifacts(self) -> None:
        meeting_id = "2026-06-04_screen-recording-2026-06-04-at-11-17-24-am"
        payload = self.payload(f"/api/palimpsest/meeting/{meeting_id}")
        self.assertTrue(payload["artifact_status"]["ok"])
        targets = {item["key"]: item for item in payload["output_targets"]}
        self.assertIn("compressed_proxy", targets)
        self.assertTrue(targets["compressed_proxy"]["exists"])
        self.assertGreater(targets["compressed_proxy"]["size_bytes"], 100_000_000)
        self.assertEqual(payload["artifact_summary"]["selected_screenshots"], 32)
        self.assertGreater(payload["artifact_summary"]["transcript_chars"], 1000)

    def test_meeting_action_status_links_finished_process_to_output_video(self) -> None:
        payload = self.payload("/api/palimpsest/actions")
        meeting_actions = [item for item in payload["actions"] if item["action_type"] == "meeting-extract"]
        self.assertTrue(meeting_actions)
        latest = next(item for item in meeting_actions if item.get("meeting_id"))
        self.assertEqual(latest["status"], "finished")
        self.assertEqual(latest["meeting_id"], "2026-06-04_screen-recording-2026-06-04-at-11-17-24-am")
        self.assertTrue(latest["output_video_exists"])
        self.assertTrue(latest["output_video"].endswith("/compressed/2026-06-04_screen-recording-2026-06-04-at-11-17-24-am.proxy.mp4"))

    def test_searchability_audits_palimpsest_and_agent_ops_without_mutating_lanes(self) -> None:
        lanes_before = self.payload("/api/lanes")
        payload = self.payload("/api/searchability")
        self.assertEqual(payload["schema_version"], "suite-searchability-v1")
        self.assertEqual(payload["counts"]["audited_lanes"], 17)
        self.assertGreater(payload["counts"]["indexed_records"], 100)
        keys = {(item["root_key"], item["lane_key"]) for item in payload["audits"]}
        self.assertIn(("palimpsest", "x_scraper"), keys)
        self.assertIn(("agent_ops", "canonical_editor"), keys)
        x_audit = next(item for item in payload["audits"] if item["root_key"] == "palimpsest" and item["lane_key"] == "x_scraper")
        self.assertIn("raw_tweet_text", x_audit["held_fields"])
        self.assertEqual(x_audit["calendar_fit"], "ready")
        self.assertEqual(x_audit["newspaper_fit"], "metadata_only")
        self.assertEqual(self.payload("/api/lanes"), lanes_before)
        self.assertEqual(payload["deferred_items"][0]["lane_key"], "forms")
        self.assertEqual(payload["deferred_items"][0]["status"], "deferred_note_only")

    def test_search_endpoint_returns_ranked_private_metadata_and_filters(self) -> None:
        payload = self.payload("/api/search", {"q": ["canonical editor"], "root": ["agent_ops"], "limit": ["5"]})
        self.assertEqual(payload["schema_version"], "suite-search-v1")
        self.assertTrue(payload["results"])
        self.assertTrue(all(item["root_key"] == "agent_ops" for item in payload["results"]))
        self.assertTrue(any(item["lane_key"] == "canonical_editor" for item in payload["results"]))
        for item in payload["results"]:
            self.assertNotIn("raw_source", item["metadata"])

        x_payload = self.payload("/api/search", {"q": ["Indianinfoguide"], "root": ["palimpsest"], "lane": ["x_scraper"], "limit": ["5"]})
        self.assertTrue(x_payload["results"])
        x_result = x_payload["results"][0]
        self.assertEqual(x_result["lane_key"], "x_scraper")
        self.assertEqual(x_result["stream"], "x")
        self.assertIn("Indianinfoguide", x_result["title"])
        self.assertTrue(x_result["external_url"].startswith("https://"))
        self.assertIn("raw_tweet_text", x_result["held_fields"])

    def test_search_endpoint_zero_results_and_date_filters(self) -> None:
        empty = self.payload("/api/search", {"q": ["unlikelymissingsearchterm"], "limit": ["5"]})
        self.assertEqual(empty["results"], [])
        dated = self.payload(
            "/api/search",
            {"q": ["screen recording"], "root": ["palimpsest"], "lane": ["meeting_transcriber"], "from": ["2026-06-01"], "to": ["2026-06-30"]},
        )
        self.assertTrue(dated["results"])
        self.assertTrue(all("2026-06-01" <= item["event_date"] <= "2026-06-30" for item in dated["results"]))

    def test_search_privacy_excludes_raw_bodies_from_indexed_metadata(self) -> None:
        sensitive = self.payload("/api/search", {"q": ["mothrrfucking"], "root": ["agent_ops"], "limit": ["5"]})
        self.assertEqual(sensitive["results"], [])
        proof = self.payload("/api/search", {"q": ["talk to chrome"], "root": ["agent_ops"], "lane": ["talk_to_chrome"], "limit": ["5"]})
        self.assertTrue(proof["results"])
        for item in proof["results"]:
            self.assertIn("content", item["held_fields"])
            self.assertNotIn("content", item["metadata"])

    def test_search_media_refs_stay_inside_meeting_library(self) -> None:
        payload = self.payload("/api/search", {"q": ["screen recording"], "root": ["palimpsest"], "lane": ["meeting_transcriber"], "limit": ["20"]})
        media_refs = [ref for item in payload["results"] for ref in item["media_refs"]]
        self.assertTrue(media_refs)
        allowed_root = str(api.MEETING_EXTRACTOR_ROOT / "library")
        self.assertTrue(all(ref["path"].startswith(allowed_root) for ref in media_refs))

    def test_private_newspaper_json_groups_search_cards(self) -> None:
        payload = self.payload("/api/search/newspaper", {"limit": ["3"]})
        self.assertEqual(payload["schema_version"], "suite-private-newspaper-v1")
        self.assertEqual(payload["privacy"], "private_metadata_only")
        sections = {section["key"]: section for section in payload["sections"]}
        self.assertEqual(set(sections), {"finance", "sports", "global_news", "meetings", "stats_maps", "agent_ops"})
        self.assertTrue(sections["global_news"]["cards"])
        self.assertTrue(sections["meetings"]["cards"])
        self.assertTrue(sections["stats_maps"]["cards"])
        self.assertTrue(sections["agent_ops"]["cards"])
        sample = next(card for section in sections.values() for card in section["cards"])
        self.assertIn("annotation_state", sample)
        self.assertIn("rating", sample)
        self.assertIn("score", sample["rating"])

    def test_switchboard_task_ledger_imports_old_rows_as_separate_lineage(self) -> None:
        payload = self.payload("/api/switchboard/task-ledger")
        self.assertEqual(payload["schema_version"], "switchboard-task-ledger-projection-v1")
        self.assertEqual(payload["mode"], "read_only_lineage_projection")
        self.assertGreaterEqual(payload["row_count"], 90)
        self.assertGreaterEqual(payload["unique_count"], 90)
        self.assertGreaterEqual(payload["source_count"], 10)
        self.assertTrue(payload["rows"])
        self.assertIn("source_path", payload["rows"][0])
        self.assertIn("changed_paths", payload["rows"][0])

    def test_ai_chat_token_rows_report_provider_totals_not_additive_details(self) -> None:
        activities = self.payload("/api/palimpsest/activities")["activities"]
        ai_rows = [item for item in activities if item["stream"] == "ai_chat" and item["token_count"]]
        self.assertTrue(ai_rows)
        for row in ai_rows[:100]:
            components = row["input_token_count"] + row["output_token_count"] + row["tool_token_count"]
            self.assertEqual(row["component_token_count"], components)
            self.assertEqual(row["token_balance"], row["token_count"] - components)
            self.assertIn(
                row["token_sanity"],
                {"reconciled", "provider_total_has_unclassified_tokens", "components_exceed_provider_total"},
            )

    def test_tool_endpoint_exposes_live_actions(self) -> None:
        payload = self.payload("/api/palimpsest/tool/meeting")
        self.assertEqual(payload["tool"], "meeting")
        self.assertTrue(payload["actions"])
        self.assertEqual({item["state"] for item in payload["actions"]}, {"live"})

    def test_palimpsest_action_routes_start_local_pull_and_desktop_scan(self) -> None:
        with patch.object(api, "_start_action", return_value=(202, {"status": "started"})) as start:
            status, payload = api.action_post_payload("/api/palimpsest/actions/meeting/scan-desktop", {})
        self.assertEqual(status, 202)
        self.assertEqual(payload["status"], "started")
        meeting_args = start.call_args.args
        self.assertEqual(meeting_args[0], "meeting-scan-desktop")
        self.assertIn("--latest-desktop", meeting_args[1])

        with patch.object(api, "_start_ai_chat_action", return_value=(202, {"status": "started"})) as start_ai:
            status, payload = api.action_post_payload("/api/palimpsest/actions/aichat/local-pull", {})
        self.assertEqual(status, 202)
        self.assertEqual(payload["status"], "started")
        self.assertEqual(start_ai.call_args.args[0], Path.home() / "Downloads")

    def test_agent_ops_files_endpoint_exposes_lazy_creation_state(self) -> None:
        payload = self.payload("/api/agent-ops/files")
        self.assertEqual(payload["schema_version"], "suite-agent-ops-files-v1")
        self.assertEqual(payload["install_layout"]["creation_mode"], "lazy_on_canonical_write")
        keys = {item["key"] for item in payload["install_layout"]["files"]}
        self.assertIn("agentops_md", keys)
        self.assertIn("canonical_log", keys)

    def test_code_lines_endpoint_tracks_three_products_and_global_counts(self) -> None:
        payload = self.payload("/api/code-lines")
        self.assertEqual(payload["schema_version"], "suite-code-lines-v1")
        self.assertIn("switchboard", payload["products"])
        self.assertIn("palimpsest", payload["products"])
        self.assertIn("agent_ops", payload["products"])
        self.assertNotIn("sysdocs", payload["products"])
        self.assertGreater(payload["products"]["switchboard"]["backend"], 0)
        self.assertGreater(payload["products"]["switchboard"]["frontend"], 0)
        self.assertEqual(set(payload["lanes_by_product"]["switchboard"]), {"task_ledger"})
        self.assertEqual(payload["products"]["agent_ops"]["backend"], 0)
        self.assertEqual(payload["products"]["agent_ops"]["frontend"], 0)
        self.assertGreater(payload["global"]["backend"], 0)
        self.assertGreater(payload["global"]["frontend"], 0)

    def test_status_endpoint_exposes_uptime_window(self) -> None:
        payload = self.payload("/api/status")
        self.assertEqual(payload["uptime_window"]["retention_days"], 7)
        self.assertEqual(payload["uptime_window"]["poll_seconds"], 60)
        self.assertIn("code_lines", payload)

    def test_unknown_endpoint_returns_404(self) -> None:
        status, payload = api.build_response("/api/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "not found")


if __name__ == "__main__":
    unittest.main()
