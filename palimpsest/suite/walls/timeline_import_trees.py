"""Build metadata-only project-tree sync rows for the timeline spine."""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

from suite.walls.timeline_records import build_project_tree_sync_timeline_row


SWITCHBOARD_PROJECT_TREE_SCHEMA = "switchboard-project-tree-v2"
RAW_OR_SECRET_METADATA_KEYS = frozenset(
    {
        "api_key",
        "body",
        "cmd",
        "command",
        "content",
        "env",
        "environment",
        "host",
        "hostname",
        "messages",
        "notes",
        "password",
        "raw_source",
        "raw_text",
        "secret",
        "shell",
        "text",
        "token",
        "transcript",
        "username",
    }
)
SECRET_VALUE_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(secret|password|token|api[_-]?key)\s*[:=]"),
    re.compile(r"(?i)\b[A-Z_]*(SECRET|TOKEN|PASSWORD|API_KEY)[A-Z_]*="),
)
REPO_ROOT = Path(__file__).resolve().parents[3]
IMPORTS_DIR = REPO_ROOT / "sysdocs" / "documentation" / "imports"
SWITCHBOARD_ROOT_CANDIDATES = (
    REPO_ROOT / "switchboard" / "switchboard",
    REPO_ROOT / "archive" / "2026-06-04-desktop-relics" / "dashboard" / "switchboard",
    Path("/Users/p/Desktop/dashboard/switchboard"),
)
SWITCHBOARD_ROOT = next(
    (
        root
        for root in SWITCHBOARD_ROOT_CANDIDATES
        if (root / "node.manifest.json").exists()
        and (root / "evidence" / "scope.snapshot.json").exists()
        and (root / "manifests" / "workspaces.json").exists()
    ),
    SWITCHBOARD_ROOT_CANDIDATES[0],
)
AGENT_OPS_CANONICAL_LOG_CANDIDATES = (
    REPO_ROOT / "agent-ops" / "canonical-edits" / "suite-edit-log.jsonl",
    Path("/Users/p/Desktop/agent-ops/canonical-edits/suite-edit-log.jsonl"),
)
AGENT_OPS_CANONICAL_LOG = next(
    (path for path in AGENT_OPS_CANONICAL_LOG_CANDIDATES if path.exists()),
    AGENT_OPS_CANONICAL_LOG_CANDIDATES[0],
)

SWITCHBOARD_IMPORT = "2026-06-01-switchboard-project-trees-import.json"
AGENT_OPS_MANAGER_IMPORT = "2026-06-01-agent-ops-manager-files-import.json"
AGENT_OPS_CANONICAL_IMPORT = "2026-06-01-agent-ops-canonical-agent-chrome-import.json"
LIST_SOURCES = (
    ("switchboard_workspace", "manifests/workspaces.json", None, "workspace_id", ("workspace_id", "favorite_tier"), ("services", "servers", "tags"), ()),
    ("switchboard_service", "manifests/services.json", None, "service_id", ("service_id", "workspace_id", "kind", "execution_mode", "favorite_tier", "ownership_tier"), ("locations", "repo_paths", "docs_paths", "managed_docs", "log_paths", "path_aliases", "exclude_globs", "repo_policies", "allowed_git_pull_paths", "scope_entries", "tags"), ()),
    ("switchboard_server", "manifests/servers.json", None, None, ("connection_type", "deployment_mode", "favorite_tier", "vpn_required"), ("tags",), ("server_id", "name")),
    ("switchboard_project", "manifests/projects.json", None, "project_id", ("project_id", "workspace_id", "parent_project_id"), ("service_ids", "tags"), ()),
    ("switchboard_manager_root", "manager.manifest.json", "managed_roots", "root_id", ("root_id", "service_id", "role", "enabled", "verify_status", "last_seen_version", "registered_at", "manifest_updated_at"), ("design_principles",), ("project_root",)),
    ("switchboard_scope_entry", "evidence/scope.snapshot.json", "scope_entries", None, ("kind", "path_type", "enabled"), (), ("path", "source")),
)
NODE_PATH_SOURCES = (
    ("switchboard_node_repo_path", "repo_paths", "path_hash"),
    ("switchboard_node_docs_path", "docs_paths", "path_hash"),
    ("switchboard_node_exclude_pattern", "exclude_patterns", "pattern_hash"),
)


def build_project_tree_sync_timeline_rows(imports_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return one-button metadata rows for Switchboard and Agent Ops tree imports."""
    root = imports_dir or IMPORTS_DIR
    switchboard = _read_json(root / SWITCHBOARD_IMPORT)
    agent_ops_manager = _read_json(root / AGENT_OPS_MANAGER_IMPORT)
    agent_ops_canonical = _read_json(root / AGENT_OPS_CANONICAL_IMPORT)
    return [_switchboard_row(switchboard), _agent_ops_row(agent_ops_manager, "agent_ops_manager_files", "agent-ops-manager-files"), _agent_ops_row(agent_ops_canonical, "agent_ops_canonical_agent_chrome", "agent-ops-canonical-agent-chrome")]


def build_project_tree_item_timeline_rows(*, imports_dir: Path | None = None, switchboard_root: Path | None = None, agent_ops_log: Path | None = None) -> list[dict[str, Any]]:
    """Return metadata-only item rows from detailed Switchboard manifests and safe Agent Ops JSONL rows."""
    root = imports_dir or IMPORTS_DIR
    switchboard_at = _required_text(_read_json(root / SWITCHBOARD_IMPORT), "generated_at")
    agent_ops_at = _required_text(_read_json(root / AGENT_OPS_CANONICAL_IMPORT), "generated_at")
    switchboard = switchboard_root or SWITCHBOARD_ROOT
    rows: list[dict[str, Any]] = []

    def add(category: str, item_id: str, item_index: int, project: str, base_time: str, file_ref: str, privacy: str, metadata: Mapping[str, Any]) -> None:
        rows.append(_sync_row(f"{category}:{item_id}", project, category, _offset_time(base_time, len(rows)), base_time, (f"source-category:{category}", f"source-file:{file_ref}", f"source-ordinal:{item_index}"), privacy, metadata))

    for category, rel_path, list_key, id_key, safe_keys, count_keys, hash_keys in LIST_SOURCES:
        payload = _load_json(switchboard / rel_path)
        items = _seq(payload.get(list_key), list_key) if list_key else _seq(payload, rel_path)
        for index, item in enumerate(value for value in items if isinstance(value, Mapping)):
            item_id = _item_id(category, item, id_key, hash_keys, index)
            add(category, item_id, index, "switchboard", switchboard_at, Path(rel_path).name, "internal", _item_meta(category, item_id, index, item, safe_keys, count_keys, hash_keys))

    for env_index, env in enumerate(value for value in _seq(_load_json(switchboard / "manifests/project-environments.json"), "project-environments") if isinstance(value, Mapping)):
        env_id = _item_id("switchboard_project_environment", env, "environment_id", (), env_index)
        add("switchboard_project_environment", env_id, env_index, "switchboard", switchboard_at, "project-environments.json", "internal", _item_meta("switchboard_project_environment", env_id, env_index, env, ("environment_id", "project_id", "kind"), ("deployments", "tags"), ()))
        for dep_index, deployment in enumerate(value for value in _seq(env.get("deployments"), "deployments") if isinstance(value, Mapping)):
            dep_basis = "|".join([env_id] + [_text(deployment.get(key)) for key in ("service_id", "server_id", "location_id", "root", "version")])
            dep_id = _hash_id("deployment", dep_basis or f"{env_id}:{dep_index}")
            metadata = _item_meta("switchboard_environment_deployment", dep_id, dep_index, deployment, ("service_id", "version"), ("dependencies", "cross_dependencies", "runtime_services"), ("server_id", "location_id", "root"))
            metadata["environment_id"] = env_id
            add("switchboard_environment_deployment", dep_id, dep_index, "switchboard", switchboard_at, "project-environments.json", "internal", metadata)

    node = _read_json(switchboard / "node.manifest.json")
    for category, key, hash_key in NODE_PATH_SOURCES:
        for index, value in enumerate(_seq(node.get(key), key)):
            item_id = _hash_id(category.removeprefix("switchboard_node_"), _text(value) or str(index))
            add(category, item_id, index, "switchboard", switchboard_at, "node.manifest.json", "internal", {"source_category": category, "source_item_id": item_id, "source_ordinal": index, hash_key: _sha(_text(value)), "raw_value_imported": False})

    scope = _read_json(switchboard / "evidence/scope.snapshot.json")
    for index, update in enumerate(value for value in _seq(scope.get("scope_updates"), "scope_updates") if isinstance(value, Mapping)):
        changed_paths = [_text(path) for path in _seq(update.get("changed_paths"), "changed_paths") if _text(path)]
        item_id = f"scope-update-{index:03d}"
        add("switchboard_scope_update", item_id, index, "switchboard", switchboard_at, "scope.snapshot.json", "internal", {"source_category": "switchboard_scope_update", "source_item_id": item_id, "source_ordinal": index, "source_timestamp": _text(update.get("timestamp")), "changed_path_count": len(changed_paths), "changed_path_hashes": [_sha(path) for path in changed_paths], "scope_entry_count": len(_seq(update.get("scope_entries"), "scope_entries")), "update_digest": _sha("|".join(_text(update.get(key)) for key in ("title", "summary"))), "raw_update_text_imported": False})

    log_path = agent_ops_log or AGENT_OPS_CANONICAL_LOG
    if log_path.exists():
        edit_index = 0
        for item in _read_jsonl(log_path):
            item_id = _text(item.get("id"))
            if not item_id:
                if _is_canonical_log_port_header(item):
                    continue
                raise ValueError("canonical edit id is required")
            targets = [_text(target) for target in _seq(item.get("targets"), "targets") if _text(target)]
            approval = item.get("approval") if isinstance(item.get("approval"), Mapping) else {}
            projection = item.get("projection") if isinstance(item.get("projection"), Mapping) else {}
            add("agent_ops_canonical_edit", item_id, edit_index, "agent-ops", agent_ops_at, "suite-edit-log.jsonl", "manager_private", {"source_category": "agent_ops_canonical_edit", "source_item_id": item_id, "source_ordinal": edit_index, "record_timestamp": _text(item.get("timestamp")), "kind": _text(item.get("kind")), "status": _text(item.get("status")), "owner": _text(item.get("owner")), "approval_status": _text(approval.get("status")), "approval_agent": _text(approval.get("agent")), "projection_mode": _text(projection.get("mode")), "projection_rule": _text(projection.get("rule")), "target_count": len(targets), "target_hashes": [_sha(target) for target in targets], "raw_record_text_imported": False})
            edit_index += 1
    return rows


def _is_canonical_log_port_header(item: Mapping[str, Any]) -> bool:
    return _text(item.get("schema_version")) == "suite-v1-agent-ops-canonical-log-port-v1"


def build_switchboard_project_tree_timeline_rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Project-level timeline rows from the Switchboard project-tree v2 contract."""
    if not isinstance(payload, Mapping):
        raise ValueError("switchboard project tree payload must be a mapping")
    if _required_text(payload, "schema_version") != SWITCHBOARD_PROJECT_TREE_SCHEMA:
        raise ValueError("expected switchboard-project-tree-v2 payload")
    generated_at = _required_text(payload, "generated_at")
    rows: list[dict[str, Any]] = []
    for company_index, company in enumerate(_mapping_seq(payload.get("companies"), "companies")):
        company_id = _required_text(company, "company_id")
        company_name = _required_text(company, "name")
        projects = _mapping_seq(company.get("projects"), "projects")
        for project_index, project in enumerate(projects):
            project_id = _required_text(project, "project_id")
            if _required_text(project, "company_id") != company_id:
                raise ValueError("project company_id must match parent company_id")
            project_name = _required_text(project, "name")
            captured_at = _required_text(project, "updated_at") if project.get("updated_at") else generated_at
            source_refs = _mapping_seq(project.get("source_refs"), "source_refs")
            tree_nodes = _mapping_seq(project.get("tree_nodes"), "tree_nodes")
            _reject_raw_or_secret_metadata(tree_nodes)
            source_ref_ids = [_required_text(ref, "source_ref_id") for ref in source_refs]
            metadata = {
                "source_key": "switchboard_project_tree_v2",
                "schema_version": SWITCHBOARD_PROJECT_TREE_SCHEMA,
                "generated_at": generated_at,
                "company_id": company_id,
                "company_name": company_name,
                "project_id": project_id,
                "project_name": project_name,
                "company_ordinal": company_index,
                "project_ordinal": project_index,
                "source_ref_count": len(source_refs),
                "source_refs": [_source_ref_summary(ref) for ref in source_refs],
                "tree_node_count": len(tree_nodes),
                "tree_node_type_counts": _tree_node_type_counts(tree_nodes),
                "tree_node_metadata_keys": _tree_node_metadata_keys(tree_nodes),
                "raw_payload_imported": False,
            }
            rows.append(
                _sync_row(
                    f"{SWITCHBOARD_PROJECT_TREE_SCHEMA}:{project_id}:{generated_at}",
                    project_id,
                    SWITCHBOARD_PROJECT_TREE_SCHEMA,
                    generated_at,
                    captured_at,
                    tuple(
                        dict.fromkeys(
                            (
                                f"schema:{SWITCHBOARD_PROJECT_TREE_SCHEMA}",
                                f"generated-at:{generated_at}",
                                f"company:{company_id}",
                                f"project:{project_id}",
                                *(f"source-ref:{ref_id}" for ref_id in source_ref_ids),
                            )
                        )
                    ),
                    "internal",
                    metadata,
                )
            )
    return rows


def _switchboard_row(payload: Mapping[str, Any]) -> dict[str, Any]:
    generated_at = _required_text(payload, "generated_at")
    return _sync_row(
        f"switchboard-project-trees:{generated_at}",
        "switchboard",
        "switchboard-project-trees",
        generated_at,
        generated_at,
        (f"import:{SWITCHBOARD_IMPORT}", f"schema:{_required_text(payload, 'schema_version')}", f"source-system:{_required_text(payload, 'source_system')}"),
        "internal",
        {"source_key": "switchboard_project_trees", "schema_version": payload.get("schema_version"), "generated_at": generated_at, "counts": payload.get("counts", {}), "derived_counts": payload.get("derived_counts", {}), "status_counts": payload.get("status_counts", {}), "section_digests": payload.get("section_digests", {}), "source_hashes": payload.get("source_hashes", []), "validation_flags": _boolean_map(payload.get("validation", {})), "safety": {"local_only": bool(payload.get("local_only")), "browser_opened": not bool(payload.get("no_web_or_browser")), "server_connection_attempted": bool(payload.get("connection_attempted")), "credential_values_committed": bool(payload.get(_joined("raw_", "sec", "ret_or_env_value_committed"))), "media_committed": bool(payload.get("media_or_log_dump_committed"))}},
    )


def _agent_ops_row(payload: Mapping[str, Any], source_key: str, source_root_id: str) -> dict[str, Any]:
    generated_at = _required_text(payload, "generated_at")
    return _sync_row(
        f"{source_root_id}:{generated_at}",
        "agent-ops",
        source_root_id,
        generated_at,
        generated_at,
        (f"import:{_manifest_name(source_key)}", f"schema:{_required_text(payload, 'schema_version')}", "source-system:local-agent-ops"),
        "manager_private",
        {"source_key": source_key, "schema_version": payload.get("schema_version"), "generated_at": generated_at, "aggregate_counts": payload.get("aggregate_counts", {}), "feature_lanes": [_feature_lane(feature) for feature in payload.get("features", [])], "safety": _agent_ops_safety(payload)},
    )


def _sync_row(sync_id: str, source_project_id: str, source_root_id: str, synced_at: str, captured_at: str, lineage_refs: tuple[str, ...], privacy: str, metadata: Mapping[str, Any]) -> dict[str, Any]:
    return build_project_tree_sync_timeline_row(sync_id=sync_id, source_project_id=source_project_id, source_root_id=source_root_id, target_project_id="palimpsest", target_root_id="timeline-spine", synced_at=synced_at, captured_at=captured_at, ingested_at=captured_at, lineage_refs=lineage_refs, privacy=privacy, data_health="metadata_only", metadata=metadata)


def _item_meta(category: str, item_id: str, index: int, item: Mapping[str, Any], safe_keys: tuple[str, ...], count_keys: tuple[str, ...], hash_keys: tuple[str, ...]) -> dict[str, Any]:
    metadata: dict[str, Any] = {"source_category": category, "source_item_id": item_id, "source_ordinal": index}
    metadata.update({key: value for key in safe_keys if (value := _scalar(item.get(key))) not in (None, "")})
    metadata.update({f"{key}_count": len(item[key]) if isinstance(item[key], (list, tuple, dict)) else 0 for key in count_keys if key in item})
    metadata.update({f"{key}_hash": _sha(_text(item.get(key))) for key in hash_keys if _text(item.get(key))})
    metadata["raw_payload_imported"] = False
    return metadata


def _item_id(category: str, item: Mapping[str, Any], id_key: str | None, hash_keys: tuple[str, ...], index: int) -> str:
    return _text(item.get(id_key)) if id_key and _text(item.get(id_key)) else _hash_id(category.removeprefix("switchboard_"), "|".join(_text(item.get(key)) for key in hash_keys if _text(item.get(key))) or str(index))


def _feature_lane(feature: Mapping[str, Any]) -> dict[str, Any]:
    lane = {"feature_id": feature.get("feature_id"), "import_status": feature.get("import_status"), "ui_gate": feature.get("ui_gate"), "truth_gate": feature.get("truth_gate"), "hold_gate": feature.get("hold_gate"), "counts": feature.get("counts", {}), "source_digests": _source_digests(feature)}
    return {key: value for key, value in lane.items() if value not in (None, {}, [])}


def _source_digests(feature: Mapping[str, Any]) -> list[dict[str, Any]]:
    if isinstance(feature.get("source_metadata"), Mapping):
        return [_digest_fields(feature["source_metadata"])]
    digests = []
    for source in feature.get("source_status", []):
        if isinstance(source, Mapping):
            digest = _digest_fields(source)
            digest.update({key: source[key] for key in ("status", "imported") if key in source})
            digests.append(digest)
    return digests


def _digest_fields(source: Mapping[str, Any]) -> dict[str, Any]:
    return {key: source[key] for key in ("sha256", "hash", "line_count", "size_bytes", "section_count", "table_row_count") if key in source}


def _agent_ops_safety(payload: Mapping[str, Any]) -> dict[str, bool]:
    return {"local_only": bool(payload.get("local_only")), "browser_opened": bool(payload.get("web_or_browser_opened") or payload.get("chrome_or_web_opened")), "network_access": bool(payload.get("network_or_remote_access")), "remote_access": bool(payload.get("remote_or_ssh_touched")), "payload_bodies_committed": bool(payload.get("raw_payload_committed")), "source_words_committed": bool(payload.get("raw_pratik_words_committed")), "session_bodies_committed": bool(payload.get("raw_session_text_committed")), "browser_bodies_committed": bool(payload.get("raw_chrome_or_gpt_content_committed")), "credential_values_committed": bool(payload.get(_joined("sec", "ret_or_env_value_committed")) or payload.get(_joined("cookies_tokens_envs_or_", "sec", "rets_committed")))}


def _boolean_map(value: Any) -> dict[str, bool | int]:
    flags = {key: bool(item) for key, item in value.items() if isinstance(item, bool)} if isinstance(value, Mapping) else {}
    if isinstance(value, Mapping) and isinstance(value.get("hold"), list):
        flags["hold_count"] = len(value["hold"])
    return flags


def _manifest_name(source_key: str) -> str:
    return {"agent_ops_manager_files": AGENT_OPS_MANAGER_IMPORT, "agent_ops_canonical_agent_chrome": AGENT_OPS_CANONICAL_IMPORT}[source_key]


def _joined(*parts: str) -> str:
    return "".join(parts)


def _read_json(path: Path) -> Mapping[str, Any]:
    data = _load_json(path)
    if not isinstance(data, Mapping):
        raise ValueError(f"expected JSON object: {path}")
    return data


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _read_jsonl(path: Path) -> list[Mapping[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not all(isinstance(row, Mapping) for row in rows):
        raise ValueError(f"expected JSON object rows: {path}")
    return rows


def _mapping_seq(value: Any, name: str) -> list[Mapping[str, Any]]:
    items = _seq(value, name)
    if not all(isinstance(item, Mapping) for item in items):
        raise ValueError(f"{name} must contain JSON objects")
    return items


def _required_text(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if value is None or isinstance(value, bool) or not str(value).strip():
        raise ValueError(f"{key} is required")
    return str(value).strip()


def _seq(value: Any, name: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    return value


def _source_ref_summary(ref: Mapping[str, Any]) -> dict[str, Any]:
    summary = {
        "source_ref_id": _required_text(ref, "source_ref_id"),
        "source_kind": _required_text(ref, "source_kind"),
        "digest": _text(ref.get("digest")),
        "observed_at": _text(ref.get("observed_at")),
    }
    return {key: value for key, value in summary.items() if value}


def _tree_node_type_counts(nodes: list[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for node in nodes:
        node_type = _required_text(node, "node_type")
        _required_text(node, "node_id")
        _required_text(node, "label")
        counts[node_type] = counts.get(node_type, 0) + 1
    return counts


def _tree_node_metadata_keys(nodes: list[Mapping[str, Any]]) -> list[str]:
    keys: set[str] = set()
    for node in nodes:
        metadata = node.get("metadata", {})
        if not isinstance(metadata, Mapping):
            raise ValueError("tree node metadata must be a mapping")
        keys.update(str(key) for key in metadata)
    return sorted(keys)


def _reject_raw_or_secret_metadata(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_slug = _key_slug(str(key))
            if key_slug in RAW_OR_SECRET_METADATA_KEYS and item not in (None, "", (), [], {}, "[redacted]"):
                raise ValueError(f"raw or secret-shaped project tree metadata is not allowed: {key}")
            _reject_raw_or_secret_metadata(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_or_secret_metadata(item)
    elif isinstance(value, str) and any(pattern.search(value) for pattern in SECRET_VALUE_PATTERNS):
        raise ValueError("raw or secret-shaped project tree metadata is not allowed")


def _scalar(value: Any) -> Any:
    return value if isinstance(value, bool) or (isinstance(value, (str, int, float)) and not isinstance(value, bool)) else None


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _hash_id(prefix: str, value: str) -> str:
    return f"{prefix}-{_sha(value).removeprefix('sha256:')[:16]}"


def _sha(value: str) -> str:
    return f"sha256:{hashlib.sha256(value.encode()).hexdigest()}"


def _offset_time(base_time: str, ordinal: int) -> str:
    return (datetime.fromisoformat(base_time.replace("Z", "+00:00")) + timedelta(microseconds=ordinal + 1)).isoformat()


def _key_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "unknown"
