"""Switchboard Project Tree contract.

Pure metadata projection only: no git execution, network access, or raw env data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping


PROJECT_TREE_SCHEMA = "switchboard-project-tree-v2"
FORBIDDEN_KEYS = frozenset(
    {"env", "environment", "secret", "token", "password", "api_key", "host", "hostname", "username", "user", "command", "cmd", "shell"}
)
FORBIDDEN_VALUE_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(secret|password|token|api[_-]?key)\s*[:=]"),
    re.compile(r"(?i)\b[A-Z_]*(SECRET|TOKEN|PASSWORD|API_KEY)[A-Z_]*="),
)


class ProjectTreeError(ValueError):
    """Raised when project tree input cannot be safely projected."""


@dataclass(frozen=True)
class SourceRef:
    source_ref_id: str
    source_kind: str
    label: str
    digest: str | None = None
    observed_at: str | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "SourceRef":
        return cls(
            source_ref_id=_required(data, "source_ref_id"),
            source_kind=_required(data, "source_kind"),
            label=_required(data, "label"),
            digest=_optional(data.get("digest")),
            observed_at=_optional(data.get("observed_at")),
        )


@dataclass(frozen=True)
class TreeNode:
    node_type: str
    label: str
    source_refs: tuple[str, ...] = field(default_factory=tuple)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "TreeNode":
        return cls(
            node_type=_required(data, "node_type"),
            label=_required(data, "label"),
            source_refs=tuple(_unique_strings(data.get("source_refs", ()))),
            metadata=dict(data.get("metadata", {}) or {}),
        )


@dataclass(frozen=True)
class ProjectSeed:
    company: str
    project: str
    source_refs: tuple[SourceRef, ...] = field(default_factory=tuple)
    tree_nodes: tuple[TreeNode, ...] = field(default_factory=tuple)
    updated_at: str | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "ProjectSeed":
        return cls(
            company=_required(data, "company"),
            project=_required(data, "project"),
            source_refs=tuple(SourceRef.from_mapping(item) for item in data.get("source_refs", ()) or ()),
            tree_nodes=tuple(TreeNode.from_mapping(item) for item in data.get("tree_nodes", ()) or ()),
            updated_at=_optional(data.get("updated_at")),
        )


def build_project_tree(seeds: Iterable[ProjectSeed | Mapping[str, Any]], *, generated_at: str) -> dict[str, Any]:
    if not generated_at.strip():
        raise ProjectTreeError("project tree requires generated_at")
    companies: dict[str, dict[str, Any]] = {}
    seen_projects: set[str] = set()
    for seed in (_coerce_seed(item) for item in seeds):
        _validate_seed(seed)
        company_id = stable_company_id(seed.company)
        project_id = stable_project_id(seed.company, seed.project)
        if project_id in seen_projects:
            raise ProjectTreeError(f"duplicate project tree entry: {project_id}")
        seen_projects.add(project_id)
        company = companies.setdefault(
            company_id,
            {"company_id": company_id, "name": seed.company, "projects": [], "source_refs": [], "updated_at": generated_at},
        )
        project_refs = [_source_ref_payload(ref) for ref in seed.source_refs]
        company["source_refs"] = sorted({*company["source_refs"], *(ref["source_ref_id"] for ref in project_refs)})
        company["projects"].append(
            {
                "project_id": project_id,
                "name": seed.project,
                "company_id": company_id,
                "updated_at": seed.updated_at or generated_at,
                "source_refs": project_refs,
                "tree_nodes": [_tree_node_payload(project_id, node) for node in seed.tree_nodes],
            }
        )
    return {
        "schema_version": PROJECT_TREE_SCHEMA,
        "generated_at": generated_at,
        "companies": sorted(companies.values(), key=lambda item: item["company_id"]),
    }


def source_refs_from_import_manifest(manifest: Mapping[str, Any], *, observed_at: str | None = None) -> tuple[SourceRef, ...]:
    refs: list[SourceRef] = []
    for item in manifest.get("source_hashes", ()) or ():
        key = _required(item, "key")
        refs.append(SourceRef(f"source-hash:{_slug(key)}", "source_hash", key, _optional(item.get("sha256")), observed_at))
    for key, item in sorted((manifest.get("section_digests", {}) or {}).items()):
        refs.append(SourceRef(f"section-digest:{_slug(key)}", "section_digest", key, _optional(item.get("sha256")), observed_at))
    return tuple(refs)


def _tree_node_payload(project_id: str, node: TreeNode) -> dict[str, Any]:
    metadata = _redacted_metadata(node.metadata)
    return {
        "node_id": f"{project_id}:node:{_slug(node.node_type)}:{_slug(node.label)}",
        "node_type": node.node_type,
        "label": node.label,
        "source_refs": list(node.source_refs),
        "metadata": metadata,
    }


def _source_ref_payload(ref: SourceRef) -> dict[str, Any]:
    _reject_raw_value(ref.label)
    return {
        "source_ref_id": ref.source_ref_id,
        "source_kind": ref.source_kind,
        "label": ref.label,
        "digest": ref.digest,
        "observed_at": ref.observed_at,
    }


def _redacted_metadata(data: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in sorted(data.items()):
        if _key_slug(str(key)) in FORBIDDEN_KEYS:
            safe[str(key)] = "[redacted]"
            continue
        safe[str(key)] = _safe_value(value)
    return safe


def _safe_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _redacted_metadata(value)
    if isinstance(value, (list, tuple)):
        return [_safe_value(item) for item in value]
    text = str(value)
    _reject_raw_value(text)
    return value


def _validate_seed(seed: ProjectSeed) -> None:
    _reject_raw_value(seed.company)
    _reject_raw_value(seed.project)
    for node in seed.tree_nodes:
        _reject_raw_value(node.label)
        _reject_raw_value(node.node_type)


def _reject_raw_value(text: str) -> None:
    if any(pattern.search(text) for pattern in FORBIDDEN_VALUE_PATTERNS):
        raise ProjectTreeError("project tree input contains raw secret or env-shaped data")


def stable_company_id(company: str) -> str:
    return f"company:{_slug(company)}"


def stable_project_id(company: str, project: str) -> str:
    return f"project:{_slug(company)}:{_slug(project)}"


def _coerce_seed(item: ProjectSeed | Mapping[str, Any]) -> ProjectSeed:
    return item if isinstance(item, ProjectSeed) else ProjectSeed.from_mapping(item)


def _required(data: Mapping[str, Any], key: str) -> str:
    value = _optional(data.get(key))
    if not value:
        raise ProjectTreeError(f"project tree missing {key}")
    return value


def _optional(value: Any) -> str | None:
    text = "" if value is None else str(value).strip()
    return text or None


def _unique_strings(values: Iterable[Any]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "unknown"


def _key_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "unknown"
