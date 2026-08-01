"""Strict environment and path contract for the root Suite command."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
from urllib.parse import unquote, urlparse


_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,62}$")
_SERVICE_RE = re.compile(r"^[a-z][a-z0-9-]{1,62}$")
_TOPIC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,199}$")
_GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,199}$")


class RuntimeConfigError(ValueError):
    pass


def repository_root() -> Path:
    module_root = Path(__file__).resolve().parents[2]
    declared = os.environ.get("SUITE_ROOT", "").strip()
    if not declared:
        raise RuntimeConfigError("SUITE_ROOT is missing; invoke the repo-root ./suite executable")
    root = Path(declared).expanduser().resolve()
    if root != module_root:
        raise RuntimeConfigError(
            f"SUITE_ROOT does not match the executing repository ({root} != {module_root})"
        )
    return root


def read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise RuntimeConfigError(
            f"configuration file is missing: {path}; copy .env.example to an explicit private .env"
        )
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise RuntimeConfigError(f"cannot read configuration file: {path}: {exc}") from exc
    for line_number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            raise RuntimeConfigError(f"invalid environment line {line_number}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not _KEY_RE.fullmatch(key):
            raise RuntimeConfigError(f"invalid environment key on line {line_number}: {key!r}")
        if key in values:
            raise RuntimeConfigError(f"duplicate environment key on line {line_number}: {key}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if "\x00" in value or "\n" in value or "\r" in value:
            raise RuntimeConfigError(f"environment value for {key} contains a forbidden control byte")
        values[key] = value
    return values


def _required(values: Mapping[str, str], name: str) -> str:
    value = str(values.get(name, "")).strip()
    if not value:
        raise RuntimeConfigError(f"{name} is required and cannot be blank")
    return value


def _integer(
    values: Mapping[str, str],
    name: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    raw = str(values.get(name, default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeConfigError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise RuntimeConfigError(f"{name} must be between {minimum} and {maximum}")
    return value


def _seconds(
    values: Mapping[str, str],
    name: str,
    *,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    raw = str(values.get(name, default)).strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeConfigError(f"{name} must be a number") from exc
    if not minimum <= value <= maximum:
        raise RuntimeConfigError(f"{name} must be between {minimum} and {maximum}")
    return value


def _path(root: Path, value: str, *, name: str) -> Path:
    candidate = Path(value).expanduser()
    resolved = (root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    if resolved == Path("/"):
        raise RuntimeConfigError(f"{name} cannot be the filesystem root")
    return resolved


def _postgres_uri(dsn: str) -> tuple[str, int, str, str, str]:
    parsed = urlparse(dsn)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise RuntimeConfigError("SUITE_POSTGRES_DSN must be an explicit postgres:// URI")
    if not parsed.hostname or not parsed.port or not parsed.username or not parsed.path.strip("/"):
        raise RuntimeConfigError("SUITE_POSTGRES_DSN must include host, port, user, and database")
    if parsed.query or parsed.fragment:
        raise RuntimeConfigError("SUITE_POSTGRES_DSN query/fragment options are not accepted")
    return (
        parsed.hostname,
        int(parsed.port),
        unquote(parsed.path.strip("/")),
        unquote(parsed.username),
        unquote(parsed.password or ""),
    )


@dataclass(frozen=True)
class CollectorConfig:
    name: str
    lane: str
    provider: str
    configuration_key: str
    input_path: Path
    interval_seconds: int
    limit: int
    required_env: tuple[str, ...]


@dataclass(frozen=True)
class RuntimeConfig:
    root: Path
    env_file: Path
    environment: str
    values: Mapping[str, str]
    python: Path
    runtime_dir: Path
    state_dir: Path
    log_dir: Path
    heartbeat_dir: Path
    compose_file: Path
    compose_project: str
    bind_host: str
    postgres_dsn: str
    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    redis_host: str
    redis_port: int
    broker_host: str
    broker_port: int
    broker_topic: str
    broker_group: str
    broker_client_id: str
    api_allowed_origins: tuple[str, ...]
    web_host: str
    web_port: int
    ui_root: Path
    repository_archive_root: Path
    collectors_config: Path | None
    collectors: tuple[CollectorConfig, ...]
    stop_timeout_seconds: int
    start_timeout_seconds: int
    job_poll_seconds: float
    outbox_poll_seconds: float

    @property
    def broker_bootstrap(self) -> str:
        return f"{self.broker_host}:{self.broker_port}"

    def child_environment(self) -> dict[str, str]:
        child = dict(os.environ)
        child.update(self.values)
        child.update(
            {
                "SUITE_ROOT": str(self.root),
                "SUITE_POSTGRES_DSN": self.postgres_dsn,
                "SUITE_DATABASE_URL": self.postgres_dsn,
                "SUITE_RUNTIME_DIR": str(self.runtime_dir),
                "SUITE_STATE_DIR": str(self.state_dir),
                "SUITE_LOG_DIR": str(self.log_dir),
                "SUITE_HEARTBEAT_DIR": str(self.heartbeat_dir),
                "SUITE_BROKER_BOOTSTRAP": self.broker_bootstrap,
                "SUITE_BROKER_TOPIC": self.broker_topic,
                "SUITE_BROKER_GROUP": self.broker_group,
                "SUITE_BROKER_CLIENT_ID": self.broker_client_id,
                "SUITE_UI_ROOT": str(self.ui_root),
                "SUITE_REPOSITORY_ARCHIVE_ROOT": str(self.repository_archive_root),
                "SUITE_RUNTIME_COLLECTORS_JSON": json.dumps(
                    [
                        {
                            **asdict(collector),
                            "input_path": str(collector.input_path),
                            "required_env": list(collector.required_env),
                        }
                        for collector in self.collectors
                    ],
                    separators=(",", ":"),
                    sort_keys=True,
                ),
            }
        )
        return child


def _load_collectors(
    path: Path | None,
    *,
    values: Mapping[str, str],
) -> tuple[CollectorConfig, ...]:
    if path is None:
        return ()
    if not path.is_file():
        raise RuntimeConfigError(f"SUITE_COLLECTORS_CONFIG does not exist: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeConfigError(f"collector configuration is not valid JSON: {path}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != "suite-runtime-collectors-v1":
        raise RuntimeConfigError("collector configuration schema_version is invalid")
    rows = payload.get("collectors")
    if not isinstance(rows, list):
        raise RuntimeConfigError("collector configuration requires a collectors array")
    try:
        from backend.collectors.registry import LANES
    except ImportError as exc:
        raise RuntimeConfigError("collector registry is unavailable") from exc
    result: list[CollectorConfig] = []
    names: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise RuntimeConfigError(f"collector entry {index} must be an object")
        name = str(row.get("name", "")).strip()
        lane = str(row.get("lane", "")).strip()
        provider = str(row.get("provider", "")).strip()
        configuration_key = str(row.get("configuration_key", "")).strip()
        if not _SERVICE_RE.fullmatch(name) or name in names:
            raise RuntimeConfigError(f"collector entry {index} has an invalid/duplicate name")
        if lane not in LANES:
            raise RuntimeConfigError(f"collector {name} has unsupported lane: {lane!r}")
        if not provider or not configuration_key:
            raise RuntimeConfigError(f"collector {name} requires provider and configuration_key")
        input_path = Path(str(row.get("input_path", ""))).expanduser().resolve()
        if not input_path.is_file():
            raise RuntimeConfigError(f"collector {name} input file is missing: {input_path}")
        interval = row.get("interval_seconds", 300)
        limit = row.get("limit", 100)
        if not isinstance(interval, int) or isinstance(interval, bool) or not 5 <= interval <= 86400:
            raise RuntimeConfigError(f"collector {name} interval_seconds must be 5-86400")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
            raise RuntimeConfigError(f"collector {name} limit must be 1-1000")
        required_raw = row.get("required_env", [])
        if not isinstance(required_raw, list):
            raise RuntimeConfigError(f"collector {name} required_env must be an array")
        required_env = tuple(str(item) for item in required_raw)
        for key in required_env:
            if not _KEY_RE.fullmatch(key) or not str(values.get(key, "")).strip():
                raise RuntimeConfigError(f"collector {name} credential/config key is missing: {key}")
        names.add(name)
        result.append(
            CollectorConfig(
                name=name,
                lane=lane,
                provider=provider,
                configuration_key=configuration_key,
                input_path=input_path,
                interval_seconds=interval,
                limit=limit,
                required_env=required_env,
            )
        )
    return tuple(result)


def load_runtime_config(env_file: str | Path | None = None) -> RuntimeConfig:
    root = repository_root()
    selected = Path(env_file).expanduser() if env_file else root / ".env"
    selected = (root / selected).resolve() if not selected.is_absolute() else selected.resolve()
    file_values = read_env_file(selected)
    values = dict(file_values)
    for key, value in os.environ.items():
        if key.startswith("SUITE_"):
            values[key] = value

    retired = tuple(
        key
        for key in ("SUITE_API_HOST", "SUITE_API_PORT", "SUITE_UI_HOST", "SUITE_UI_PORT")
        if str(values.get(key, "")).strip()
    )
    if retired:
        raise RuntimeConfigError(
            "separate API/UI listeners were retired; remove " + ", ".join(retired)
        )

    environment = str(values.get("SUITE_ENV", "production")).strip().lower()
    if environment not in {"production", "test"}:
        raise RuntimeConfigError("SUITE_ENV must be production or test")
    dsn = _required(values, "SUITE_POSTGRES_DSN")
    dsn_host, dsn_port, dsn_db, dsn_user, dsn_password = _postgres_uri(dsn)
    pg_host = _required(values, "SUITE_POSTGRES_HOST")
    pg_port = _integer(values, "SUITE_POSTGRES_PORT", default=5433, minimum=1024, maximum=65535)
    pg_db = _required(values, "SUITE_POSTGRES_DB")
    pg_user = _required(values, "SUITE_POSTGRES_USER")
    pg_password = _required(values, "SUITE_POSTGRES_PASSWORD")
    if pg_db.lower() in {"postgres", "template0", "template1"}:
        raise RuntimeConfigError("Suite refuses to migrate a PostgreSQL maintenance/template database")
    if (dsn_host, dsn_port, dsn_db, dsn_user, dsn_password) != (
        pg_host,
        pg_port,
        pg_db,
        pg_user,
        pg_password,
    ):
        raise RuntimeConfigError("SUITE_POSTGRES_DSN does not exactly match the configured host/port/db/user/password")
    legacy_dsn = str(values.get("SUITE_DATABASE_URL", "")).strip()
    if legacy_dsn and legacy_dsn != dsn:
        raise RuntimeConfigError("conflicting SUITE_DATABASE_URL is set; the runtime accepts one PostgreSQL target")

    origins = tuple(
        item.strip() for item in _required(values, "SUITE_API_ALLOWED_ORIGINS").split(",") if item.strip()
    )
    if not origins or len(set(origins)) != len(origins):
        raise RuntimeConfigError("SUITE_API_ALLOWED_ORIGINS must contain unique exact origins")
    for origin in origins:
        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or origin.endswith("/") or "*" in origin:
            raise RuntimeConfigError(f"invalid exact API origin: {origin!r}")

    compose_project = _required(values, "SUITE_COMPOSE_PROJECT")
    if not _PROJECT_RE.fullmatch(compose_project):
        raise RuntimeConfigError("SUITE_COMPOSE_PROJECT must be 3-63 lowercase safe characters")
    topic = _required(values, "SUITE_BROKER_TOPIC")
    group = _required(values, "SUITE_BROKER_GROUP")
    if not _TOPIC_RE.fullmatch(topic) or not _GROUP_RE.fullmatch(group):
        raise RuntimeConfigError("broker topic/group contains unsupported characters")
    if environment == "production" and group != "suite-action-consumer":
        raise RuntimeConfigError("production must use the one canonical suite-action-consumer group")
    if environment == "test" and (group == "suite-action-consumer" or not group.startswith("suite-test-")):
        raise RuntimeConfigError("test mode requires a unique suite-test-* consumer group")

    runtime_dir = _path(root, str(values.get("SUITE_RUNTIME_DIR", "runtime/production")), name="SUITE_RUNTIME_DIR")
    repository_archive_root = _path(
        root,
        _required(values, "SUITE_REPOSITORY_ARCHIVE_ROOT"),
        name="SUITE_REPOSITORY_ARCHIVE_ROOT",
    )
    required_archive_entries = (
        repository_archive_root / "SHA256SUMS",
        repository_archive_root / "REPOSITORY-MANIFEST.json",
        repository_archive_root / "repos",
    )
    if not repository_archive_root.is_dir() or any(not path.exists() for path in required_archive_entries):
        raise RuntimeConfigError(
            "SUITE_REPOSITORY_ARCHIVE_ROOT must contain SHA256SUMS, "
            "REPOSITORY-MANIFEST.json, and repos/"
        )
    collectors_raw = str(values.get("SUITE_COLLECTORS_CONFIG", "")).strip()
    collectors_path = _path(root, collectors_raw, name="SUITE_COLLECTORS_CONFIG") if collectors_raw else None
    if str(values.get("SUITE_RUNTIME_TEST_STUBS", "")).strip():
        raise RuntimeConfigError("SUITE_RUNTIME_TEST_STUBS was retired with the single web runtime")

    ui_root_raw = str(values.get("SUITE_UI_ROOT", "frontend/app")).strip()
    ui_root = _path(root, ui_root_raw, name="SUITE_UI_ROOT")
    if environment == "production" and ui_root != (root / "frontend/app").resolve():
        raise RuntimeConfigError("production UI root is fixed to frontend/app")

    web_port = _integer(values, "SUITE_WEB_PORT", default=8788, minimum=1024, maximum=65535)
    redis_port = _integer(values, "SUITE_REDIS_PORT", default=6379, minimum=1024, maximum=65535)
    broker_port = _integer(values, "SUITE_BROKER_PORT", default=9092, minimum=1024, maximum=65535)
    ports = (pg_port, web_port, redis_port, broker_port)
    if len(set(ports)) != len(ports):
        raise RuntimeConfigError("PostgreSQL, web, Redis, and broker ports must be distinct")
    web_host = str(values.get("SUITE_WEB_HOST", "127.0.0.1")).strip()
    if web_host != "127.0.0.1":
        raise RuntimeConfigError(
            "SUITE_WEB_HOST must be literal 127.0.0.1; external access needs an explicit trusted proxy"
        )
    web_origin = f"http://{web_host}:{web_port}"
    if web_origin not in origins:
        raise RuntimeConfigError(
            f"SUITE_API_ALLOWED_ORIGINS must include the same-origin web endpoint {web_origin}"
        )

    # Keep the virtual-environment launcher path intact. Resolving its symlink would
    # silently escape the repo-local environment and lose the locked packages.
    python = Path(os.environ.get("SUITE_PYTHON", os.sys.executable)).expanduser()
    if not python.is_absolute():
        python = (root / python).absolute()
    else:
        python = python.absolute()
    compose_file = (root / "backend/runtime/compose.infra.yml").resolve()
    collectors = _load_collectors(collectors_path, values=values)
    return RuntimeConfig(
        root=root,
        env_file=selected,
        environment=environment,
        values=MappingProxyType(values),
        python=python,
        runtime_dir=runtime_dir,
        state_dir=runtime_dir / "state",
        log_dir=runtime_dir / "logs",
        heartbeat_dir=runtime_dir / "heartbeats",
        compose_file=compose_file,
        compose_project=compose_project,
        bind_host=str(values.get("SUITE_BIND_HOST", "127.0.0.1")).strip(),
        postgres_dsn=dsn,
        postgres_host=pg_host,
        postgres_port=pg_port,
        postgres_db=pg_db,
        postgres_user=pg_user,
        postgres_password=pg_password,
        redis_host=_required(values, "SUITE_REDIS_HOST"),
        redis_port=redis_port,
        broker_host=_required(values, "SUITE_BROKER_HOST"),
        broker_port=broker_port,
        broker_topic=topic,
        broker_group=group,
        broker_client_id=f"suite-runtime-{compose_project}",
        api_allowed_origins=origins,
        web_host=web_host,
        web_port=web_port,
        ui_root=ui_root,
        repository_archive_root=repository_archive_root,
        collectors_config=collectors_path,
        collectors=collectors,
        stop_timeout_seconds=_integer(values, "SUITE_STOP_TIMEOUT_SECONDS", default=10, minimum=1, maximum=60),
        start_timeout_seconds=_integer(values, "SUITE_START_TIMEOUT_SECONDS", default=60, minimum=10, maximum=300),
        job_poll_seconds=_seconds(values, "SUITE_JOB_POLL_SECONDS", default=1.0, minimum=0.1, maximum=60),
        outbox_poll_seconds=_seconds(values, "SUITE_OUTBOX_POLL_SECONDS", default=1.0, minimum=0.1, maximum=60),
    )
