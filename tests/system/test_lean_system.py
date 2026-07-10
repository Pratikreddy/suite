"""Fail-closed proof that the final Suite cutover is small and singular."""

from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
SYSTEM = ROOT / "tests" / "system"

AUTHORITATIVE_PYTHON_ROOTS = (
    "backend/agentops",
    "backend/api_v2",
    "backend/children",
    "backend/collectors",
    "backend/db",
    "backend/integrations",
    "backend/jobs",
    "backend/model_gate",
    "backend/projection",
    "backend/runtime",
    "backend/search",
)
SUPERSEDED_IMPLEMENTATIONS = (
    "Suite Control.command",
    "start.sh",
    "backend/api",
    "backend/sync",
    "backend/father/suite",
    "backend/runtime/broker_consumer.py",
    "backend/runtime/collector_service.py",
    "backend/runtime/job_service.py",
    "backend/runtime/static_server.py",
    "backend/runtime/testing",
    "frontend/suite.html",
)
ALLOWED_ROOT_RUNNERS = {"suite", "suite-test"}
LEGACY_RUNTIME_TOKENS = (
    "backend.api.read_api",
    "backend/api/read_api.py",
    "backend.api.ui_server",
    "backend/api/ui_server.py",
    "backend.sync.action_consumer",
    "backend/sync/action_consumer.py",
    "SUITE_ACTION_LOCK_DIR",
)
LEGACY_SCAN_ROOTS = (*AUTHORITATIVE_PYTHON_ROOTS, "frontend/app/src")
ALLOWED_LEGACY_GUARD_MODULES = {
    "backend/runtime/orchestrator.py",  # rejects a stale old consumer process
    "backend/runtime/reset/cleanup.py",  # guarded deletion candidate inventory
    "backend/runtime/services.py",  # rejects legacy launch commands
}
ALLOWED_FLOCK_MODULES = {
    "backend/agentops/generator.py",  # atomic, rebuildable file generation only
    "backend/runtime/processes.py",  # the one supervisor ownership lock
}


def _artifact_root() -> Path:
    value = os.environ.get(
        "SUITE_TEST_ARTIFACT_DIR",
        str(ROOT / "runtime" / "test-artifacts" / "latest"),
    )
    target = Path(value).expanduser().resolve()
    allowed = (ROOT / "runtime" / "test-artifacts").resolve()
    assert target == allowed or allowed in target.parents
    target.mkdir(parents=True, exist_ok=True)
    return target


def _json(path: Path) -> dict[str, Any]:
    assert path.is_file(), f"required lean-system evidence is missing: {path.name}"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _source_files() -> dict[str, list[Path]]:
    python: set[Path] = set()
    for relative in AUTHORITATIVE_PYTHON_ROOTS:
        root = ROOT / relative
        if not root.is_dir():
            continue
        python.update(
            path
            for path in root.rglob("*.py")
            if "tests" not in path.relative_to(root).parts
            and "__pycache__" not in path.parts
        )
    frontend = ROOT / "frontend" / "app"
    javascript = {
        path
        for path in frontend.rglob("*.js")
        if "tests" not in path.relative_to(frontend).parts
    }
    css = {
        path
        for path in frontend.rglob("*.css")
        if "tests" not in path.relative_to(frontend).parts
    }
    return {
        "python": sorted(python),
        "javascript": sorted(javascript),
        "css": sorted(css),
    }


def _loc(paths: list[Path]) -> dict[str, int]:
    physical = 0
    nonblank = 0
    for path in paths:
        lines = path.read_text(encoding="utf-8").splitlines()
        physical += len(lines)
        nonblank += sum(bool(line.strip()) for line in lines)
    return {"files": len(paths), "physical_lines": physical, "nonblank_lines": nonblank}


def _subsystem_loc() -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for relative in AUTHORITATIVE_PYTHON_ROOTS:
        root = ROOT / relative
        paths = [] if not root.is_dir() else sorted(
            path
            for path in root.rglob("*.py")
            if "tests" not in path.relative_to(root).parts
            and "__pycache__" not in path.parts
        )
        result[relative] = _loc(paths)
    frontend = ROOT / "frontend" / "app"
    frontend_paths = [] if not frontend.is_dir() else sorted(
        path
        for pattern in ("*.js", "*.css")
        for path in frontend.rglob(pattern)
        if "tests" not in path.relative_to(frontend).parts
    )
    result["frontend/app"] = _loc(frontend_paths)
    return result


def _root_runners() -> list[str]:
    candidates: list[str] = []
    for path in ROOT.iterdir():
        if not path.is_file():
            continue
        runner_shape = (
            os.access(path, os.X_OK)
            or path.suffix.lower() in {".sh", ".command"}
            or path.name.lower().startswith(("start", "run"))
        )
        if runner_shape and path.name not in ALLOWED_ROOT_RUNNERS:
            candidates.append(path.name)
    return sorted(candidates)


def _legacy_references() -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    for relative in LEGACY_SCAN_ROOTS:
        root = ROOT / relative
        if not root.exists():
            continue
        paths = [root] if root.is_file() else root.rglob("*")
        for path in paths:
            if not path.is_file() or path.suffix.lower() not in {".py", ".js", ".css"}:
                continue
            text = path.read_text(encoding="utf-8", errors="strict")
            for token in LEGACY_RUNTIME_TOKENS:
                if token in text:
                    findings.append(
                        {"path": path.relative_to(ROOT).as_posix(), "token": token}
                    )
    return sorted(findings, key=lambda row: (row["path"], row["token"]))


def _competing_lock_modules() -> list[str]:
    findings: list[str] = []
    backend = ROOT / "backend"
    for path in backend.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if "/tests/" in f"/{relative}/" or relative in ALLOWED_FLOCK_MODULES:
            continue
        text = path.read_text(encoding="utf-8", errors="strict")
        if "fcntl.flock(" in text:
            findings.append(relative)
    return sorted(findings)


def _superseded_tests() -> list[str]:
    ledger = json.loads((SYSTEM / "legacy-tests.json").read_text(encoding="utf-8"))
    forbidden_patterns = [
        pattern
        for rule in ledger["rules"]
        if rule["classification"] in {"replace", "delete"}
        for pattern in rule["globs"]
    ]
    candidates = [
        path.relative_to(ROOT).as_posix()
        for path in ROOT.glob("backend/**/test_*.py")
    ]
    return sorted(
        path
        for path in candidates
        if any(fnmatch.fnmatch(path, pattern) for pattern in forbidden_patterns)
    )


def test_final_cutover_is_lean_singular_and_measured() -> None:
    artifact_root = _artifact_root()
    manifest = _json(SYSTEM / "test-manifest.json")
    runtime = _json(artifact_root / "runtime-lean.json")
    performance = _json(artifact_root / "performance.json")
    source_files = _source_files()
    code = {language: _loc(paths) for language, paths in source_files.items()}
    code_by_subsystem = _subsystem_loc()
    baseline = _json(SYSTEM / "lean-baseline.json")
    superseded = [path for path in SUPERSEDED_IMPLEMENTATIONS if (ROOT / path).exists()]
    root_runners = _root_runners()
    all_legacy_references = _legacy_references()
    legacy_safety_guards = [
        row for row in all_legacy_references if row["path"] in ALLOWED_LEGACY_GUARD_MODULES
    ]
    legacy_references = [
        row for row in all_legacy_references if row["path"] not in ALLOWED_LEGACY_GUARD_MODULES
    ]
    competing_lock_modules = _competing_lock_modules()
    superseded_tests = _superseded_tests()

    thresholds = manifest["thresholds"]
    measurements = performance.get("measurements", {})
    api_latency = {
        name: {
            "p50_ms": row.get("median_ms"),
            "p95_ms": row.get("p95_ms"),
        }
        for name, row in sorted(measurements.items())
    }
    violations: list[str] = []
    if runtime.get("schema_version") != "suite-runtime-lean-proof-v1":
        violations.append("runtime lean proof schema is invalid")
    expected_processes = int(thresholds["managed_app_process_count_max"])
    if int(runtime.get("managed_app_process_count", -1)) != expected_processes:
        violations.append(f"managed app process count is not exactly {expected_processes}")
    if sorted(runtime.get("managed_services", [])) != ["orchestrator", "web"]:
        violations.append("managed services are not exactly web and orchestrator")
    rss_mb = float(runtime.get("total_app_rss_bytes", -1)) / (1024 * 1024)
    if rss_mb < 0 or rss_mb > float(thresholds["managed_app_rss_mb_max"]):
        violations.append("managed app RSS exceeds the declared limit")
    startup_seconds = float(runtime.get("startup_seconds", -1))
    if startup_seconds < 0 or startup_seconds > float(thresholds["production_startup_seconds_max"]):
        violations.append("cold startup exceeds the declared limit")
    if runtime.get("docker_excluded") is not True:
        violations.append("runtime RSS does not explicitly exclude Docker")
    if runtime.get("competing_processes") not in ([], 0):
        violations.append("competing managed processes were observed")
    if superseded:
        violations.append("superseded implementation paths still exist")
    if root_runners:
        violations.append("competing root runners still exist")
    if legacy_references:
        violations.append("legacy runtime references remain in the closed production path")
    if competing_lock_modules:
        violations.append("competing file-lock runners remain")
    if superseded_tests:
        violations.append("replaced or obsolete test implementations remain")
    if not api_latency:
        violations.append("API p50/p95 measurements are missing")

    payload = {
        "schema_version": "suite-lean-system-proof-v1",
        "status": "passed" if not violations else "failed",
        "code": code,
        "code_by_subsystem": code_by_subsystem,
        "legacy_code_deletion": {
            "baseline_physical_lines": baseline["total_superseded_physical_lines"],
            "remaining_physical_lines": 0 if not superseded else None,
            "net_deleted_physical_lines": baseline["total_superseded_physical_lines"] if not superseded else None,
            "baseline_paths": baseline["superseded_paths"],
        },
        "runtime": {
            "managed_services": runtime.get("managed_services", []),
            "managed_app_process_count": runtime.get("managed_app_process_count"),
            "total_app_rss_mb": round(rss_mb, 3) if rss_mb >= 0 else None,
            "startup_seconds": runtime.get("startup_seconds"),
            "docker_excluded": runtime.get("docker_excluded"),
        },
        "api_latency": api_latency,
        "superseded_implementation_paths": superseded,
        "competing_root_runners": root_runners,
        "legacy_runtime_references": legacy_references,
        "legacy_safety_guards": legacy_safety_guards,
        "competing_lock_modules": competing_lock_modules,
        "superseded_tests": superseded_tests,
        "violations": violations,
    }
    (artifact_root / "lean-system.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    assert violations == [], json.dumps(payload, indent=2, sort_keys=True)
