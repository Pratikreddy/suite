from __future__ import annotations

import hashlib
import fcntl
import json
import os
import signal
import socket
import subprocess
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest

from backend.api_v2.app import build_canonical_route_registry
from backend.api_v2.security import create_api_token
from backend.db.connection import connect
from backend.db.migrate import load_migrations
from backend.jobs.repository import submit_job
from backend.runtime.config import RuntimeConfig, load_runtime_config
from backend.runtime.infra import (
    compose_command,
    run_compose,
    start_infra_service,
    stop_infra_service,
    wait_for_infrastructure,
)
from backend.runtime.processes import inspect_process


ROOT = Path(__file__).resolve().parents[2]
RUN_E2E = os.environ.get("SUITE_RUN_RUNTIME_E2E") == "1"


@dataclass(frozen=True)
class _DisposableRuntime:
    suffix: str
    project: str
    database: str
    web_port: int
    env_file: Path
    config: RuntimeConfig
    setup: dict[str, object]


class _SuiteCommandFailure(AssertionError):
    def __init__(self, command: str, returncode: int, stdout: str, stderr: str) -> None:
        source = stderr.strip() or stdout.strip()
        try:
            parsed = json.loads(source)
        except json.JSONDecodeError:
            parsed = {}
        self.command = command
        self.returncode = returncode
        self.payload = parsed if isinstance(parsed, dict) else {}
        super().__init__(
            f"suite {command} returned {returncode}\nstdout={stdout}\nstderr={stderr}"
        )


@contextmanager
def _port_allocation_lock() -> Iterator[None]:
    """Serialize disposable runtime port selection without creating lock residue."""

    with Path(__file__).open("rb") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


_TEST_PORT_FIRST = 20_000
_TEST_PORT_LAST = 29_999


def _non_ephemeral_ports(count: int) -> list[int]:
    if count < 1 or count > (_TEST_PORT_LAST - _TEST_PORT_FIRST + 1):
        raise ValueError("invalid disposable runtime port count")
    sockets: list[socket.socket] = []
    values: list[int] = []
    span = _TEST_PORT_LAST - _TEST_PORT_FIRST + 1
    start = uuid.uuid4().int % span
    try:
        for offset in range(span):
            candidate = _TEST_PORT_FIRST + ((start + offset) % span)
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.bind(("127.0.0.1", candidate))
            except OSError:
                listener.close()
                continue
            sockets.append(listener)
            values.append(candidate)
            if len(values) == count:
                return values
        raise RuntimeError("no collision-free disposable runtime port set is available")
    finally:
        _release_ports(sockets)


def _release_ports(sockets: list[socket.socket]) -> None:
    while sockets:
        sockets.pop().close()


def _is_bind_collision(exc: AssertionError) -> bool:
    return (
        isinstance(exc, _SuiteCommandFailure)
        and exc.command == "start"
        and exc.returncode == 2
        and exc.payload.get("error_code") == "port_conflict"
    )


def _clean_failed_project(config: RuntimeConfig) -> None:
    result = run_compose(
        config,
        "down",
        "--volumes",
        "--remove-orphans",
        "--timeout",
        "5",
        timeout_seconds=60,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError("failed to clean disposable Compose project after a bind collision")
    docker = [
        ("container", ["ps", "--all", "--quiet"]),
        (
            "network",
            [
                "network",
                "ls",
                "--quiet",
                "--filter",
                f"label=com.docker.compose.project={config.compose_project}",
            ],
        ),
        (
            "volume",
            [
                "volume",
                "ls",
                "--quiet",
                "--filter",
                f"label=com.docker.compose.project={config.compose_project}",
            ],
        ),
    ]
    for kind, arguments in docker:
        if kind == "container":
            remaining = run_compose(
                config, *arguments, timeout_seconds=15, check=False
            )
        else:
            remaining = subprocess.run(
                ["docker", *arguments],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
                check=False,
            )
        if remaining.returncode != 0 or remaining.stdout.strip():
            raise AssertionError(
                f"disposable Compose project still has {kind} resources after bind-collision cleanup"
            )


def _run_suite(env_file: Path, command: str, *, timeout: int = 180, expected=(0,)) -> dict:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("SUITE_")}
    result = subprocess.run(
        [str(ROOT / "suite"), "--env-file", str(env_file), "--json", command],
        cwd=ROOT,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode not in expected:
        raise _SuiteCommandFailure(command, result.returncode, result.stdout, result.stderr)
    source = result.stdout.strip() or result.stderr.strip()
    return json.loads(source)


def _prepare_disposable_runtime(tmp_path: Path, attempt: int) -> _DisposableRuntime:
    postgres_port, redis_port, broker_port, web_port = _non_ephemeral_ports(4)
    suffix = uuid.uuid4().hex[:10]
    project = f"suite-t13-{suffix}"
    database = f"suite_t13_{suffix}"
    password = f"t13-{suffix}-password"
    runtime_dir = tmp_path / f"runtime-{attempt}"
    env_file = tmp_path / f"task13-{attempt}.env"
    repository_archive = tmp_path / "repository-archive"
    repository_archive.mkdir(exist_ok=True)
    (repository_archive / "repos").mkdir(exist_ok=True)
    (repository_archive / "SHA256SUMS").touch()
    (repository_archive / "REPOSITORY-MANIFEST.json").write_text("{}", encoding="utf-8")
    values = {
        "SUITE_ENV": "test",
        "SUITE_POSTGRES_DSN": (
            f"postgresql://suite_t13:{password}@127.0.0.1:{postgres_port}/{database}"
        ),
        "SUITE_POSTGRES_HOST": "127.0.0.1",
        "SUITE_POSTGRES_PORT": str(postgres_port),
        "SUITE_POSTGRES_DB": database,
        "SUITE_POSTGRES_USER": "suite_t13",
        "SUITE_POSTGRES_PASSWORD": password,
        "SUITE_API_ALLOWED_ORIGINS": f"http://127.0.0.1:{web_port}",
        "SUITE_WEB_HOST": "127.0.0.1",
        "SUITE_WEB_PORT": str(web_port),
        "SUITE_COMPOSE_PROJECT": project,
        "SUITE_BIND_HOST": "127.0.0.1",
        "SUITE_REDIS_HOST": "127.0.0.1",
        "SUITE_REDIS_PORT": str(redis_port),
        "SUITE_BROKER_HOST": "127.0.0.1",
        "SUITE_BROKER_PORT": str(broker_port),
        "SUITE_BROKER_TOPIC": f"suite.test.t13.{suffix}",
        "SUITE_BROKER_GROUP": f"suite-test-t13-{suffix}",
        "SUITE_RUNTIME_DIR": str(runtime_dir),
        "SUITE_REPOSITORY_ARCHIVE_ROOT": str(repository_archive),
        "SUITE_STOP_TIMEOUT_SECONDS": "5",
        "SUITE_START_TIMEOUT_SECONDS": "120",
        "SUITE_JOB_POLL_SECONDS": "0.2",
        "SUITE_OUTBOX_POLL_SECONDS": "0.2",
        "SUITE_COLLECTORS_CONFIG": "",
        "SUITE_UI_ROOT": "frontend/app",
    }
    env_file.write_text(
        "".join(f"{key}={value}\n" for key, value in values.items()),
        encoding="utf-8",
    )
    config = load_runtime_config(env_file)
    setup = _run_suite(env_file, "setup", timeout=30)
    assert setup["status"] == "ok"
    assert setup["services"] == ["web", "orchestrator"]
    return _DisposableRuntime(
        suffix=suffix,
        project=project,
        database=database,
        web_port=web_port,
        env_file=env_file,
        config=config,
        setup=setup,
    )


def _start_disposable_runtime(
    tmp_path: Path,
) -> tuple[_DisposableRuntime, dict, float]:
    with _port_allocation_lock():
        for attempt in (1, 2):
            disposable = _prepare_disposable_runtime(tmp_path, attempt)
            startup_started = time.perf_counter()
            try:
                started = _run_suite(disposable.env_file, "start")
            except AssertionError as exc:
                if attempt == 2 or not _is_bind_collision(exc):
                    raise
                _clean_failed_project(disposable.config)
                continue
            return disposable, started, time.perf_counter() - startup_started
    raise AssertionError("disposable runtime exhausted its bounded start attempts")


def _wait(predicate, *, timeout: float = 40, interval: float = 0.25):
    deadline = time.monotonic() + timeout
    value = None
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"condition did not become true; last value={value!r}")


def _request_json(
    url: str,
    *,
    method: str = "GET",
    token: str = "",
    headers: dict[str, str] | None = None,
    body: dict | None = None,
) -> tuple[int, dict, object]:
    request_headers = {"User-Agent": "suite-task13-e2e", "Accept": "application/json"}
    if token:
        request_headers["Authorization"] = f"Bearer {token}"
    request_headers.update(headers or {})
    encoded = None
    if body is not None:
        encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = Request(url, data=encoded, headers=request_headers, method=method)
    try:
        response = urlopen(request, timeout=20)
    except HTTPError as exc:
        response = exc
    with response:
        return int(response.status), json.loads(response.read() or b"{}"), response.headers


def _http_json(url: str, token: str = "", *, headers: dict[str, str] | None = None) -> dict:
    status, payload, _response_headers = _request_json(url, token=token, headers=headers)
    assert status == 200
    return payload


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _artifact_root() -> Path:
    target = Path(
        os.environ.get(
            "SUITE_TEST_ARTIFACT_DIR",
            str(ROOT / "runtime" / "test-artifacts" / "latest"),
        )
    ).expanduser().resolve()
    allowed = (ROOT / "runtime" / "test-artifacts").resolve()
    assert target == allowed or allowed in target.parents
    target.mkdir(parents=True, exist_ok=True)
    return target


def _process_rss_bytes(pids: set[int]) -> int:
    assert pids
    result = subprocess.run(
        ["ps", "-o", "rss=", "-p", ",".join(str(pid) for pid in sorted(pids))],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    values = [int(line.strip()) for line in result.stdout.splitlines() if line.strip()]
    assert len(values) == len(pids), (pids, values)
    return sum(values) * 1024


def _unreachable(url: str) -> bool:
    try:
        urlopen(url, timeout=1).close()
    except (OSError, URLError):
        return True
    return False


def test_setup_preflight_rejects_bound_non_listening_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUITE_ROOT", str(ROOT))
    with _port_allocation_lock():
        ports = _non_ephemeral_ports(4)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", ports[0]))
        monkeypatch.setitem(
            globals(), "_non_ephemeral_ports", lambda count: ports if count == 4 else []
        )
        try:
            with pytest.raises(_SuiteCommandFailure) as caught:
                _prepare_disposable_runtime(tmp_path, 1)
        finally:
            listener.close()
    assert caught.value.command == "setup"
    assert caught.value.payload.get("error_code") == "port_conflict"
    assert "configured postgres port" in str(caught.value.payload.get("error", ""))


def test_disposable_allocator_returns_four_distinct_non_ephemeral_ports() -> None:
    with _port_allocation_lock():
        ports = _non_ephemeral_ports(4)
    assert len(ports) == len(set(ports)) == 4
    assert all(_TEST_PORT_FIRST <= port <= _TEST_PORT_LAST for port in ports)
    assert all(not 49_152 <= port <= 65_535 for port in ports)


def test_first_structured_port_conflict_cleans_and_retries_fresh_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _DisposableRuntime(
        suffix="first",
        project="suite-t13-first",
        database="suite_t13_first",
        web_port=20_001,
        env_file=tmp_path / "first.env",
        config=SimpleNamespace(compose_project="suite-t13-first"),  # type: ignore[arg-type]
        setup={"services": ["web", "orchestrator"]},
    )
    second = _DisposableRuntime(
        suffix="second",
        project="suite-t13-second",
        database="suite_t13_second",
        web_port=20_101,
        env_file=tmp_path / "second.env",
        config=SimpleNamespace(compose_project="suite-t13-second"),  # type: ignore[arg-type]
        setup={"services": ["web", "orchestrator"]},
    )
    prepared: list[int] = []
    starts: list[Path] = []
    compose_calls: list[tuple[str, ...]] = []
    docker_calls: list[tuple[str, ...]] = []

    def fake_prepare(_tmp_path: Path, attempt: int) -> _DisposableRuntime:
        prepared.append(attempt)
        return first if attempt == 1 else second

    def fake_suite(env_file: Path, command: str, **_kwargs) -> dict:
        assert command == "start"
        starts.append(env_file)
        if len(starts) == 1:
            raise _SuiteCommandFailure(
                "start",
                2,
                "",
                json.dumps(
                    {
                        "status": "error",
                        "command": "start",
                        "error_code": "port_conflict",
                        "error": "Docker bind: address already in use",
                    }
                ),
            )
        return {"status": "ready"}

    def fake_compose(_config, *arguments: str, **_kwargs):
        compose_calls.append(tuple(arguments))
        return subprocess.CompletedProcess(arguments, 0, "", "")

    def fake_subprocess(command, **_kwargs):
        docker_calls.append(tuple(command))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setitem(globals(), "_prepare_disposable_runtime", fake_prepare)
    monkeypatch.setitem(globals(), "_run_suite", fake_suite)
    monkeypatch.setitem(globals(), "run_compose", fake_compose)
    monkeypatch.setattr(subprocess, "run", fake_subprocess)

    disposable, started, _elapsed = _start_disposable_runtime(tmp_path)
    assert prepared == [1, 2]
    assert starts == [first.env_file, second.env_file]
    assert disposable is second and started == {"status": "ready"}
    assert first.project != second.project and first.web_port != second.web_port
    assert compose_calls[0][:2] == ("down", "--volumes")
    assert "--remove-orphans" in compose_calls[0]
    assert compose_calls[1] == ("ps", "--all", "--quiet")
    assert any(call[1:3] == ("network", "ls") for call in docker_calls)
    assert any(call[1:3] == ("volume", "ls") for call in docker_calls)
    assert all("suite-t13-first" in " ".join(call) for call in docker_calls)


def test_unrelated_start_failure_is_never_classified_as_bind_collision() -> None:
    unrelated = _SuiteCommandFailure(
        "start",
        2,
        "",
        json.dumps({"error_code": "infrastructure_error", "error": "image pull failed"}),
    )
    wrong_command = _SuiteCommandFailure(
        "setup", 2, "", json.dumps({"error_code": "port_conflict"})
    )
    wrong_exit = _SuiteCommandFailure(
        "start", 3, "", json.dumps({"error_code": "port_conflict"})
    )
    assert not _is_bind_collision(unrelated)
    assert not _is_bind_collision(wrong_command)
    assert not _is_bind_collision(wrong_exit)
    assert not _is_bind_collision(AssertionError("address already in use"))


@pytest.mark.skipif(not RUN_E2E, reason="set SUITE_RUN_RUNTIME_E2E=1 for disposable Docker lifecycle proof")
def test_disposable_persistent_runtime_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUITE_ROOT", str(ROOT))
    expected_migrations = load_migrations()
    expected_migration_rows = [
        (migration.version, migration.filename, migration.checksum)
        for migration in expected_migrations
    ]
    all_pids: set[int] = set()

    try:
        # Docker-assigned ports are not compatible here because Redpanda must
        # advertise its externally reachable port before the container starts.
        # Select four distinct ports below the host ephemeral range while Suite
        # test allocation is serialized. Retry one fresh disposable project only
        # when the CLI returns the structured Docker port-conflict code.
        disposable, started, startup_seconds = _start_disposable_runtime(tmp_path)
        suffix = disposable.suffix
        project = disposable.project
        database = disposable.database
        web_port = disposable.web_port
        env_file = disposable.env_file
        config = disposable.config
        setup = disposable.setup

        assert started["status"] == "ready"
        assert started["migration"]["applied_now"] == [
            migration.filename for migration in expected_migrations
        ]
        assert started["migration"]["current_version"] == expected_migrations[-1].version
        assert started["migration"]["database"] == database
        assert {item["name"] for item in started["services"]} == set(setup["services"])
        pids = {item["name"]: int(item["pid"]) for item in started["services"]}
        assert set(pids) == {"web", "orchestrator"}
        all_pids.update(pids.values())
        assert all(item["cwd"] == str(ROOT) for item in started["services"])
        assert all(item["pid"] == item["pgid"] for item in started["services"])
        connection = connect(config.postgres_dsn)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT version, filename, checksum::text
                    FROM suite_schema_migrations
                    ORDER BY version
                    """
                )
                assert cursor.fetchall() == expected_migration_rows
            connection.rollback()
        finally:
            connection.close()

        repeated = _run_suite(env_file, "start", timeout=60)
        assert repeated["started_now"] == []
        assert {item["name"]: item["pid"] for item in repeated["services"]} == pids
        status = _run_suite(env_file, "status", timeout=30)
        assert status["status"] == "ready"
        assert status["consumer_contract"]["tracked_service_count"] == 1
        assert status["consumer_contract"]["legacy_consumer_launched"] is False

        live = _http_json(f"http://127.0.0.1:{web_port}/v2/health/live")
        assert live["data"]["durable_truth"] == "postgresql.palimpsest"
        assert _http_json(f"http://127.0.0.1:{web_port}/healthz")["service"] == "suite-web"
        with urlopen(f"http://127.0.0.1:{web_port}/", timeout=5) as response:
            assert b"<!doctype html>" in response.read(1024).lower()

        runtime_lean = {
            "schema_version": "suite-runtime-lean-proof-v1",
            "managed_services": sorted(pids),
            "managed_app_process_count": len(pids),
            "total_app_rss_bytes": _process_rss_bytes(set(pids.values())),
            "startup_seconds": round(startup_seconds, 3),
            "docker_excluded": True,
            "competing_processes": [],
        }
        (_artifact_root() / "runtime-lean.json").write_text(
            json.dumps(runtime_lean, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        connection = connect(config.postgres_dsn)
        try:
            token = create_api_token(
                connection,
                principal_name=f"task13-browser-{suffix}",
                role="administrator",
                scopes=("read", "admin", "agentops.write"),
                label="Task 13 disposable same-origin browser proof",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )["token"]
        finally:
            connection.close()
        ui_origin = f"http://127.0.0.1:{web_port}"
        session_status, session_payload, session_headers = _request_json(
            f"{ui_origin}/v2/auth/session",
            method="POST",
            token=token,
            headers={"Origin": ui_origin},
        )
        assert session_status == 201
        assert session_headers.get("Access-Control-Allow-Origin") == ui_origin
        session_cookies = session_headers.get_all("Set-Cookie")
        assert len(session_cookies) == 2
        assert any(cookie.startswith("suite_session_v2=sas_") for cookie in session_cookies)
        assert any(cookie.startswith("suite_csrf=csrf_") for cookie in session_cookies)
        assert all("Secure" in cookie and "SameSite=Strict" in cookie for cookie in session_cookies)
        cookie_header = "; ".join(cookie.split(";", 1)[0] for cookie in session_cookies)
        csrf_token = session_payload["data"]["csrf_token"]
        browser_headers = {"Cookie": cookie_header, "X-CSRF-Token": csrf_token}

        health = _http_json(
            f"{ui_origin}/v2/health/status",
            headers={"Cookie": cookie_header},
        )
        assert health["data"]["database_name"] == database
        manifest = _http_json(
            f"{ui_origin}/v2/manifest",
            headers={"Cookie": cookie_header},
        )["data"]
        canonical_manifest = dict(
            build_canonical_route_registry().document(manifest["server_version"])
        )
        manifest_hash = hashlib.sha256(
            json.dumps(
                manifest,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        canonical_hash = hashlib.sha256(
            json.dumps(
                canonical_manifest,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        if manifest != canonical_manifest:
            live_routes = {row["route_id"]: row for row in manifest["routes"]}
            expected_routes = {
                row["route_id"]: row for row in canonical_manifest["routes"]
            }
            changed_routes = {
                route_id: {
                    "live": live_routes[route_id],
                    "expected": expected_routes[route_id],
                }
                for route_id in sorted(live_routes.keys() & expected_routes.keys())
                if live_routes[route_id] != expected_routes[route_id]
            }
            raise AssertionError(
                json.dumps(
                    {
                        "live_only": sorted(live_routes.keys() - expected_routes.keys()),
                        "expected_only": sorted(expected_routes.keys() - live_routes.keys()),
                        "changed": changed_routes,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                )
            )
        assert manifest_hash == canonical_hash
        assert len(manifest["routes"]) == len(build_canonical_route_registry().routes)

        agentops_key = f"task13/runtime-proxy/{suffix}"
        idempotency_key = f"task13:proxy-write:{suffix}"
        write_status, write_payload, write_headers = _request_json(
            f"{ui_origin}/v2/agentops/entries",
            method="POST",
            headers={
                **browser_headers,
                "Idempotency-Key": idempotency_key,
                "X-Suite-Confirm": "agentops.entries.create",
                "Origin": ui_origin,
            },
            body={
                "logical_key": agentops_key,
                "idempotency_key": idempotency_key,
                "entry_type": "note",
                "title": "Task 13 same-origin protected write",
                "content_markdown": "Disposable lifecycle evidence through the UI-origin proxy.",
                "owner_id": "suite-runtime-test",
                "privacy_level": "private",
                "effective_at": datetime.now(UTC).isoformat(),
                "tags": ["task13", "same-origin-proxy"],
                "metadata": {"disposable": True, "proxy": "ui-origin"},
            },
        )
        assert write_status in {200, 201}, write_payload
        assert write_payload["ok"] is True
        assert write_headers.get("X-Request-ID") == write_payload["request_id"]
        assert write_headers.get("Access-Control-Allow-Origin") == ui_origin

        logout_status, logout_payload, logout_headers = _request_json(
            f"{ui_origin}/v2/auth/logout",
            method="POST",
            headers={**browser_headers, "Origin": ui_origin},
            body={"reason": "task13_proxy_logout_proof"},
        )
        assert logout_status == 200
        assert logout_payload["data"]["status"] == "revoked"
        expired_cookies = logout_headers.get_all("Set-Cookie")
        assert len(expired_cookies) == 2
        assert all("Max-Age=0" in cookie for cookie in expired_cookies)
        denied_status, denied_payload, _ = _request_json(
            f"{ui_origin}/v2/auth/session",
            headers={"Cookie": cookie_header},
        )
        assert denied_status == 401
        assert denied_payload["error"]["code"] == "invalid_session"

        connection = connect(config.postgres_dsn)
        try:
            job, created = submit_job(
                connection,
                {
                    "idempotency_key": f"task13:runtime:e2e:{suffix}",
                    "job_type": "system.noop",
                    "lane": "runtime_test",
                    "payload": {"proof": suffix},
                },
                topic=config.broker_topic,
            )
            assert created is True
            job_id = job["job_id"]
        finally:
            connection.close()

        def job_finished():
            connection = connect(config.postgres_dsn)
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT j.status::text, j.attempt_count,
                               count(DISTINCT e.event_id), count(DISTINCT o.outbox_id),
                               count(DISTINCT i.outbox_id), bool_and(o.state = 'delivered'),
                               count(DISTINCT o.topic)
                        FROM suite_jobs j
                        LEFT JOIN suite_job_events e USING(job_id)
                        LEFT JOIN suite_job_outbox o USING(job_id)
                        LEFT JOIN suite_job_inbox i USING(job_id)
                        WHERE j.job_id = %s GROUP BY j.status, j.attempt_count
                        """,
                        (job_id,),
                    )
                    row = cursor.fetchone()
                connection.rollback()
            finally:
                connection.close()
            expected = ("succeeded", 1, 3, 3, 3, True, 1)
            return row if row == expected else None

        job_row = _wait(job_finished, timeout=30)
        assert job_row == ("succeeded", 1, 3, 3, 3, True, 1)

        extra = subprocess.run(
            [str(config.python), "-m", "backend.runtime.orchestrator"],
            cwd=ROOT,
            env=config.child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=12,
            check=False,
        )
        assert extra.returncode != 0
        assert inspect_process(config.state_dir, "orchestrator").status == "running"

        stop_infra_service(config, "redis")
        degraded = _run_suite(env_file, "status", timeout=30, expected=(3,))
        assert degraded["status"] == "degraded"
        assert degraded["infrastructure"]["services"]["redis"]["ready"] is False
        assert all(item["process"] == "running" for item in degraded["services"])
        start_infra_service(config, "redis")
        assert wait_for_infrastructure(config)["status"] == "ready"

        orchestrator_pid = inspect_process(config.state_dir, "orchestrator").metadata.pid
        stop_infra_service(config, "redpanda")

        def consumer_degraded():
            item = inspect_process(config.state_dir, "orchestrator")
            heartbeat = config.heartbeat_dir / "orchestrator.json"
            try:
                payload = json.loads(heartbeat.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
            broker = payload.get("components", {}).get("broker_consumer", {})
            return (
                item
                if item.status == "running"
                and payload.get("ready") is False
                and broker.get("ready") is False
                else None
            )

        _wait(consumer_degraded, timeout=20)
        start_infra_service(config, "redpanda")
        assert wait_for_infrastructure(config)["status"] == "ready"

        def recovered():
            payload = _run_suite(env_file, "status", timeout=20, expected=(0, 3))
            return payload if payload["status"] == "ready" else None

        recovered_status = _wait(recovered, timeout=40, interval=1)
        recovered_consumer = next(
            item for item in recovered_status["services"] if item["name"] == "orchestrator"
        )
        assert recovered_consumer["pid"] == orchestrator_pid
        assert (
            recovered_consumer["health_detail"]["payload"]["components"]
            ["broker_consumer"]["member_count"]
            == 1
        )

        web = inspect_process(config.state_dir, "web").metadata
        os.kill(web.pid, signal.SIGKILL)
        _wait(lambda: not _pid_alive(web.pid), timeout=5)
        assert _wait(
            lambda: _unreachable(f"http://127.0.0.1:{web_port}/v2/health/live"),
            timeout=5,
        )
        assert _unreachable(f"http://127.0.0.1:{web_port}/healthz")
        restarted_web = _run_suite(env_file, "start", timeout=60)
        assert restarted_web["started_now"] == ["web"]
        new_web = next(item for item in restarted_web["services"] if item["name"] == "web")
        assert int(new_web["pid"]) != web.pid
        all_pids.add(int(new_web["pid"]))
        assert _http_json(f"http://127.0.0.1:{web_port}/v2/health/live")["data"]["status"] == "ok"
        assert _http_json(f"http://127.0.0.1:{web_port}/healthz")["status"] == "ok"

        orchestrator = inspect_process(config.state_dir, "orchestrator").metadata
        os.kill(orchestrator.pid, signal.SIGKILL)
        _wait(lambda: not _pid_alive(orchestrator.pid), timeout=5)
        assert _http_json(f"http://127.0.0.1:{web_port}/v2/health/live")["data"]["status"] == "ok"
        restarted = _run_suite(env_file, "start", timeout=60)
        assert restarted["started_now"] == ["orchestrator"]
        new_orchestrator = next(
            item for item in restarted["services"] if item["name"] == "orchestrator"
        )
        assert new_orchestrator["pid"] != orchestrator.pid
        all_pids.add(int(new_orchestrator["pid"]))

        stopped = _run_suite(env_file, "stop", timeout=90)
        assert stopped["status"] == "stopped"
        assert not list((config.state_dir / "processes").glob("*.json"))
        assert not run_compose(config, "ps", "--all", "--quiet", check=False).stdout.strip()

        persistent = _run_suite(env_file, "start")
        assert persistent["migration"]["applied_now"] == []
        connection = connect(config.postgres_dsn)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT status::text FROM suite_jobs WHERE job_id = %s", (job_id,))
                assert cursor.fetchone()[0] == "succeeded"
                cursor.execute(
                    "SELECT count(*) FROM agentops WHERE logical_key = %s",
                    (agentops_key,),
                )
                assert cursor.fetchone()[0] == 1
                cursor.execute("SELECT count(*) FROM api_session_revocations")
                assert cursor.fetchone()[0] == 1
            connection.rollback()
        finally:
            connection.close()
        all_pids.update(int(item["pid"]) for item in persistent["services"])
        final_stop = _run_suite(env_file, "stop", timeout=90)
        assert final_stop["status"] == "stopped"
        assert not list((config.state_dir / "processes").glob("*.json"))
        assert all(not _pid_alive(pid) for pid in all_pids)
    finally:
        try:
            _run_suite(env_file, "stop", timeout=60, expected=(0, 2))
        except Exception:
            pass
        run_compose(
            config,
            "down",
            "--volumes",
            "--remove-orphans",
            "--timeout",
            "5",
            timeout_seconds=60,
            check=False,
        )
        leftovers = subprocess.run(
            [
                "docker",
                "ps",
                "-a",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--format",
                "{{.Names}}",
            ],
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        ).stdout.strip()
        assert leftovers == ""
