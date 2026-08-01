"""Deterministic UUIDs for durable Suite identities.

Database rows never receive a random identifier.  Callers provide the stable
source/type components and this module derives the same UUID on every rebuild.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any


SUITE_ID_NAMESPACE = uuid.UUID("aa4c7f7f-f771-5ac8-a2f3-cad5c8b86b80")
_SCOPE_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")


def _canonical(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _canonical(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_canonical(item) for item in value]
    raise TypeError(f"unsupported deterministic-id component: {type(value).__name__}")


def stable_uuid(scope: str, *components: Any) -> uuid.UUID:
    """Return a stable UUIDv5 for a named Suite identity scope."""

    if not _SCOPE_RE.fullmatch(scope):
        raise ValueError(f"invalid deterministic-id scope: {scope!r}")
    if not components:
        raise ValueError("at least one deterministic-id component is required")
    payload = json.dumps(
        {"scope": scope, "components": [_canonical(item) for item in components]},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return uuid.uuid5(SUITE_ID_NAMESPACE, payload)


def registry_id(registry_level: str, child_table: str, stable_name: str) -> uuid.UUID:
    if registry_level not in {
        "row_type",
        "source_lane",
        "consumption_lane",
        "relationship_lane",
    }:
        raise ValueError(f"invalid registry level: {registry_level!r}")
    if not child_table.strip() or not stable_name.strip():
        raise ValueError("child_table and stable_name are required")
    return stable_uuid("registry", registry_level, child_table.strip(), stable_name.strip())


def palimpsest_id(
    row_type_registry_id: uuid.UUID | str,
    source_lane_registry_id: uuid.UUID | str,
    type_stable_id: str,
) -> uuid.UUID:
    if not type_stable_id.strip():
        raise ValueError("type_stable_id is required")
    return stable_uuid(
        "palimpsest",
        uuid.UUID(str(row_type_registry_id)),
        uuid.UUID(str(source_lane_registry_id)),
        type_stable_id.strip(),
    )


def agentops_id(logical_key: str, version: int) -> uuid.UUID:
    if not logical_key.strip():
        raise ValueError("logical_key is required")
    if version < 1:
        raise ValueError("version must be positive")
    return stable_uuid("agentops", logical_key.strip(), version)
