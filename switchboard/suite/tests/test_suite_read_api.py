from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("suite_read_api", ROOT / "suite_read_api.py")
assert SPEC and SPEC.loader
api = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(api)


EXPECTED_LANES = {
    "palimpsest": {
        "dated_timeline": ("Palimpsest Timeline", "partial"),
        "project_tree": ("Palimpsest Project Tree", "hold"),
        "x_scraper": ("Palimpsest X Scraper", "partial"),
        "meeting_transcriber": ("Palimpsest Meeting Transcriber", "partial"),
        "lineage_privacy_health": ("Palimpsest Lineage / Privacy / Data Health", "hold"),
        "rag_sources": ("Palimpsest RAG", "partial"),
        "ai_chat_ingest": ("Palimpsest AI Chat Ingest", "hold"),
    },
    "switchboard": {
        "pull_bundles": ("Switchboard Pull Bundles", "hold"),
        "project_trees": ("Switchboard Project Trees", "live"),
        "brickboard": ("Switchboard Brickboard", "live"),
        "hooks_record": ("Switchboard Hooks Record", "hold"),
        "hooks_ingest": ("Switchboard Hooks Ingest", "hold"),
        "canonical_editor": ("Switchboard Canonical Editor", "partial"),
        "git_backbone": ("Switchboard Git backbone", "partial"),
    },
    "agent_ops": {
        "agentops_md": ("Agent Ops agentops.md", "partial"),
        "research_md": ("Agent Ops research.md", "hold"),
        "mistakes_md": ("Agent Ops mistakes.md", "hold"),
        "insultbench_md": ("Agent Ops insultbench.md", "hold"),
        "canonical_editor": ("Agent Ops Canonical Editor", "partial"),
        "talk_to_agent": ("Agent Ops Talk to Agent", "hold"),
        "talk_to_chrome": ("Agent Ops Talk to Chrome", "hold"),
        "agent_timestamps": ("Agent Ops Agent names + timestamps", "partial"),
        "start_md": ("Agent Ops start.md", "hold"),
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
        self.assertEqual(payload["storage"], {"engine": "sqlite", "path": "runtime/suite-v1.sqlite3"})
        self.assertEqual(payload["lane_summary"]["palimpsest"]["total"], 7)
        self.assertEqual(payload["lane_summary"]["switchboard"]["total"], 7)
        self.assertEqual(payload["lane_summary"]["agent_ops"]["total"], 9)

    def test_health_endpoint_exposes_sqlite_backend(self) -> None:
        payload = self.payload("/api/health")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["schema_version"], "suite-node-read-api-v1")
        self.assertEqual(payload["node_id"], "suite-v1-local-manager")
        self.assertEqual(payload["storage"], {"engine": "sqlite", "path": "runtime/suite-v1.sqlite3"})
        self.assertTrue(payload["install_layout"]["agent_ops_root_exists"])
        self.assertTrue(payload["install_layout"]["documentation_root_exists"])
        self.assertTrue(payload["install_layout"]["agent_ops_files_lazy"])
        self.assertEqual(payload["freshness"]["database"]["path"], "runtime/suite-v1.sqlite3")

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
        self.assertEqual(total, 23)

    def test_lane_root_and_detail_endpoints(self) -> None:
        root_payload = self.payload("/api/lanes/switchboard")
        self.assertEqual(root_payload["summary"], {"live": 2, "partial": 2, "hold": 3, "total": 7})
        detail = self.payload("/api/lanes/switchboard/project_trees")
        self.assertEqual(detail["lane"]["state"], "live")
        self.assertTrue(detail["lane"]["running"])

        status, payload = api.build_response("/api/lanes/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "unknown root")

        status, payload = api.build_response("/api/lanes/switchboard/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "unknown lane")

    def test_switchboard_endpoints_serve_materialized_data(self) -> None:
        companies = self.payload("/api/switchboard/companies")
        brics = self.payload("/api/switchboard/bric-board")
        self.assertGreaterEqual(len(companies["companies"]), 3)
        self.assertGreaterEqual(brics["summary"]["brick_count"], 1)
        self.assertIn("freshness", companies)
        self.assertIn("freshness", brics)

    def test_palimpsest_endpoints_serve_streams_activities_and_calendar(self) -> None:
        streams = self.payload("/api/palimpsest/streams")
        activities = self.payload("/api/palimpsest/activities")
        calendar = self.payload("/api/palimpsest/calendar", {"year": ["2026"], "month": ["6"]})
        self.assertIn("meeting", {item["key"] for item in streams["streams"]})
        self.assertGreaterEqual(len(activities["activities"]), 1)
        self.assertTrue(all("date" in item and "stream" in item for item in activities["activities"]))
        self.assertIsInstance(calendar["day_counts"], dict)

    def test_tool_endpoint_holds_actions(self) -> None:
        payload = self.payload("/api/palimpsest/tool/meeting")
        self.assertEqual(payload["tool"], "meeting")
        self.assertTrue(payload["actions"])
        self.assertEqual({item["state"] for item in payload["actions"]}, {"hold"})

    def test_agent_ops_files_endpoint_exposes_lazy_creation_state(self) -> None:
        payload = self.payload("/api/agent-ops/files")
        self.assertEqual(payload["schema_version"], "suite-agent-ops-files-v1")
        self.assertEqual(payload["install_layout"]["creation_mode"], "lazy_on_canonical_write")
        keys = {item["key"] for item in payload["install_layout"]["files"]}
        self.assertIn("agentops_md", keys)
        self.assertIn("canonical_log", keys)

    def test_unknown_endpoint_returns_404(self) -> None:
        status, payload = api.build_response("/api/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "not found")


if __name__ == "__main__":
    unittest.main()
