"""Switchboard API route ownership records.

Pure metadata only: no web framework imports, file IO, network, or generated
evidence reads. Runtime adapters own endpoint truth; evidence is projection.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping


ROUTE_KEYS = frozenset(
    {
        "manager_state",
        "project_registry",
        "runtime_health",
        "bric_registry",
        "git_gateway",
        "pull_bundle_safety",
        "context_packet_status",
    }
)

COMPATIBILITY_STATUSES = frozenset({"current", "compatibility", "deprecated"})
EVIDENCE_ROLES = frozenset({"projection", "none"})


@dataclass(frozen=True)
class RouteOwnership:
    route_key: str
    owner: str
    wall: str
    adapter: str
    endpoint_truth: str
    evidence_role: str
    compatibility_status: str
    legacy_endpoints: tuple[Mapping[str, str], ...] = ()

    def to_mapping(self) -> dict[str, Any]:
        return {
            "route_key": self.route_key,
            "owner": self.owner,
            "wall": self.wall,
            "adapter": self.adapter,
            "endpoint_truth": self.endpoint_truth,
            "evidence_role": self.evidence_role,
            "compatibility_status": self.compatibility_status,
            "legacy_endpoints": [dict(item) for item in self.legacy_endpoints],
        }


ROUTE_OWNERSHIP: tuple[RouteOwnership, ...] = (
    RouteOwnership(
        "manager_state",
        "agent_ops_manager",
        "suite.walls.manager_state",
        "switchboard.api_routes.manager_state",
        "adapter_runtime",
        "projection",
        "current",
        ({"endpoint": "/api/manager-state", "status": "compatibility"},),
    ),
    RouteOwnership(
        "project_registry",
        "switchboard_project_registry",
        "suite.walls.project_registry",
        "switchboard.api_routes.project_registry",
        "adapter_runtime",
        "projection",
        "current",
        ({"endpoint": "/api/projects", "status": "deprecated"},),
    ),
    RouteOwnership(
        "runtime_health",
        "switchboard_runtime",
        "suite.walls.runtime_health",
        "switchboard.api_routes.runtime_health",
        "adapter_runtime",
        "none",
        "current",
        ({"endpoint": "/api/health", "status": "compatibility"},),
    ),
    RouteOwnership(
        "bric_registry",
        "switchboard_bric_registry",
        "suite.walls.bric_registry",
        "switchboard.api_routes.bric_registry",
        "adapter_runtime",
        "projection",
        "current",
        ({"endpoint": "/api/bric-board", "status": "compatibility"},),
    ),
    RouteOwnership(
        "git_gateway",
        "switchboard_git_gateway",
        "suite.walls.git_gateway",
        "switchboard.git_gateway_adapter",
        "adapter_runtime",
        "projection",
        "current",
        ({"endpoint": "/api/git", "status": "deprecated"},),
    ),
    RouteOwnership(
        "pull_bundle_safety",
        "switchboard_pull_bundle_safety",
        "suite.walls.git_gateway.sync_lane",
        "switchboard.pull_bundle_adapter",
        "adapter_runtime",
        "projection",
        "current",
        ({"endpoint": "/api/pull-bundle", "status": "compatibility"},),
    ),
    RouteOwnership(
        "context_packet_status",
        "switchboard_agentic_control",
        "suite.walls.context_packet",
        "switchboard.api_routes.context_packet_status",
        "adapter_runtime",
        "projection",
        "current",
        ({"endpoint": "/api/context-packet", "status": "deprecated"},),
    ),
)

ROUTE_OWNERSHIP_MAP: Mapping[str, RouteOwnership] = MappingProxyType(
    {record.route_key: record for record in ROUTE_OWNERSHIP}
)


def get_route_ownership(route_key: str) -> RouteOwnership:
    try:
        return ROUTE_OWNERSHIP_MAP[route_key]
    except KeyError as exc:
        raise KeyError(f"unknown Switchboard route ownership key: {route_key}") from exc


def route_ownership_records() -> tuple[dict[str, Any], ...]:
    return tuple(record.to_mapping() for record in ROUTE_OWNERSHIP)


def validate_route_ownership(records: tuple[RouteOwnership, ...] = ROUTE_OWNERSHIP) -> None:
    seen: set[str] = set()
    for record in records:
        if record.route_key not in ROUTE_KEYS:
            raise ValueError(f"unknown route key: {record.route_key}")
        if record.route_key in seen:
            raise ValueError(f"duplicate route key: {record.route_key}")
        seen.add(record.route_key)
        for field_name in ("owner", "wall", "adapter"):
            if not getattr(record, field_name).strip():
                raise ValueError(f"{record.route_key} missing {field_name}")
        if record.endpoint_truth == "generated_evidence":
            raise ValueError(f"{record.route_key} cannot use generated evidence as endpoint truth")
        if record.evidence_role not in EVIDENCE_ROLES:
            raise ValueError(f"{record.route_key} has invalid evidence role")
        if record.compatibility_status not in COMPATIBILITY_STATUSES:
            raise ValueError(f"{record.route_key} has invalid compatibility status")
        for legacy in record.legacy_endpoints:
            if legacy.get("status") not in {"compatibility", "deprecated"}:
                raise ValueError(f"{record.route_key} legacy endpoint missing compatibility status")
    missing = ROUTE_KEYS - seen
    if missing:
        raise ValueError(f"missing route keys: {', '.join(sorted(missing))}")
