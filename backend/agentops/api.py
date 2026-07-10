"""Framework-neutral Agent Ops API payloads.

The main HTTP server can wrap these functions without duplicating validation.
Keeping the domain API separate also allows scratch database tests to exercise
the same behavior before the legacy read API is split into routers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .generator import DEFAULT_OUTPUTS, build_outputs
from .models import AgentOpsValidationError, OutputSpec
from .path_safety import DEFAULT_BUILD_ROOT
from .postgres import AgentOpsDatabaseError, read_agentops_snapshot
from .repository import AgentOpsConflictError, entry_api_payload, write_agentops_entry


def _string_list(value: Any, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    if not isinstance(value, list):
        raise AgentOpsValidationError("filter values must be arrays")
    return tuple(str(item).strip() for item in value if str(item).strip())


def _output_specs(value: Any) -> tuple[OutputSpec, ...]:
    if value is None:
        return DEFAULT_OUTPUTS
    if not isinstance(value, list):
        raise AgentOpsValidationError("outputs must be an array")
    specs: list[OutputSpec] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise AgentOpsValidationError(f"outputs[{index}] must be an object")
        specs.append(OutputSpec(str(item.get("kind") or ""), str(item.get("relative_path") or "")))
    return tuple(specs)


def build_api_payload(
    connection: Any,
    body: Mapping[str, Any] | None,
    *,
    configured_output_root: Path | str = DEFAULT_BUILD_ROOT,
) -> tuple[int, dict[str, Any]]:
    """Validate, read one PostgreSQL snapshot, and build requested artifacts."""

    body = body or {}
    try:
        statuses = _string_list(body.get("statuses"), ("active",))
        privacy_levels = _string_list(
            body.get("privacy_levels"),
            ("public_safe", "internal", "private"),
        )
        specs = _output_specs(body.get("outputs"))
        dry_run = body.get("dry_run", False)
        if not isinstance(dry_run, bool):
            raise AgentOpsValidationError("dry_run must be a boolean")
        entries = read_agentops_snapshot(
            connection,
            statuses=statuses,
            privacy_levels=privacy_levels,
        )
        result = build_outputs(
            entries,
            output_root=configured_output_root,
            specs=specs,
            statuses=statuses,
            privacy_levels=privacy_levels,
            dry_run=dry_run,
        )
        return 200, {"ok": True, **result.as_dict()}
    except AgentOpsValidationError as exc:
        return 400, {"ok": False, "error": "invalid_agentops_build", "detail": str(exc)}
    except AgentOpsDatabaseError as exc:
        return 503, {"ok": False, "error": "agentops_database_unavailable", "detail": str(exc)}


def write_api_payload(
    connection: Any,
    body: Mapping[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    """Validate and append one Agent Ops version through the production writer."""

    try:
        entry, created = write_agentops_entry(connection, body or {})
        return (201 if created else 200), entry_api_payload(entry, created=created)
    except AgentOpsValidationError as exc:
        return 400, {"ok": False, "error": "invalid_agentops_write", "detail": str(exc)}
    except AgentOpsConflictError as exc:
        return 409, {"ok": False, "error": "agentops_write_conflict", "detail": str(exc)}
    except AgentOpsDatabaseError as exc:
        return 503, {"ok": False, "error": "agentops_database_unavailable", "detail": str(exc)}
