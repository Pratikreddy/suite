"""Exact runtime dependency and host-tool verification."""

from __future__ import annotations

import importlib.metadata
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import RuntimeConfig


EXPECTED_DISTRIBUTIONS = {
    "annotated-doc": "0.0.4",
    "annotated-types": "0.7.0",
    "anyio": "4.13.0",
    "certifi": "2026.5.20",
    "click": "8.4.1",
    "confluent-kafka": "2.15.0",
    "fastapi": "0.137.1",
    "h11": "0.16.0",
    "httpcore": "1.0.9",
    "httpx": "0.28.1",
    "idna": "3.18",
    "jsonpath-python": "1.1.6",
    "openrouter": "0.10.8",
    "psycopg2-binary": "2.9.12",
    "pydantic": "2.13.4",
    "pydantic_core": "2.46.4",
    "starlette": "1.2.1",
    "typing-inspection": "0.4.2",
    "typing_extensions": "4.15.0",
    "uvicorn": "0.48.0",
}


class DependencyError(RuntimeError):
    pass


def _command_version(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DependencyError(f"cannot run {' '.join(command)}: {exc}") from exc
    if result.returncode != 0:
        raise DependencyError(f"{' '.join(command)} failed: {' '.join(result.stdout.split())[:500]}")
    return result.stdout.strip()


def verify_lock(config: RuntimeConfig) -> dict[str, Any]:
    lock = config.root / "requirements.lock"
    if not lock.is_file():
        raise DependencyError(f"root production lock is missing: {lock}")
    pinned: dict[str, str] = {}
    for raw in lock.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            raise DependencyError(f"unpinned production dependency: {line}")
        name, version = line.split("==", 1)
        pinned[name] = version
    if pinned != EXPECTED_DISTRIBUTIONS:
        raise DependencyError("requirements.lock does not exactly match the runtime dependency contract")
    mismatches: list[str] = []
    for name, expected in EXPECTED_DISTRIBUTIONS.items():
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            actual = "missing"
        if actual != expected:
            mismatches.append(f"{name} expected {expected}, found {actual}")
    if mismatches:
        raise DependencyError(
            "Python dependency lock mismatch: "
            + "; ".join(mismatches)
            + ". Install with: ./suite setup --install-dependencies"
        )
    return {"status": "ok", "lock": str(lock), "packages": len(pinned)}


def verify_host_tools(config: RuntimeConfig) -> dict[str, Any]:
    if sys.version_info < (3, 11):
        raise DependencyError("Suite requires Python 3.11 or newer")
    docker = shutil.which("docker")
    if not docker:
        raise DependencyError("Docker is required but was not found on PATH")
    docker_version = _command_version([docker, "--version"])
    compose_version = _command_version([docker, "compose", "version"])
    node = shutil.which("node")
    if not node:
        raise DependencyError("Node 22.16+ is required for the modular UI tests")
    node_version = _command_version([node, "--version"])
    match = re.fullmatch(r"v?(\d+)[.](\d+)[.](\d+)", node_version)
    if not match or tuple(int(value) for value in match.groups()) < (22, 16, 0):
        raise DependencyError(f"Node 22.16+ is required; found {node_version}")
    compose_text = config.compose_file.read_text(encoding="utf-8")
    images = re.findall(r"(?m)^\s*image:\s*(\S+)\s*$", compose_text)
    if len(images) != 3:
        raise DependencyError("runtime Compose must define exactly three pinned images")
    for image in images:
        if not re.fullmatch(r"[^:@\s]+(?:/[^:@\s]+)*:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}", image):
            raise DependencyError(f"Compose image is not exact tag+digest pinned: {image}")
    return {
        "status": "ok",
        "python": sys.version.split()[0],
        "docker": docker_version,
        "compose": compose_version,
        "node": node_version,
        "immutable_images": images,
    }


def install_dependencies(config: RuntimeConfig) -> None:
    result = subprocess.run(
        [str(config.python), "-m", "pip", "install", "--requirement", str(config.root / "requirements.lock")],
        cwd=config.root,
        check=False,
    )
    if result.returncode != 0:
        raise DependencyError("installing repo-local production dependencies failed")
