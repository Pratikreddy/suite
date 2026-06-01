"""Switchboard v2 project-note/control-file contract.

Pure local metadata only: no node execution, network access, deploys, restarts,
SSH, schedulers, or provider logic.
"""

from __future__ import annotations

import re
from dataclasses import asdict, is_dataclass
from typing import Any, Iterable, Mapping


CONTROL_FILE_SCHEMA = "switchboard-control-file-project-note-v1"
ALLOWED_NODE_ACTIONS = ("sync_node", "check_node")
FORBIDDEN_NODE_ACTIONS = frozenset({"deploy", "restart", "ssh", "sftp", "scp", "rsync", "scheduler", "execute"})
SECRET_KEYS = frozenset({"secret", "token", "password", "api_key", "apikey", "authorization", "credential", "private_key"})
SECRET_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(secret|password|token|api[_-]?key|authorization)\s*[:=]"),
    re.compile(r"(?i)\b[A-Z_]*(SECRET|TOKEN|PASSWORD|API_KEY|AUTHORIZATION)[A-Z_]*="),
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
)


class ControlFileError(ValueError):
    """Raised when project-note/control-file metadata is invalid or unsafe."""


def build_project_note(data: Mapping[str, Any] | object) -> dict[str, Any]:
    """Validate and normalize one project note into deterministic metadata."""

    record = _mapping(data)
    generated_at = _required(record, "generated_at")
    updated_at = _required(record, "updated_at")
    project_id = _required(record, "project_id")
    company_id = _required(record, "company_id")
    dependency_notes = _safe_text(_optional(record.get("dependency_notes")) or "", "dependency_notes")
    agent_note = _safe_text(_optional(record.get("agent_note")) or "", "agent_note")

    note = {
        "schema_version": CONTROL_FILE_SCHEMA,
        "project_id": _safe_text(project_id, "project_id"),
        "company_id": _safe_text(company_id, "company_id"),
        "frontend_ports": _ports(record.get("frontend_ports", ()), "frontend_ports"),
        "backend_ports": _ports(record.get("backend_ports", ()), "backend_ports"),
        "dependency_notes": dependency_notes,
        "agent_note": agent_note,
        "node_health": _safe_metadata(record.get("node_health", {}) or {}),
        "source_refs": _source_refs(record.get("source_refs", ()) or ()),
        "generated_at": generated_at,
        "updated_at": updated_at,
        "node_action_contract": node_action_contract(),
    }
    return note


def node_action_contract() -> dict[str, Any]:
    """Return the complete backend action surface for the local node manager."""

    return {
        "allowed_actions": list(ALLOWED_NODE_ACTIONS),
        "forbidden_actions": sorted(FORBIDDEN_NODE_ACTIONS),
        "scope": "local_metadata_only",
    }


def validate_node_action(action: str) -> str:
    normalized = _slug_action(action)
    if normalized in FORBIDDEN_NODE_ACTIONS or normalized not in ALLOWED_NODE_ACTIONS:
        raise ControlFileError(f"forbidden node action: {action}")
    return normalized


def _mapping(raw: Mapping[str, Any] | object) -> Mapping[str, Any]:
    if isinstance(raw, Mapping):
        return raw
    if is_dataclass(raw):
        return asdict(raw)
    return {
        "project_id": getattr(raw, "project_id", ""),
        "company_id": getattr(raw, "company_id", ""),
        "frontend_ports": getattr(raw, "frontend_ports", ()),
        "backend_ports": getattr(raw, "backend_ports", ()),
        "dependency_notes": getattr(raw, "dependency_notes", ""),
        "agent_note": getattr(raw, "agent_note", ""),
        "node_health": getattr(raw, "node_health", {}),
        "source_refs": getattr(raw, "source_refs", ()),
        "generated_at": getattr(raw, "generated_at", ""),
        "updated_at": getattr(raw, "updated_at", ""),
    }


def _source_refs(values: Iterable[Any]) -> list[dict[str, str]]:
    refs_by_id: dict[str, set[str]] = {}
    for raw in values:
        item = raw if isinstance(raw, Mapping) else {"source_ref_id": raw, "label": raw}
        source_ref_id = _safe_text(_required(item, "source_ref_id"), "source_ref_id")
        label = _safe_text(_optional(item.get("label")) or source_ref_id, "source_ref_label")
        refs_by_id.setdefault(source_ref_id, set()).add(label)
    return [
        {"source_ref_id": source_ref_id, "label": sorted(labels)[0]}
        for source_ref_id, labels in sorted(refs_by_id.items())
    ]


def _ports(values: Iterable[Any], field: str) -> list[int]:
    ports: set[int] = set()
    for value in values:
        if isinstance(value, bool):
            raise ControlFileError(f"{field} contains invalid port")
        text = str(value).strip()
        if not text.isdigit():
            raise ControlFileError(f"{field} contains invalid port")
        port = int(text)
        if port < 1 or port > 65535:
            raise ControlFileError(f"{field} contains invalid port")
        ports.add(port)
    return sorted(ports)


def _safe_metadata(data: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in sorted(data.items()):
        key_text = str(key)
        if _slug_key(key_text) in SECRET_KEYS:
            safe[key_text] = "[redacted]"
        else:
            safe[key_text] = _safe_value(value, key_text)
    return safe


def _safe_value(value: Any, field: str) -> Any:
    if isinstance(value, Mapping):
        return _safe_metadata(value)
    if isinstance(value, (list, tuple)):
        return [_safe_value(item, field) for item in value]
    if isinstance(value, str):
        return _safe_text(value, field)
    return value


def _safe_text(value: str, field: str) -> str:
    text = str(value).strip()
    if any(pattern.search(text) for pattern in SECRET_PATTERNS):
        raise ControlFileError(f"{field} contains raw secret-shaped data")
    return text


def _required(data: Mapping[str, Any], key: str) -> str:
    value = _optional(data.get(key))
    if not value:
        raise ControlFileError(f"control file missing {key}")
    return value


def _optional(value: Any) -> str | None:
    text = "" if value is None else str(value).strip()
    return text or None


def _slug_action(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _slug_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
