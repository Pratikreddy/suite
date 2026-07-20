from __future__ import annotations

from backend.api_v2.app import build_canonical_route_registry
from backend.api_v2.routes import suite


def test_suite_routes_are_registered_read_only_and_default_deny():
    routes = {(route.method, route.path): route for route in build_canonical_route_registry().routes}

    overview = routes[("GET", "/v2/suite/overview")]
    detail = routes[("GET", "/v2/suite/tables/{table}")]

    assert overview.route_id == "suite.overview"
    assert detail.route_id == "suite.table.detail"
    assert not overview.mutation
    assert not detail.mutation


def test_registry_child_keeps_lane_classes_separate():
    child = suite._registry_child(
        "x",
        [
            {
                "registry_level": "row_type",
                "row_type": "post",
                "source_lane_id": None,
                "consumption_lane_id": None,
                "relationship_lane_id": None,
                "data_id_column": "x_id",
            },
            {
                "registry_level": "source_lane",
                "row_type": "post",
                "source_lane_id": "x_scraper",
                "consumption_lane_id": None,
                "relationship_lane_id": None,
                "data_id_column": "x_id",
            },
            {
                "registry_level": "consumption_lane",
                "row_type": "post",
                "source_lane_id": None,
                "consumption_lane_id": "on_this_day",
                "relationship_lane_id": None,
                "data_id_column": "x_id",
            },
        ],
    )

    assert child["row_types"] == ["post"]
    assert [lane["lane_id"] for lane in child["source_lanes"]] == ["x_scraper"]
    assert [lane["lane_id"] for lane in child["consumption_lanes"]] == ["on_this_day"]
    assert child["relationship_lane_count"] == 0
