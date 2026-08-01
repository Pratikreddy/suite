#!/usr/bin/env python3
"""Fail-closed authoritative Suite system-test runner."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_MANIFEST = ROOT / "tests" / "system" / "test-manifest.json"
DEFAULT_ARTIFACT = ROOT / "runtime" / "test-artifacts" / "latest"
_SKIP_RE = re.compile(
    r"(?:\b[1-9][0-9]*\s+skipped\b|#\s*SKIP(?:\s|$)|#\s*skipped\s+[1-9][0-9]*\b)",
    re.I,
)
_SECRET_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{12,}|(?:sk|ghp|github_pat|AIza)[-_A-Za-z0-9]{12,})",
    re.I,
)
_PATH_RE = re.compile(r"/(?:Users|home|private|tmp)/[^\s'\"]+")


class GateFailure(RuntimeError):
    pass


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--artifacts", default=str(DEFAULT_ARTIFACT))
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--list", action="store_true")
    return parser.parse_args()


def _load(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "suite-system-test-manifest-v1":
        raise GateFailure("test manifest schema_version is invalid")
    gates = payload.get("gates")
    if not isinstance(gates, list) or not gates:
        raise GateFailure("test manifest has no gates")
    ids = [str(gate.get("id") or "") for gate in gates]
    if len(ids) != len(set(ids)) or any(not value for value in ids):
        raise GateFailure("test manifest gate IDs are empty or duplicated")
    return payload


def _safe_artifact_path(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    allowed = (ROOT / "runtime" / "test-artifacts").resolve()
    if path != allowed and allowed not in path.parents:
        raise GateFailure("artifact path must remain under runtime/test-artifacts")
    return path


def _redact(value: str) -> str:
    value = _SECRET_RE.sub("[REDACTED]", value)
    return _PATH_RE.sub("[LOCAL_PATH]", value)


def _expand(command: list[str], python: str) -> list[str]:
    expanded: list[str] = []
    for raw in command:
        value = raw.replace("{python}", python).replace("{root}", str(ROOT))
        if any(token in value for token in ("*", "?", "[")):
            matches = sorted(glob.glob(str(ROOT / value))) if not Path(value).is_absolute() else sorted(glob.glob(value))
            if not matches:
                raise GateFailure(f"required test pattern matched no files: {value}")
            expanded.extend(matches)
        else:
            expanded.append(value)
    return expanded


def _port(host: str, port: int, name: str) -> None:
    try:
        with socket.create_connection((host, port), timeout=1):
            return
    except OSError as exc:
        raise GateFailure(f"required {name} is unavailable at {host}:{port}") from exc


def _postgres_databases(admin_dsn: str) -> set[str]:
    from backend.db.connection import connect

    connection = connect(admin_dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            current = str(cursor.fetchone()[0]).strip().lower()
            if current == "suite" or current.startswith("suite_task3_scratch_"):
                raise GateFailure(
                    "SUITE_TEST_ADMIN_DSN must target an admin database, never Suite or a scratch database"
                )
            cursor.execute(
                "SELECT datname FROM pg_database WHERE datname LIKE 'suite_task3_scratch_%'"
            )
            return {str(row[0]) for row in cursor.fetchall()}
    finally:
        connection.close()


def _docker_lines(arguments: list[str]) -> set[str]:
    docker = shutil.which("docker")
    if not docker:
        raise GateFailure("docker is required for isolated Redis/Redpanda verification")
    result = subprocess.run(
        [docker, *arguments],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        raise GateFailure("isolated infrastructure inventory failed")
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def _docker_checked(arguments: list[str]) -> None:
    docker = shutil.which("docker")
    if not docker:
        raise GateFailure("docker is required for isolated resource cleanup")
    result = subprocess.run(
        [docker, *arguments],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        raise GateFailure("guarded isolated resource cleanup failed")


def _infra_containers() -> tuple[str, str]:
    from backend.runtime.config import load_runtime_config

    project = load_runtime_config().compose_project
    return f"{project}-redis-1", f"{project}-redpanda-1"


def _residue_snapshot() -> dict[str, set[str]]:
    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]
    redis_container, redpanda_container = _infra_containers()
    redis_keys = _docker_lines(
        ["exec", redis_container, "redis-cli", "--scan"]
    )
    topics_raw = _docker_lines(
        [
            "exec", redpanda_container, "rpk", "topic", "list",
            "--brokers", "127.0.0.1:19092",
        ]
    )
    groups_raw = _docker_lines(
        [
            "exec", redpanda_container, "rpk", "group", "list",
            "--brokers", "127.0.0.1:19092",
        ]
    )
    return {
        "databases": _postgres_databases(admin_dsn),
        "redis_keys": redis_keys,
        "test_topics": {
            line.split()[0] for line in topics_raw if "suite.test." in line
        },
        "test_groups": {
            line.split()[0] for line in groups_raw if "suite-test-" in line
        },
    }


def _cleanup_new_resources(
    before: dict[str, set[str]], after: dict[str, set[str]]
) -> list[str]:
    """Best-effort cleanup is restricted to guarded identities created by this run."""

    from backend.db.scratch import drop_scratch_database

    errors: list[str] = []
    created = {name: sorted(after[name] - before[name]) for name in before}
    redis_container, redpanda_container = _infra_containers()
    for database in created["databases"]:
        try:
            drop_scratch_database(os.environ["SUITE_TEST_ADMIN_DSN"], database)
        except Exception:
            errors.append(f"database:{database}")
    for key in created["redis_keys"]:
        try:
            _docker_checked(
                ["exec", redis_container, "redis-cli", "UNLINK", key]
            )
        except (GateFailure, OSError, subprocess.SubprocessError):
            errors.append("redis-key:[redacted]")
    for topic in created["test_topics"]:
        try:
            _docker_checked(
                [
                    "exec", redpanda_container, "rpk", "topic", "delete",
                    topic, "--brokers", "127.0.0.1:19092",
                ]
            )
        except (GateFailure, OSError, subprocess.SubprocessError):
            errors.append(f"topic:{topic}")
    for group in created["test_groups"]:
        try:
            _docker_checked(
                [
                    "exec", redpanda_container, "rpk", "group", "delete",
                    group, "--brokers", "127.0.0.1:19092",
                ]
            )
        except (GateFailure, OSError, subprocess.SubprocessError):
            errors.append(f"group:{group}")
    return errors


def _prerequisites() -> dict[str, Any]:
    if not os.environ.get("SUITE_TEST_ADMIN_DSN", "").strip():
        raise GateFailure("SUITE_TEST_ADMIN_DSN is required; live Suite data is never a fallback")
    _postgres_databases(os.environ["SUITE_TEST_ADMIN_DSN"])
    _port("127.0.0.1", 6379, "Redis test cache")
    _port("127.0.0.1", 9092, "Redpanda test broker")
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        raise GateFailure("Node and npm are required for the modular frontend gate")
    version = subprocess.run(
        [node, "--version"], text=True, stdout=subprocess.PIPE, check=True, timeout=5
    ).stdout.strip()
    return {
        "python": sys.version.split()[0],
        "node": version,
        "postgres_admin": "configured",
        "redis": "reachable",
        "redpanda": "reachable",
        "clickhouse_probed": False,
        "sqlite_used": False,
        "paid_network_allowed": False,
    }


def _clean_child_environment(artifact: Path) -> dict[str, str]:
    environment = dict(os.environ)
    for name in (
        "OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY", "GOOGLE_API_KEY", "AZURE_OPENAI_API_KEY",
    ):
        environment.pop(name, None)
    environment.update(
        {
            "SUITE_ROOT": str(ROOT),
            "SUITE_TEST_ARTIFACT_DIR": str(artifact),
            "SUITE_TEST_NETWORK": "forbidden",
            "SUITE_TEST_PAID": "forbidden",
            "SUITE_TEST_CLICKHOUSE": "forbidden",
            "SUITE_REPO_CORPUS_ROOT": environment.get(
                "SUITE_REPO_CORPUS_ROOT", "/Users/p/Desktop/twitter-x-repos-all"
            ),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return environment


def _run_gate(gate: dict[str, Any], *, python: str, artifact: Path) -> dict[str, Any]:
    gate_id = str(gate["id"])
    command = _expand(list(gate["command"]), python)
    cwd = (ROOT / str(gate.get("cwd") or ".")).resolve()
    if cwd != ROOT and ROOT not in cwd.parents:
        raise GateFailure(f"gate {gate_id} cwd escapes the repository")
    environment = _clean_child_environment(artifact)
    gate_environment = gate.get("env", {})
    if not isinstance(gate_environment, dict) or any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in gate_environment.items()
    ):
        raise GateFailure(f"gate {gate_id} env must be a string map")
    environment.update(gate_environment)
    started = time.monotonic()
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=int(gate.get("timeout_seconds") or 120),
        check=False,
    )
    duration = round(time.monotonic() - started, 3)
    combined = _redact(f"{result.stdout}\n{result.stderr}")
    log_path = artifact / "gates" / f"{gate_id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(combined, encoding="utf-8")
    status = "passed"
    reason = ""
    if result.returncode != 0:
        status = "failed"
        reason = f"exit code {result.returncode}"
    elif gate.get("required", True) and _SKIP_RE.search(combined):
        status = "failed"
        reason = "required gate reported a skip"
    print(f"[{status.upper():6}] {gate_id} ({duration:.3f}s)", flush=True)
    if status == "failed":
        tail = "\n".join(combined.splitlines()[-35:])
        if tail:
            print(tail, file=sys.stderr, flush=True)
    return {
        "id": gate_id,
        "status": status,
        "reason": reason,
        "returncode": result.returncode,
        "duration_seconds": duration,
        "log": str(log_path.relative_to(ROOT)),
        "required": bool(gate.get("required", True)),
    }


def main() -> int:
    args = _arguments()
    manifest = _load(Path(args.manifest).resolve())
    gates = list(manifest["gates"])
    if args.list:
        for gate in gates:
            print(gate["id"])
        return 0
    selected = set(args.only)
    if selected:
        known = {gate["id"] for gate in gates}
        unknown = selected - known
        if unknown:
            raise GateFailure("unknown gate(s): " + ", ".join(sorted(unknown)))
        gates = [gate for gate in gates if gate["id"] in selected]

    artifact = _safe_artifact_path(args.artifacts)
    if artifact.exists():
        shutil.rmtree(artifact)
    artifact.mkdir(parents=True)
    started_at = datetime.now(UTC)
    prerequisites = _prerequisites()
    before = _residue_snapshot()
    results: list[dict[str, Any]] = []
    # Preserve the virtual-environment launcher. Resolving its symlink would
    # silently select the Homebrew base interpreter without repo dependencies.
    python = str(Path(sys.executable))
    for gate in gates:
        try:
            results.append(_run_gate(gate, python=python, artifact=artifact))
        except subprocess.TimeoutExpired:
            results.append(
                {
                    "id": gate["id"], "status": "failed", "reason": "timeout",
                    "returncode": None, "duration_seconds": gate.get("timeout_seconds"),
                    "required": bool(gate.get("required", True)),
                }
            )
            print(f"[FAILED] {gate['id']} (timeout)", file=sys.stderr, flush=True)
        except (GateFailure, OSError, subprocess.SubprocessError) as exc:
            results.append(
                {
                    "id": gate["id"], "status": "failed",
                    "reason": _redact(str(exc)), "returncode": None,
                    "duration_seconds": None,
                    "required": bool(gate.get("required", True)),
                }
            )
            print(f"[FAILED] {gate['id']} (runner error)", file=sys.stderr, flush=True)
    detected_after = _residue_snapshot()
    detected_residue = {
        name: sorted(detected_after[name] - before[name])
        for name in before
    }
    cleanup_errors = _cleanup_new_resources(before, detected_after)
    final_after = _residue_snapshot()
    remaining_residue = {
        name: sorted(final_after[name] - before[name])
        for name in before
    }
    residue_clean = not any(detected_residue.values()) and not cleanup_errors
    if not residue_clean:
        results.append(
            {
                "id": "cleanup_residue", "status": "failed",
                "reason": "a test created residue; guarded cleanup was attempted",
                "detected": detected_residue,
                "remaining": remaining_residue,
                "cleanup_errors": cleanup_errors,
                "required": True,
            }
        )
    failed = [row for row in results if row["status"] != "passed" and row.get("required", True)]
    payload = {
        "schema_version": "suite-system-test-result-v1",
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "manifest": str(Path(args.manifest).resolve().relative_to(ROOT)),
        "selected_gates": [gate["id"] for gate in gates],
        "prerequisites": prerequisites,
        "results": results,
        "cleanup": {
            "status": "passed" if residue_clean else "failed",
            "detected": detected_residue,
            "remaining": remaining_residue,
            "cleanup_errors": cleanup_errors,
        },
        "status": "passed" if not failed else "failed",
    }
    result_path = artifact / "results.json"
    result_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Suite system tests: {payload['status']} ({len(results)} gates)")
    print(f"Evidence: {result_path.relative_to(ROOT)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (GateFailure, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        raise SystemExit(2)
