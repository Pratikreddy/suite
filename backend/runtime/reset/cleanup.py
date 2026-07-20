"""Exact read-only legacy inventory and post-cleanup verification."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from .inventory import directory_evidence, file_evidence
from .util import sha256_json


@dataclass(frozen=True)
class CleanupRule:
    rule_id: str
    relative_path: str
    phase: str
    reason: str
    prerequisite: str = ""


DELETE_RULES: tuple[CleanupRule, ...] = (
    CleanupRule(
        "agentops-folder",
        "agent-ops",
        "after-agentops-rehome",
        "Agent Ops durable truth is PostgreSQL; a permanent Agent Ops folder is forbidden.",
        "canonical rows are seeded, Task17 proof/final is complete, and media receipts are verified",
    ),
    CleanupRule(
        "legacy-switchboard-file-ledger",
        "data/children/switchboard/source",
        "after-agentops-rehome",
        "File-based task ledgers and projections are replaced by PostgreSQL Agent Ops and Switchboard truth.",
        "canonical Agent Ops rows and live Switchboard schema are verified",
    ),
    CleanupRule("data-archive", "data/archive", "after-reset", "Archived duplicate data is forbidden."),
    CleanupRule("documentation-archive", "documentation/archive", "final-cleanup", "Archived documentation is forbidden."),
    CleanupRule("old-exports", "data/exports", "after-reset", "Historical exports are explicitly excluded from this rebuild."),
    CleanupRule("old-ai-chat-files", "data/children/aichats", "after-reset", "Historical AI chat files are explicitly excluded from this rebuild."),
    CleanupRule("old-rag-store", "data/father/rag", "after-reset", "RAG is a rebuildable Father-derived read model."),
    CleanupRule("old-runtime-databases", "runtime/db", "after-reset", "SQLite and superseded runtime stores are forbidden truth."),
    CleanupRule("old-runtime-events", "runtime/events", "after-reset", "Legacy file event logs are replaced by PostgreSQL/Redpanda receipts."),
    CleanupRule("old-runtime-annotation", "runtime/annotation", "after-reset", "File-based annotation and spend ledgers are replaced by PostgreSQL truth."),
    CleanupRule("old-runtime-facets", "runtime/facets", "after-reset", "Legacy generated facet configuration is not durable product truth."),
    CleanupRule("old-runtime-infra", "runtime/infra", "after-reset", "Disabled and superseded infrastructure state is forbidden residue."),
    CleanupRule("old-runtime-locks", "runtime/locks", "after-cutover", "Locks from retired processes must not survive the cutover."),
    CleanupRule("old-runtime-logs", "runtime/logs", "after-final-proof", "Legacy process logs are replaced by final proof and current runtime logs."),
    CleanupRule("old-runtime-metabase", "runtime/metabase", "after-reset", "Retired Metabase state, stale pid files, and plaintext legacy credentials are forbidden."),
    CleanupRule("old-runtime-observability", "runtime/observability", "after-reset", "Prototype JSONL observability files are replaced by current database-backed status."),
    CleanupRule("old-runtime-pids", "runtime/pids", "after-cutover", "PID files for retired services must not survive the cutover."),
    CleanupRule(
        "runtime-test-artifacts",
        "runtime/test-artifacts",
        "after-final-proof",
        "Temporary test databases, logs, and browser state are not product artifacts.",
        "final screenshots and the proof manifest exist under proof/final",
    ),
    CleanupRule("old-runtime-pg-marker", "runtime/.pg-built-at", "after-reset", "The legacy database build marker is obsolete."),
    CleanupRule("old-runtime-claude-proof", "runtime/claude-web-sync-20260624.png", "after-final-proof", "Old ad-hoc proof is replaced by proof/final."),
    CleanupRule("old-runtime-confidence-after", "runtime/confidence-after-search-backfill-20260703.json", "after-reset", "Old generated gate output is not current truth."),
    CleanupRule("old-runtime-confidence-before", "runtime/confidence-before-commit-20260703.json", "after-reset", "Old generated gate output is not current truth."),
    CleanupRule("old-runtime-read-model-marker", "runtime/read-model-mutated-at.json", "after-reset", "The file marker is replaced by current database/cache freshness metadata."),
    CleanupRule("old-runtime-read-api-log", "runtime/read_api.log", "after-cutover", "The retired API log is obsolete."),
    CleanupRule("old-runtime-read-api-restart-log", "runtime/read_api_restart.log", "after-cutover", "The retired API restart log is obsolete."),
    CleanupRule("old-runtime-read-api-restart2-log", "runtime/read_api_restart2.log", "after-cutover", "The retired API restart log is obsolete."),
    CleanupRule("old-runtime-read-api-restart3-log", "runtime/read_api_restart3.log", "after-cutover", "The retired API restart log is obsolete."),
    CleanupRule("old-runtime-db-example", "runtime/suite-db.example.json", "after-reset", "The SQLite-era database configuration example is obsolete."),
    CleanupRule("old-runtime-db-config", "runtime/suite-db.json", "after-reset", "The file-based database selector is replaced by the strict environment contract."),
    CleanupRule("old-runtime-db-sqlite", "runtime/suite-db.sqlite", "after-reset", "Zero-byte SQLite residue is forbidden."),
    CleanupRule("old-runtime-db-dotdb", "runtime/suite.db", "after-reset", "Zero-byte SQLite residue is forbidden."),
    CleanupRule("old-runtime-db-sqlite-short", "runtime/suite.sqlite", "after-reset", "Zero-byte SQLite residue is forbidden."),
    CleanupRule("legacy-backend-config", "backend/config.py", "after-cutover", "The SQLite-era path and multi-port configuration is replaced by backend.runtime.config."),
    CleanupRule("legacy-suite-data-gate", "suite-data-gate.json", "after-reset", "The old file-based gate duplicates PostgreSQL registry and Father truth."),
    CleanupRule("legacy-app-compose", "docker-compose.yml", "after-cutover", "The obsolete app container targets deleted entrypoints and mounts Agent Ops as a folder."),
    CleanupRule("legacy-infra-compose", "docker-compose.infra.yml", "after-infra-cutover", "The root infra file is replaced by the pinned production compose contract."),
    CleanupRule("legacy-dockerfile", "Dockerfile", "after-cutover", "The obsolete image targets the deleted start.sh entrypoint."),
    CleanupRule("legacy-dockerignore", ".dockerignore", "after-cutover", "The obsolete app-image ignore contract references deleted layouts."),
    CleanupRule("legacy-docker-requirements", "runtime/docker", "after-cutover", "The three-package prototype lock is replaced by requirements.lock."),
    CleanupRule("duplicate-father", "backend/father/suite", "after-cutover", "The SQLite-era duplicate Father implementation is obsolete."),
    CleanupRule("legacy-read-api", "backend/api/read_api.py", "after-cutover", "The monolithic unauthenticated API is replaced by API v2."),
    CleanupRule("legacy-ui-server", "backend/api/ui_server.py", "after-cutover", "The separate legacy UI server is replaced by the same-origin web process."),
    CleanupRule("legacy-action-consumer", "backend/sync/action_consumer.py", "after-cutover", "The orchestrator owns the sole broker consumer."),
    CleanupRule("legacy-single-file-ui", "frontend/suite.html", "after-cutover", "The modular frontend is canonical."),
    CleanupRule("legacy-start-script", "start.sh", "after-cutover", "The root suite command is the only runner."),
    CleanupRule("legacy-control-command", "Suite Control.command", "after-cutover", "The root suite command is the only runner."),
    CleanupRule("split-static-server", "backend/runtime/static_server.py", "after-lean-runtime", "FastAPI serves the SPA same-origin."),
    CleanupRule("split-job-service", "backend/runtime/job_service.py", "after-lean-runtime", "The orchestrator owns the job loop."),
    CleanupRule("split-broker-consumer", "backend/runtime/broker_consumer.py", "after-lean-runtime", "The orchestrator owns the sole consumer loop."),
    CleanupRule("split-collector-service", "backend/runtime/collector_service.py", "after-lean-runtime", "Collectors are allowlisted scheduled jobs."),
    CleanupRule("runtime-test-stub", "backend/runtime/testing", "after-lean-runtime", "The real two-process runtime is tested directly."),
)


PROTECTED_PATHS: tuple[str, ...] = (
    ".git",
    "architecture",
    "backend/agentops",
    "backend/api_v2",
    "backend/collectors",
    "backend/db/migrations",
    "backend/jobs",
    "backend/model_gate",
    "backend/projection",
    "backend/runtime/orchestrator.py",
    "frontend/app",
    "proof/final",
    "data/children/media/proof",
    "runtime/secrets",
    "vendor",
)


def _external_protected_paths() -> tuple[Path, ...]:
    configured = tuple(
        Path(value).expanduser().resolve()
        for value in (
            os.environ.get("SUITE_REPOSITORY_ARCHIVE_ROOT", "").strip(),
            os.environ.get("SUITE_LEGACY_REPOSITORY_ROOT", "").strip(),
        )
        if value
    )
    return tuple(dict.fromkeys((
        *configured,
        Path.home() / ".codex/sessions",
        Path.home() / ".codex/archived_sessions",
        Path.home() / ".claude/projects",
    )))


REHOME_RULES: tuple[dict[str, str], ...] = ()


_JUNK_NAMES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".DS_Store"})
_JUNK_SUFFIXES = (".pyc", ".pyo", ".bak", ".old", ".orig", ".tmp", "~")
_JUNK_ROOTS = ("backend", "frontend", "architecture", "tests", "documentation")
_ROOT_JUNK = (".DS_Store", ".pytest_cache")
_PRUNE = frozenset({".git", "node_modules", "dist", "build"})


def _evidence(path: Path, root: Path) -> dict[str, Any]:
    return directory_evidence(path, root) if path.is_dir() and not path.is_symlink() else file_evidence(path, root)


def _junk_candidates(root: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for relative in _ROOT_JUNK:
        candidate = root / relative
        if candidate.exists() or candidate.is_symlink():
            found.append(_evidence(candidate, root))
    for relative_root in _JUNK_ROOTS:
        base = root / relative_root
        if not base.exists():
            continue
        for current, directories, files in os.walk(base, topdown=True, followlinks=False):
            directories[:] = sorted(name for name in directories if name not in _PRUNE)
            current_path = Path(current)
            for name in tuple(directories):
                if name in _JUNK_NAMES:
                    found.append(_evidence(current_path / name, root))
                    directories.remove(name)
            for name in sorted(files):
                if name in _JUNK_NAMES or name.endswith(_JUNK_SUFFIXES):
                    found.append(file_evidence(current_path / name, root, content_hash=False))
    unique = {str(row["path"]): row for row in found}
    return sorted(unique.values(), key=lambda row: str(row["path"]))


def build_cleanup_inventory(root: Path) -> dict[str, Any]:
    canonical_root = root.resolve()
    deletions = [
        {**asdict(rule), "evidence": _evidence(canonical_root / rule.relative_path, canonical_root)}
        for rule in DELETE_RULES
    ]
    protected = [
        {
            "path": relative,
            "location": "repository",
            "preservation": (
                "exists"
                if relative in {".git", "runtime/secrets"}
                else "no_loss"
                if relative in {"data/children/media/proof", "proof/final"}
                else "exact"
            ),
            "evidence": _evidence(canonical_root / relative, canonical_root),
        }
        for relative in PROTECTED_PATHS
    ]
    protected.extend(
        {
            "path": str(path),
            "location": "external-source",
            "preservation": "no_loss",
            "evidence": _evidence(path, canonical_root),
        }
        for path in _external_protected_paths()
    )
    rehomes = []
    for rule in REHOME_RULES:
        rehomes.append(
            {
                **rule,
                "source_evidence": _evidence(canonical_root / rule["source"], canonical_root),
                "target_evidence": _evidence(canonical_root / rule["target"], canonical_root),
            }
        )
    junk = _junk_candidates(canonical_root)
    present_deletions = [row for row in deletions if row["evidence"].get("exists")]
    inventory = {
        "schema_version": "suite-cleanup-inventory-v1",
        "root": str(canonical_root),
        "mode": "read_only",
        "deletion_rules": deletions,
        "required_rehomes": rehomes,
        "protected_paths": protected,
        "junk_candidates": junk,
        "summary": {
            "deletion_rule_count": len(deletions),
            "present_deletion_count": len(present_deletions),
            "present_deletion_bytes": sum(
                int(row["evidence"].get("bytes", 0)) for row in present_deletions
            ),
            "required_rehome_count": len(rehomes),
            "incomplete_rehome_count": sum(
                not bool(row["target_evidence"].get("exists")) for row in rehomes
            ),
            "protected_path_count": len(protected),
            "missing_protected_count": sum(
                not bool(row["evidence"].get("exists")) for row in protected
            ),
            "junk_candidate_count": len(junk),
        },
    }
    inventory["inventory_hash"] = sha256_json(inventory)
    return inventory


def _matching_rehome(before: dict[str, Any], source: str) -> dict[str, Any] | None:
    return next(
        (row for row in before.get("required_rehomes", []) if row.get("source") == source),
        None,
    )


def _matching_protected(before: dict[str, Any], path: str) -> dict[str, Any] | None:
    return next(
        (row for row in before.get("protected_paths", []) if row.get("path") == path),
        None,
    )


def verify_cleanup(root: Path, before: dict[str, Any]) -> dict[str, Any]:
    """Verify absence, rehome equality, and protected-path preservation after cleanup."""

    after = build_cleanup_inventory(root)
    failures: list[dict[str, str]] = []
    for row in after["deletion_rules"]:
        if row["evidence"].get("exists"):
            failures.append({"check": "legacy_absent", "path": row["relative_path"]})
    for row in after["protected_paths"]:
        if not row["evidence"].get("exists"):
            failures.append({"check": "protected_exists", "path": row["path"]})
            continue
        prior = _matching_protected(before, row["path"])
        if not prior:
            failures.append({"check": "protected_baseline_exists", "path": row["path"]})
            continue
        before_evidence = prior.get("evidence", {})
        after_evidence = row["evidence"]
        preservation = str(row.get("preservation", "exists"))
        if preservation == "exact" and before_evidence.get("sha256") != after_evidence.get("sha256"):
            failures.append({"check": "protected_hash_unchanged", "path": row["path"]})
        elif preservation == "no_loss" and (
            int(after_evidence.get("file_count", 1)) < int(before_evidence.get("file_count", 1))
            or int(after_evidence.get("bytes", 0)) < int(before_evidence.get("bytes", 0))
        ):
            failures.append({"check": "protected_no_loss", "path": row["path"]})
    for row in after["required_rehomes"]:
        prior = _matching_rehome(before, row["source"])
        target = row["target_evidence"]
        source_before = prior.get("source_evidence", {}) if prior else {}
        if not target.get("exists"):
            failures.append({"check": "rehome_target_exists", "path": row["target"]})
        elif source_before.get("sha256") and target.get("sha256") != source_before.get("sha256"):
            failures.append({"check": "rehome_hash_matches", "path": row["target"]})
    for row in after["junk_candidates"]:
        failures.append({"check": "junk_absent", "path": str(row["path"])})
    return {
        "schema_version": "suite-cleanup-verification-v1",
        "status": "clean" if not failures else "incomplete",
        "failures": failures,
        "before_inventory_hash": before.get("inventory_hash", ""),
        "after_inventory_hash": after["inventory_hash"],
        "after_summary": after["summary"],
    }
