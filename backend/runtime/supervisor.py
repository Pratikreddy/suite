"""High-level setup, migration, start, status, and safe stop orchestration."""

from __future__ import annotations

import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.db.migrate import apply_migrations, verify_database

from .config import RuntimeConfig
from .dependencies import verify_host_tools, verify_lock
from .infra import (
    InfraError,
    assert_ports_available,
    compose_ps,
    infrastructure_status,
    start_infrastructure,
    stop_infrastructure,
    validate_compose,
)
from .native_broker import NativeBrokerError, ensure_topic, group_snapshot
from .orchestrator import assert_group_unowned
from .probes import http_probe, read_json
from .processes import (
    ProcessOwnershipError,
    inspect_process,
    metadata_path,
    start_process,
    stop_process,
    supervisor_lock,
)
from .services import ServiceSpec, build_service_specs


class SupervisorError(RuntimeError):
    pass


def _mkdir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)


def setup_runtime(config: RuntimeConfig) -> dict[str, Any]:
    for path in (config.runtime_dir, config.state_dir, config.log_dir, config.heartbeat_dir):
        _mkdir(path)
    tools = verify_host_tools(config)
    dependencies = verify_lock(config)
    compose = validate_compose(config)
    specs = build_service_specs(config)
    assert_ports_available(config)
    return {
        "status": "ok",
        "root": str(config.root),
        "environment": config.environment,
        "runtime_dir": str(config.runtime_dir),
        "tools": tools,
        "dependencies": dependencies,
        "compose": compose,
        "services": [spec.name for spec in specs],
        "collectors": [collector.name for collector in config.collectors],
    }


def migrate_configured_database(config: RuntimeConfig) -> dict[str, Any]:
    result = apply_migrations(config.postgres_dsn)
    if result.get("database") != config.postgres_db:
        raise SupervisorError(
            f"migration target changed unexpectedly: {result.get('database')} != {config.postgres_db}"
        )
    verified = verify_database(config.postgres_dsn)
    return {
        "status": "ok",
        "database": config.postgres_db,
        "applied_now": result["applied_now"],
        "current_version": verified["current_version"],
        "checks": verified["checks"],
    }


def _parse_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None


def service_status(config: RuntimeConfig, spec: ServiceSpec) -> dict[str, Any]:
    inspection = inspect_process(config.state_dir, spec.name)
    payload: dict[str, Any] = {
        "name": spec.name,
        "process": inspection.status,
        "process_reason": inspection.reason,
        "ready": False,
        "health_kind": spec.health_kind,
        "health_target": spec.health_target,
    }
    if inspection.metadata is not None:
        payload.update(
            pid=inspection.metadata.pid,
            pgid=inspection.metadata.pgid,
            cwd=inspection.metadata.cwd,
            command=list(inspection.metadata.argv),
            started_at=inspection.metadata.started_at,
            log_path=inspection.metadata.log_path,
        )
    if inspection.status != "running":
        return payload
    if spec.health_kind == "http":
        ready, detail = http_probe(spec.health_target)
        payload.update(ready=ready, health_detail=detail)
        return payload
    heartbeat = read_json(Path(spec.health_target))
    if heartbeat is None:
        payload["health_detail"] = "heartbeat missing or invalid"
        return payload
    observed = _parse_time(str(heartbeat.get("observed_at", "")))
    age = (datetime.now(UTC) - observed).total_seconds() if observed else 10**9
    same_pid = int(heartbeat.get("pid", -1)) == inspection.metadata.pid
    fresh = age <= 15
    ready = bool(heartbeat.get("ready")) and same_pid and fresh
    payload.update(
        ready=ready,
        health_detail={
            "fresh": fresh,
            "age_seconds": round(age, 3),
            "same_pid": same_pid,
            "payload": heartbeat,
        },
    )
    return payload


def runtime_status(config: RuntimeConfig) -> dict[str, Any]:
    specs = build_service_specs(config)
    services = [service_status(config, spec) for spec in specs]
    infra = infrastructure_status(config)
    any_process = any(item["process"] == "running" for item in services)
    ready = infra["status"] == "ready" and all(item["ready"] for item in services)
    state = "ready" if ready else ("degraded" if any_process or compose_ps(config) else "stopped")
    return {
        "status": state,
        "environment": config.environment,
        "root": str(config.root),
        "database": config.postgres_db,
        "infrastructure": infra,
        "services": services,
        "consumer_contract": {
            "group": config.broker_group,
            "topic": config.broker_topic,
            "tracked_service_count": sum(item["name"] == "orchestrator" for item in services),
            "legacy_consumer_launched": False,
        },
    }


def _wait_services(config: RuntimeConfig, specs: tuple[ServiceSpec, ...]) -> list[dict[str, Any]]:
    deadline = time.monotonic() + config.start_timeout_seconds
    current = [service_status(config, spec) for spec in specs]
    while time.monotonic() < deadline:
        current = [service_status(config, spec) for spec in specs]
        if all(item["ready"] for item in current):
            return current
        dead = [item for item in current if item["process"] in {"dead", "stale"}]
        if dead:
            raise SupervisorError(f"managed service exited or lost ownership during startup: {dead}")
        time.sleep(0.25)
    raise SupervisorError(f"managed services did not become ready: {current}")


def _wait_group_empty(config: RuntimeConfig, timeout_seconds: float = 12.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            snapshot = group_snapshot(
                config.broker_bootstrap,
                config.broker_group,
                client_id=config.broker_client_id + "-supervisor",
            )
        except NativeBrokerError:
            time.sleep(0.25)
            continue
        if not snapshot.members:
            return
        time.sleep(0.25)
    raise SupervisorError(f"consumer group {config.broker_group} did not become empty")


def start_runtime(config: RuntimeConfig) -> dict[str, Any]:
    setup_runtime(config)
    specs = build_service_specs(config)
    by_name = {spec.name: spec for spec in specs}
    ordered = (by_name["orchestrator"], by_name["web"])
    created: list[str] = []
    infra_was_running = bool(compose_ps(config))
    with supervisor_lock(config.state_dir):
        try:
            infra = start_infrastructure(config)
            migration = migrate_configured_database(config)
            topic = ensure_topic(
                config.broker_bootstrap,
                config.broker_topic,
                client_id=config.broker_client_id + "-admin",
                partitions=1,
            )
            consumer_state = inspect_process(config.state_dir, "orchestrator")
            if consumer_state.status != "running":
                _wait_group_empty(config)
                assert_group_unowned(
                    bootstrap=config.broker_bootstrap,
                    group=config.broker_group,
                    client_id=config.broker_client_id + "-consumer",
                    environment=config.environment,
                )
            environment = config.child_environment()
            for spec in ordered:
                existing = inspect_process(config.state_dir, spec.name)
                if existing.status != "running":
                    Path(spec.health_target).unlink(missing_ok=True) if spec.health_kind == "heartbeat" else None
                _metadata, was_created = start_process(
                    state_dir=config.state_dir,
                    service=spec.name,
                    argv=spec.argv,
                    cwd=config.root,
                    environment=environment,
                    log_path=config.log_dir / f"{spec.name}.log",
                    health_kind=spec.health_kind,
                    health_target=spec.health_target,
                )
                if was_created:
                    created.append(spec.name)
            services = _wait_services(config, ordered)
            return {
                "status": "ready",
                "infrastructure": infra,
                "migration": migration,
                "topic": topic,
                "started_now": created,
                "services": services,
            }
        except Exception:
            for service in reversed(created):
                try:
                    stop_process(config.state_dir, service, config.stop_timeout_seconds)
                except Exception:
                    pass
            if not infra_was_running:
                try:
                    stop_infrastructure(config)
                except Exception:
                    pass
            raise


def _known_service_names(config: RuntimeConfig) -> tuple[str, ...]:
    del config
    return ("web", "orchestrator")


def stop_runtime(config: RuntimeConfig) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    with supervisor_lock(config.state_dir):
        names = _known_service_names(config)
        stop_order = ("web", "orchestrator")
        for service in stop_order:
            try:
                results.append(stop_process(config.state_dir, service, config.stop_timeout_seconds))
            except Exception as exc:
                errors.append(f"{service}: {exc}")
                results.append(
                    {
                        "service": service,
                        "status": "stop_error",
                        "error": str(exc),
                        "signalled": False,
                    }
                )
        broker_running, _ = (False, "")
        from .probes import broker_probe

        broker_running, _ = broker_probe(config.broker_bootstrap)
        if broker_running:
            try:
                _wait_group_empty(config)
            except Exception as exc:
                errors.append(f"consumer group: {exc}")
        try:
            infra = stop_infrastructure(config)
        except Exception as exc:
            errors.append(f"infrastructure: {exc}")
            infra = {"status": "stop_error", "error": str(exc)}
    payload = {
        "status": "stopped" if not errors else "partial_failure",
        "services": results,
        "infrastructure": infra,
        "errors": errors,
    }
    if errors:
        raise SupervisorError(f"runtime stop completed with errors: {'; '.join(errors)}")
    return payload


def check_runtime(config: RuntimeConfig) -> dict[str, Any]:
    tools = verify_host_tools(config)
    dependencies = verify_lock(config)
    compose = validate_compose(config)
    specs = build_service_specs(config)
    status = runtime_status(config)
    return {
        "status": status["status"],
        "tools": tools,
        "dependencies": dependencies,
        "compose": compose,
        "service_manifest": [asdict(spec) for spec in specs],
        "runtime": status,
    }
