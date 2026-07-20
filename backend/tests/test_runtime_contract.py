from __future__ import annotations

import json
import os
import signal
import sys
from pathlib import Path

import pytest

from backend.runtime.config import RuntimeConfigError, load_runtime_config
from backend.runtime.cli import _logs
from backend.runtime.processes import metadata_path, start_process, stop_process
from backend.runtime.probes import atomic_json
from backend.runtime.orchestrator import _annotation_read_namespaces
from backend.runtime.services import build_service_specs


ROOT = Path(__file__).resolve().parents[2]


def test_annotation_completion_targets_current_dynamic_and_v2_viewer_caches() -> None:
    father_id = "95fec2f9-f108-57d4-ba70-bd532b1d0975"
    assert _annotation_read_namespaces(
        {
            "cache_namespace": "annotations",
            "lane": "x",
            "father_ids": [father_id],
        }
    ) == (
        "annotations.dynamic",
        "annotations.versions.v2.x",
        "annotations.estimate.x",
        "wallet.openrouter",
    )


def _env_text(tmp_path: Path, **overrides: str) -> str:
    repository_archive = tmp_path / "repository-archive"
    repository_archive.mkdir(exist_ok=True)
    (repository_archive / "repos").mkdir(exist_ok=True)
    (repository_archive / "SHA256SUMS").touch()
    (repository_archive / "REPOSITORY-MANIFEST.json").write_text("{}", encoding="utf-8")
    values = {
        "SUITE_ENV": "test",
        "SUITE_POSTGRES_DSN": "postgresql://task13:task13-password@127.0.0.1:15441/task13_contract",
        "SUITE_POSTGRES_HOST": "127.0.0.1",
        "SUITE_POSTGRES_PORT": "15441",
        "SUITE_POSTGRES_DB": "task13_contract",
        "SUITE_POSTGRES_USER": "task13",
        "SUITE_POSTGRES_PASSWORD": "task13-password",
        "SUITE_API_ALLOWED_ORIGINS": "http://127.0.0.1:18781",
        "SUITE_WEB_HOST": "127.0.0.1",
        "SUITE_WEB_PORT": "18781",
        "SUITE_COMPOSE_PROJECT": "suite-task13-contract",
        "SUITE_BIND_HOST": "127.0.0.1",
        "SUITE_REDIS_HOST": "127.0.0.1",
        "SUITE_REDIS_PORT": "16382",
        "SUITE_BROKER_HOST": "127.0.0.1",
        "SUITE_BROKER_PORT": "19097",
        "SUITE_BROKER_TOPIC": "suite.test.task13.contract",
        "SUITE_BROKER_GROUP": "suite-test-task13-contract",
        "SUITE_RUNTIME_DIR": str(tmp_path / "runtime"),
        "SUITE_REPOSITORY_ARCHIVE_ROOT": str(repository_archive),
        "SUITE_COLLECTORS_CONFIG": "",
        "SUITE_UI_ROOT": "frontend/app",
    }
    values.update(overrides)
    return "".join(f"{key}={value}\n" for key, value in values.items())


def test_root_command_and_closed_service_manifest_have_no_legacy_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUITE_ROOT", str(ROOT))
    env_file = tmp_path / "runtime.env"
    env_file.write_text(_env_text(tmp_path), encoding="utf-8")
    config = load_runtime_config(env_file)
    specs = build_service_specs(config)
    assert [spec.name for spec in specs] == ["web", "orchestrator"]
    commands = "\n".join(" ".join(spec.argv) for spec in specs).lower()
    assert "backend.api_v2.runtime:create_app_from_env" in commands
    assert "backend.runtime.orchestrator" in commands
    assert config.ui_root == (ROOT / "frontend/app").resolve()
    web = next(spec for spec in specs if spec.name == "web")
    assert web.argv == (
        str(config.python), "-m", "uvicorn", "backend.api_v2.runtime:create_app_from_env",
        "--factory", "--host", "127.0.0.1", "--port", "18781",
        "--workers", "1", "--no-access-log",
    )
    assert web.health_target == "http://127.0.0.1:18781/v2/health/live"
    orchestrator = next(spec for spec in specs if spec.name == "orchestrator")
    assert orchestrator.argv == (str(config.python), "-m", "backend.runtime.orchestrator")
    assert orchestrator.health_target == str(config.heartbeat_dir / "orchestrator.json")
    assert _logs(config, "", 100)["services"] == ["orchestrator", "web"]
    for forbidden in (
        "start.sh",
        "backend/api/read_api.py",
        "backend/api/ui_server.py",
        "backend/sync/action_consumer.py",
        "backend.runtime.static_server",
        "backend.runtime.job_service",
        "backend.runtime.broker_consumer",
        "backend.runtime.collector_service",
        "sqlite",
        "clickhouse",
    ):
        assert forbidden not in commands
    launcher = (ROOT / "suite").read_text(encoding="utf-8")
    assert "/Users/" not in launcher
    assert "start.sh" not in launcher
    assert "runtime/venv/bin/python" in launcher
    assert os.access(ROOT / "suite", os.X_OK)


def test_config_refuses_production_group_in_test_and_mismatched_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUITE_ROOT", str(ROOT))
    group_file = tmp_path / "group.env"
    group_file.write_text(
        _env_text(tmp_path, SUITE_BROKER_GROUP="suite-action-consumer"), encoding="utf-8"
    )
    with pytest.raises(RuntimeConfigError, match="suite-test"):
        load_runtime_config(group_file)
    database_file = tmp_path / "database.env"
    database_file.write_text(
        _env_text(tmp_path, SUITE_POSTGRES_DB="another_database"), encoding="utf-8"
    )
    with pytest.raises(RuntimeConfigError, match="does not exactly match"):
        load_runtime_config(database_file)
    public_api_file = tmp_path / "public-api.env"
    public_api_file.write_text(
        _env_text(tmp_path, SUITE_WEB_HOST="0.0.0.0"), encoding="utf-8"
    )
    with pytest.raises(RuntimeConfigError, match="literal 127.0.0.1"):
        load_runtime_config(public_api_file)


def test_config_requires_repository_archive_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUITE_ROOT", str(ROOT))
    env_file = tmp_path / "missing-repository-archive.env"
    env_file.write_text(
        _env_text(tmp_path, SUITE_REPOSITORY_ARCHIVE_ROOT=""), encoding="utf-8"
    )
    with pytest.raises(RuntimeConfigError, match="SUITE_REPOSITORY_ARCHIVE_ROOT"):
        load_runtime_config(env_file)


def test_private_local_ui_can_append_agentops_without_gaining_destructive_scope() -> None:
    security_source = (ROOT / "backend/api_v2/security.py").read_text(encoding="utf-8")
    anchor = security_source[security_source.index("def ensure_local_ui_principal"):]
    scopes_line = next(line for line in anchor.splitlines() if line.strip().startswith("scopes ="))
    assert 'suite-local-ui-owner-v5' in anchor
    assert '"agentops.write"' in scopes_line
    assert '"destructive"' not in scopes_line


def test_stale_pid_metadata_never_signals_the_unrelated_process(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    log_path = tmp_path / "logs" / "unrelated.log"
    metadata, created = start_process(
        state_dir=state_dir,
        service="unrelated-proof",
        argv=(sys.executable, "-c", "import time; time.sleep(60)"),
        cwd=ROOT,
        environment=os.environ,
        log_path=log_path,
        health_kind="none",
        health_target="",
    )
    assert created is True
    path = metadata_path(state_dir, "unrelated-proof")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["os_start_identity"] = "simulated-reused-pid"
    atomic_json(path, payload)
    try:
        result = stop_process(state_dir, "unrelated-proof", timeout_seconds=1)
        assert result["status"] == "stale_metadata_archived"
        assert result["signalled"] is False
        os.kill(metadata.pid, 0)
    finally:
        try:
            os.killpg(metadata.pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(metadata.pid, 0)
        except ChildProcessError:
            pass
