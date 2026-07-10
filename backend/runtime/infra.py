"""Project-scoped Docker Compose ownership for PostgreSQL, Redis, and Redpanda."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import time
from typing import Any, Mapping

from .config import RuntimeConfig
from .probes import broker_probe, postgres_probe, redis_probe


class InfraError(RuntimeError):
    error_code = "infrastructure_error"


class InfraPortConflict(InfraError):
    error_code = "port_conflict"


SERVICES = ("postgres", "redis", "redpanda")


def _docker_port_conflict(detail: str) -> bool:
    normalized = detail.lower()
    return (
        ("failed to bind port" in normalized or "port is already allocated" in normalized)
        and ("address already in use" in normalized or "port is already allocated" in normalized)
    )


def _can_bind(host: str, port: int) -> bool:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Match the host-port rebinding behavior Docker needs after a clean
        # stop: TIME_WAIT is not an owner, but an actively bound socket that
        # did not opt into sharing must still fail this exclusive preflight.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, int(port)))
    except OSError:
        return False
    finally:
        listener.close()
    return True


def compose_command(config: RuntimeConfig, *arguments: str) -> list[str]:
    docker = shutil.which("docker")
    if not docker:
        raise InfraError("Docker is required but not available on PATH")
    return [
        docker,
        "compose",
        "--project-name",
        config.compose_project,
        "--file",
        str(config.compose_file),
        *arguments,
    ]


def _redact(text: str, config: RuntimeConfig) -> str:
    value = text.replace(config.postgres_password, "[redacted]")
    value = value.replace(config.postgres_dsn, "[postgres-dsn-redacted]")
    return " ".join(value.split())[:2000]


def run_compose(
    config: RuntimeConfig,
    *arguments: str,
    timeout_seconds: int | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    timeout = timeout_seconds or config.start_timeout_seconds
    try:
        result = subprocess.run(
            compose_command(config, *arguments),
            cwd=config.root,
            env=config.child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InfraError(f"Docker Compose command failed to run: {exc}") from exc
    if check and result.returncode != 0:
        detail = result.stderr or result.stdout
        error_type = InfraPortConflict if _docker_port_conflict(detail) else InfraError
        raise error_type(
            f"Docker Compose {' '.join(arguments)} failed: " + _redact(detail, config)
        )
    return result


def validate_compose(config: RuntimeConfig) -> dict[str, Any]:
    if not config.compose_file.is_file():
        raise InfraError(f"runtime Compose file is missing: {config.compose_file}")
    run_compose(config, "config", "--quiet", timeout_seconds=15)
    return {
        "status": "ok",
        "project": config.compose_project,
        "file": str(config.compose_file),
        "services": list(SERVICES),
    }


def compose_ps(config: RuntimeConfig) -> dict[str, dict[str, Any]]:
    result = run_compose(config, "ps", "--all", "--format", "json", check=False, timeout_seconds=15)
    if result.returncode != 0 or not result.stdout.strip():
        return {}
    try:
        payload = json.loads(result.stdout)
        rows = payload if isinstance(payload, list) else [payload]
    except json.JSONDecodeError:
        rows = []
        for line in result.stdout.splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                rows.append(item)
    return {
        str(row.get("Service", "")): dict(row)
        for row in rows
        if isinstance(row, dict) and str(row.get("Service", "")) in SERVICES
    }


def _running(row: Mapping[str, Any] | None) -> bool:
    if not row:
        return False
    state = str(row.get("State", "")).lower()
    return state == "running"


def assert_ports_available(config: RuntimeConfig) -> None:
    current = compose_ps(config)
    ports = {
        "postgres": config.postgres_port,
        "redis": config.redis_port,
        "redpanda": config.broker_port,
    }
    for service, port in ports.items():
        if not _can_bind(config.bind_host, port) and not _running(current.get(service)):
            raise InfraPortConflict(
                f"configured {service} port {config.bind_host}:{port} is already used outside this Compose project"
            )


def infrastructure_status(config: RuntimeConfig) -> dict[str, Any]:
    containers = compose_ps(config)
    postgres_ok, postgres_detail = postgres_probe(config.postgres_dsn)
    redis_ok, redis_detail = redis_probe(config.redis_host, config.redis_port)
    broker_ok, broker_detail = broker_probe(config.broker_bootstrap)
    probes = {
        "postgres": {"ready": postgres_ok, "detail": postgres_detail},
        "redis": {"ready": redis_ok, "detail": redis_detail},
        "redpanda": {"ready": broker_ok, "detail": broker_detail},
    }
    for service in SERVICES:
        probes[service]["container_state"] = str(containers.get(service, {}).get("State", "absent"))
        probes[service]["container_health"] = str(containers.get(service, {}).get("Health", ""))
    return {
        "status": "ready" if all(item["ready"] for item in probes.values()) else "degraded",
        "project": config.compose_project,
        "services": probes,
    }


def wait_for_infrastructure(config: RuntimeConfig) -> dict[str, Any]:
    deadline = time.monotonic() + config.start_timeout_seconds
    last = infrastructure_status(config)
    while time.monotonic() < deadline:
        last = infrastructure_status(config)
        if last["status"] == "ready":
            return last
        time.sleep(0.5)
    raise InfraError(f"infrastructure did not become ready: {last}")


def start_infrastructure(config: RuntimeConfig) -> dict[str, Any]:
    validate_compose(config)
    assert_ports_available(config)
    run_compose(config, "up", "--detach", "--remove-orphans")
    return wait_for_infrastructure(config)


def stop_infrastructure(config: RuntimeConfig) -> dict[str, Any]:
    result = run_compose(
        config,
        "down",
        "--remove-orphans",
        "--timeout",
        str(config.stop_timeout_seconds),
        timeout_seconds=config.stop_timeout_seconds + 30,
        check=False,
    )
    if result.returncode != 0:
        raise InfraError("stopping project-scoped infrastructure failed: " + _redact(result.stderr, config))
    return {"status": "stopped", "project": config.compose_project, "volumes_preserved": True}


def stop_infra_service(config: RuntimeConfig, service: str) -> None:
    if service not in SERVICES:
        raise InfraError(f"unknown infrastructure service: {service}")
    run_compose(config, "stop", "--timeout", str(config.stop_timeout_seconds), service)


def start_infra_service(config: RuntimeConfig, service: str) -> None:
    if service not in SERVICES:
        raise InfraError(f"unknown infrastructure service: {service}")
    run_compose(config, "up", "--detach", service)
