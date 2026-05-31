from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, "switchboard")

from switchboard.api_routes.ownership import (
    ROUTE_KEYS,
    ROUTE_OWNERSHIP,
    ROUTE_OWNERSHIP_MAP,
    get_route_ownership,
    route_ownership_records,
    validate_route_ownership,
)


SCHEMA_PATH = Path("switchboard/suite/core/contracts/route-ownership.schema.json")


class Phase4SwitchboardApiBoundaryTests(unittest.TestCase):
    def test_owns_exact_backend_routes_for_p4_b01(self):
        self.assertEqual(set(ROUTE_OWNERSHIP_MAP), set(ROUTE_KEYS))
        self.assertEqual(
            set(ROUTE_OWNERSHIP_MAP),
            {
                "manager_state",
                "project_registry",
                "runtime_health",
                "bric_registry",
                "git_gateway",
                "pull_bundle_safety",
                "context_packet_status",
            },
        )
        validate_route_ownership()

    def test_each_route_has_single_owner_wall_and_adapter(self):
        for record in ROUTE_OWNERSHIP:
            self.assertTrue(record.owner.strip(), record.route_key)
            self.assertTrue(record.wall.strip(), record.route_key)
            self.assertTrue(record.adapter.strip(), record.route_key)
            self.assertNotIn(",", record.owner)
            self.assertNotIn(",", record.wall)
            self.assertNotIn(",", record.adapter)

    def test_generated_evidence_is_not_endpoint_truth(self):
        for record in ROUTE_OWNERSHIP:
            self.assertNotEqual(record.endpoint_truth, "generated_evidence")
            if record.evidence_role == "projection":
                self.assertEqual(record.endpoint_truth, "adapter_runtime")

    def test_old_endpoints_carry_compatibility_or_deprecation_status(self):
        legacy_count = 0
        for record in ROUTE_OWNERSHIP:
            for legacy in record.legacy_endpoints:
                legacy_count += 1
                self.assertTrue(legacy["endpoint"].startswith("/api/"))
                self.assertIn(legacy["status"], {"compatibility", "deprecated"})
        self.assertGreaterEqual(legacy_count, len(ROUTE_OWNERSHIP))

    def test_schema_contract_matches_record_shape(self):
        schema = json.loads(SCHEMA_PATH.read_text())
        self.assertEqual(set(schema["properties"]["route_key"]["enum"]), set(ROUTE_KEYS))
        self.assertIn("generated_evidence", json.dumps(schema["properties"]["endpoint_truth"]))
        for item in route_ownership_records():
            self.assertEqual(set(item), set(schema["required"]))

    def test_module_has_no_runtime_io_or_web_dependency(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("no reads")):
            with mock.patch("pathlib.Path.write_text", side_effect=AssertionError("no writes")):
                self.assertEqual(get_route_ownership("git_gateway").owner, "switchboard_git_gateway")
                route_ownership_records()
                validate_route_ownership()


if __name__ == "__main__":
    unittest.main()
