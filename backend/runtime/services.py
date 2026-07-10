"""Closed production service manifest for the root runtime."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import RuntimeConfig, RuntimeConfigError


@dataclass(frozen=True)
class ServiceSpec:
    name: str
    argv: tuple[str, ...]
    health_kind: str
    health_target: str


def build_service_specs(config: RuntimeConfig) -> tuple[ServiceSpec, ...]:
    python = str(config.python)
    runtime_factory = config.root / "backend/api_v2/runtime.py"
    if not runtime_factory.is_file():
        raise RuntimeConfigError(
            "API v2 runtime factory is not frozen: expected backend.api_v2.runtime:create_app_from_env"
        )
    web_argv = (
        python,
        "-m",
        "uvicorn",
        "backend.api_v2.runtime:create_app_from_env",
        "--factory",
        "--host",
        config.web_host,
        "--port",
        str(config.web_port),
        "--workers",
        "1",
        "--no-access-log",
    )

    if not (config.ui_root / "index.html").is_file():
        raise RuntimeConfigError(f"active UI index is missing: {config.ui_root / 'index.html'}")

    specs = [
        ServiceSpec(
            "web",
            web_argv,
            "http",
            f"http://{config.web_host}:{config.web_port}/v2/health/live",
        ),
        ServiceSpec(
            "orchestrator",
            (python, "-m", "backend.runtime.orchestrator"),
            "heartbeat",
            str(config.heartbeat_dir / "orchestrator.json"),
        ),
    ]
    forbidden = (
        "start.sh",
        "backend/api/read_api.py",
        "backend/api/ui_server.py",
        "backend/sync/action_consumer.py",
        "backend.sync.action_consumer",
        "backend.runtime.static_server",
        "backend.runtime.job_service",
        "backend.runtime.broker_consumer",
        "backend.runtime.collector_service",
        "sqlite",
        "clickhouse",
    )
    rendered = "\n".join(" ".join(spec.argv).lower() for spec in specs)
    violation = next((token for token in forbidden if token.lower() in rendered), "")
    if violation:
        raise RuntimeConfigError(f"closed runtime manifest contains forbidden legacy token: {violation}")
    if [spec.name for spec in specs] != ["web", "orchestrator"]:
        raise RuntimeConfigError("runtime must define exactly web and orchestrator processes")
    return tuple(specs)
