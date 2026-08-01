"""Build compact current Agent Ops rows in memory for the approved empty reset.

This module never imports the legacy Agent Ops folder and contains no durable
seed data.  The operator supplies the current goal objective, completion
matrix, architecture contract, effective timestamp, and evidence at cutover.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from backend.agentops.repository import write_agentops_entry

from .errors import ResetError
from .util import canonical_bytes, sha256_file


_TASK_HEADING = re.compile(r"(?m)^(\d+)\. \*\*(.+?)\*\*\s*$")
_ALLOWED_STATUS = frozenset(
    {"draft", "active", "completed", "superseded", "cancelled", "blocked"}
)


@dataclass(frozen=True)
class GoalTask:
    number: int
    title: str
    markdown: str


def parse_goal_tasks(objective_markdown: str) -> tuple[GoalTask, ...]:
    marker = "## Complete task list"
    if marker not in objective_markdown:
        raise ResetError("goal objective is missing the Complete task list")
    section = objective_markdown.split(marker, 1)[1]
    section = section.split("## Current before proof", 1)[0]
    matches = list(_TASK_HEADING.finditer(section))
    tasks: list[GoalTask] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(section)
        number = int(match.group(1))
        title = match.group(2).strip()
        body = section[start:end].strip()
        tasks.append(
            GoalTask(
                number=number,
                title=title,
                markdown=f"## {number}. {title}\n\n{body}".strip(),
            )
        )
    if [task.number for task in tasks] != list(range(1, 19)):
        raise ResetError("goal objective must contain the exact ordered tasks 1 through 18")
    return tuple(tasks)


def _object(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ResetError(f"{label} is missing or invalid: {path}") from exc
    if not isinstance(payload, dict):
        raise ResetError(f"{label} must be a JSON object")
    return payload


def _key(prefix: str, payload: Mapping[str, Any]) -> str:
    digest = hashlib.sha256(canonical_bytes(payload)).hexdigest()[:32]
    return f"reset-seed:{prefix}:{digest}"


def _architecture_decision(contract: Mapping[str, Any]) -> str:
    flow = contract["data_flow"]["ordered_stages"]
    return "\n".join(
        (
            f"- Flow: {' -> '.join(flow)}.",
            "- PostgreSQL is the exclusive durable runtime truth.",
            "- Mother is `suite_data_registry`; Father is `palimpsest`; Children keep typed source detail.",
            "- Source, consumption, and relationship lanes stay separate.",
            "- Agent Ops is the `agentops` table; generated files are disposable consumption output.",
            "- Whis is an interface/persona over communications, memory, tools, and abilities.",
            "- Redis is derived cache; Redpanda orders work; ClickHouse remains disabled.",
            "- Obsidian and pratikr.com are Father-backed generated consumption lanes.",
        )
    )


def build_current_seed_requests(
    *,
    objective_path: Path,
    completion_matrix_path: Path,
    architecture_contract_path: Path,
    effective_at: str,
    owner_id: str,
    status_by_task: Mapping[int, str] | None = None,
    final_proof_manifest: Path | None = None,
) -> tuple[dict[str, Any], ...]:
    """Return validated write bodies without touching PostgreSQL or creating files."""

    try:
        objective = objective_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ResetError(f"goal objective is missing: {objective_path}") from exc
    tasks = parse_goal_tasks(objective)
    matrix = _object(completion_matrix_path, "completion matrix")
    contract = _object(architecture_contract_path, "architecture contract")
    features = matrix.get("features")
    if matrix.get("feature_count") != 18 or not isinstance(features, list) or len(features) != 18:
        raise ResetError("completion matrix must contain exactly 18 current features")
    if contract.get("status") != "authoritative":
        raise ResetError("architecture contract is not authoritative")
    statuses = dict(status_by_task or {})
    if any(number not in range(1, 19) for number in statuses):
        raise ResetError("task status map contains an unknown task")
    if any(status not in _ALLOWED_STATUS for status in statuses.values()):
        raise ResetError("task status map contains an unsupported status")
    objective_hash = sha256_file(objective_path)
    matrix_hash = sha256_file(completion_matrix_path)
    contract_hash = sha256_file(architecture_contract_path)
    requests: list[dict[str, Any]] = []
    for task, feature in zip(tasks, features, strict=True):
        if not isinstance(feature, dict):
            raise ResetError("completion matrix feature must be an object")
        status = statuses.get(task.number, "active")
        body = {
            "logical_key": f"suite.completion.task-{task.number:02d}",
            "entry_type": "task",
            "title": task.title,
            "content_markdown": task.markdown,
            "status": status,
            "owner_id": owner_id,
            "privacy_level": "internal",
            "effective_at": effective_at,
            "proofs": [],
            "relationships": [
                {
                    "relation_type": "verified_by",
                    "target_type": "completion_feature",
                    "target_id": str(feature.get("id", "")),
                    "label": str(feature.get("name", "")),
                    "metadata": {"automated_gates": feature.get("automated_gates", [])},
                }
            ],
            "tags": ["completion-task", f"task-{task.number:02d}"],
            "metadata": {
                "source": "current_goal_objective",
                "objective_sha256": objective_hash,
                "completion_matrix_sha256": matrix_hash,
                "task_number": task.number,
                "feature_id": feature.get("id"),
                "files_are_source": False,
            },
        }
        body["idempotency_key"] = _key(f"task-{task.number:02d}", body)
        requests.append(body)

    decision_text = _architecture_decision(contract)
    decision = {
        "logical_key": "suite.architecture.current",
        "entry_type": "decision",
        "title": "Current Suite architecture",
        "content_markdown": decision_text,
        "decision_markdown": decision_text,
        "decision_rationale_markdown": (
            "The user made the handwritten design authoritative and explicitly corrected "
            "Agent Ops from a folder to a PostgreSQL table with generated consumption files."
        ),
        "status": "active",
        "owner_id": owner_id,
        "privacy_level": "internal",
        "effective_at": effective_at,
        "proofs": [
            {
                "proof_id": "canonical-map",
                "proof_type": "architecture",
                "label": "Handwritten architecture source",
                "reference": "architecture/source/CANONICAL-MAP.png",
                "sha256": next(
                    row["sha256"]
                    for row in contract["authority"]["design_sources"]
                    if row["id"] == "canonical_map"
                ),
                "metadata": {"authoritative": True},
            }
        ],
        "relationships": [],
        "tags": ["architecture", "current-decision"],
        "metadata": {
            "architecture_contract_sha256": contract_hash,
            "files_are_source": False,
        },
    }
    decision["idempotency_key"] = _key("architecture", decision)
    requests.append(decision)

    approval_text = next(
        (
            line.strip()
            for line in objective.splitlines()
            if "all tasks have been" in line.lower() and "approved" in line.lower()
        ),
        "All 18 completion tasks were approved by the user.",
    )
    approval = {
        "logical_key": "suite.completion.approval",
        "entry_type": "approval",
        "title": "Approval for all completion tasks",
        "content_markdown": approval_text,
        "status": "active",
        "owner_id": owner_id,
        "privacy_level": "internal",
        "effective_at": effective_at,
        "proofs": [],
        "relationships": [],
        "tags": ["approval", "completion"],
        "metadata": {"objective_sha256": objective_hash, "scope": "tasks-01-through-18"},
    }
    approval["idempotency_key"] = _key("approval", approval)
    requests.append(approval)

    proof_rows = [
        {
            "proof_id": "completion-matrix",
            "proof_type": "contract",
            "label": "18-feature completion matrix",
            "reference": "tests/system/completion-matrix.json",
            "sha256": matrix_hash,
            "metadata": {"feature_count": 18},
        }
    ]
    proof_status = "active"
    if final_proof_manifest is not None and final_proof_manifest.is_file():
        proof_rows.append(
            {
                "proof_id": "final-proof-manifest",
                "proof_type": "browser_and_system",
                "label": "Final human and system proof",
                "reference": "proof/final/manifest.json",
                "sha256": sha256_file(final_proof_manifest),
                "metadata": {"registered_to_media_after_reset": True},
            }
        )
        proof_status = "completed"
    evidence = {
        "logical_key": "suite.completion.evidence",
        "entry_type": "proof",
        "title": "Current completion evidence",
        "content_markdown": "\n".join(
            f"- {feature['id']}: {feature['name']}" for feature in features
        ),
        "status": proof_status,
        "owner_id": owner_id,
        "privacy_level": "internal",
        "effective_at": effective_at,
        "proofs": proof_rows,
        "relationships": [],
        "tags": ["proof", "completion-matrix"],
        "metadata": {"completion_matrix_sha256": matrix_hash, "feature_count": 18},
    }
    evidence["idempotency_key"] = _key("evidence", evidence)
    requests.append(evidence)
    return tuple(requests)


def seed_current_agentops(connection: Any, requests: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Write the in-memory current seed through the transactional Agent Ops service."""

    created = 0
    replayed = 0
    entry_ids: list[str] = []
    for body in requests:
        entry, was_created = write_agentops_entry(connection, body)
        created += int(was_created)
        replayed += int(not was_created)
        entry_ids.append(entry.agentops_id)
    return {
        "status": "seeded",
        "row_count": len(entry_ids),
        "created": created,
        "idempotent_replays": replayed,
        "agentops_ids": entry_ids,
        "legacy_folder_imported": False,
        "permanent_seed_file_used": False,
    }
