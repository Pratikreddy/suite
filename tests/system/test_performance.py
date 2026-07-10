"""Measured local performance gates against a bound API and synthetic scratch truth."""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import uvicorn
from psycopg2.extras import execute_values

from backend.api_v2 import ApiConfig, create_app
from backend.api_v2.security import create_api_token
from backend.db.connection import connect
from backend.db.ids import palimpsest_id, registry_id, stable_uuid
from backend.db.migrate import apply_migrations, load_migrations
from backend.db.scratch import temporary_scratch_database
from backend.jobs.repository import submit_job


ROOT = Path(__file__).resolve().parents[2]
ADMIN_DSN = os.environ.get("SUITE_TEST_ADMIN_DSN", "")


class BoundApi:
    def __init__(self, dsn: str) -> None:
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.port = int(self.socket.getsockname()[1])
        origin = f"http://127.0.0.1:{self.port}"
        app = create_app(
            ApiConfig(
                connection_factory=lambda: connect(dsn),
                allowed_origins=(origin,),
                read_rate_limit=1000,
                write_rate_limit=100,
            )
        )
        self.server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", lifespan="off", access_log=False)
        )
        self.thread = threading.Thread(
            target=self.server.run,
            kwargs={"sockets": [self.socket]},
            daemon=True,
        )

    def __enter__(self) -> "BoundApi":
        self.thread.start()
        deadline = time.monotonic() + 5
        while not self.server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        if not self.server.started:
            raise RuntimeError("bound performance API did not start")
        return self

    def __exit__(self, *_args: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError("bound performance API did not stop")

    def get(self, path: str, token: str) -> tuple[int, float]:
        started = time.perf_counter_ns()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request("GET", path, headers={"Authorization": f"Bearer {token}"})
            response = connection.getresponse()
            response.read()
            status = int(response.status)
        finally:
            connection.close()
        return status, (time.perf_counter_ns() - started) / 1_000_000


def _seed_father(dsn: str, count: int = 300) -> None:
    row_registry = registry_id("row_type", "system_performance", "record")
    source_registry = registry_id("source_lane", "system_performance", "performance")
    connection = connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO suite_data_registry(
                    registry_id, registry_level, child_table, row_type, data_id_column,
                    identity_namespace, privacy_default, description
                ) VALUES (%s, 'row_type', 'system_performance', 'record', 'record_id',
                          %s, 'internal', 'scratch performance row')
                """,
                (row_registry, stable_uuid("namespace", "system_performance", "row")),
            )
            cursor.execute(
                """
                INSERT INTO suite_data_registry(
                    registry_id, registry_level, child_table, source_lane_id, data_id_column,
                    identity_namespace, privacy_default, description
                ) VALUES (%s, 'source_lane', 'system_performance', 'performance', 'record_id',
                          %s, 'internal', 'scratch performance source')
                """,
                (source_registry, stable_uuid("namespace", "system_performance", "source")),
            )
            captured = datetime(2026, 7, 10, tzinfo=UTC)
            rows = []
            for index in range(count):
                stable_id = f"performance-{index:04d}"
                title = f"Synthetic performance Father row {index:04d}"
                rows.append(
                    (
                        palimpsest_id(row_registry, source_registry, stable_id),
                        row_registry,
                        source_registry,
                        stable_id,
                        title,
                        stable_id,
                        captured + timedelta(seconds=index),
                        captured + timedelta(seconds=index),
                        hashlib.sha256(title.encode()).hexdigest(),
                        ["performance", f"bucket-{index % 10}"],
                    )
                )
            execute_values(
                cursor,
                """
                INSERT INTO palimpsest(
                    palimpsest_id, row_type_registry_id, source_lane_registry_id,
                    type_stable_id, kind, title, summary, body_text, state,
                    source_system, source_record_id, event_at, captured_at,
                    privacy_level, content_hash, tags, metadata
                ) VALUES %s
                """,
                rows,
                template=(
                    "(%s,%s,%s,%s,'performance.record',%s,'Synthetic local load',"
                    "'No external or paid data','active','performance',%s,%s,%s,"
                    "'internal',%s,%s,'{\"projection_status\":\"accepted\"}'::jsonb)"
                ),
                page_size=100,
            )
        connection.commit()
    finally:
        connection.close()


def _seed_jobs(dsn: str, count: int = 100) -> None:
    connection = connect(dsn)
    try:
        for index in range(count):
            _row, created = submit_job(
                connection,
                {
                    "idempotency_key": f"system:performance:job-{index:04d}",
                    "job_type": "system.noop",
                    "lane": "system_performance",
                    "lock_scope": f"lane:system_performance:job:{index:04d}",
                    "payload": {"index": index},
                    "max_attempts": 2,
                    "base_backoff_ms": 10,
                    "max_backoff_ms": 20,
                    "timeout_seconds": 10,
                },
            )
            assert created is True
    finally:
        connection.close()


def _reader_token(dsn: str) -> str:
    connection = connect(dsn)
    try:
        return str(
            create_api_token(
                connection,
                principal_name="system-performance-reader",
                role="reader",
                scopes=["read"],
                label="scratch-bound-performance",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )["token"]
        )
    finally:
        connection.close()


def _measurement(server: BoundApi, path: str, token: str, samples: int = 25) -> dict[str, float | int]:
    for _ in range(3):
        status, _duration = server.get(path, token)
        assert status == 200
    values = []
    for _ in range(samples):
        status, duration = server.get(path, token)
        assert status == 200
        values.append(duration)
    ordered = sorted(values)
    percentile_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "samples": len(values),
        "minimum_ms": round(ordered[0], 3),
        "median_ms": round(ordered[len(ordered) // 2], 3),
        "p95_ms": round(ordered[percentile_index], 3),
        "maximum_ms": round(ordered[-1], 3),
        "mean_ms": round(sum(ordered) / len(ordered), 3),
    }


def _artifact_root() -> Path:
    value = os.environ.get(
        "SUITE_TEST_ARTIFACT_DIR", str(ROOT / "runtime" / "test-artifacts" / "latest")
    )
    target = Path(value).expanduser().resolve()
    allowed = (ROOT / "runtime" / "test-artifacts").resolve()
    assert target == allowed or allowed in target.parents
    target.mkdir(parents=True, exist_ok=True)
    return target


@pytest.mark.performance
def test_bound_api_meets_measured_scratch_performance_thresholds() -> None:
    assert ADMIN_DSN, "SUITE_TEST_ADMIN_DSN is required"
    manifest = json.loads(
        (ROOT / "tests" / "system" / "test-manifest.json").read_text(encoding="utf-8")
    )
    limits = manifest["thresholds"]
    with temporary_scratch_database(ADMIN_DSN) as (_database_name, dsn):
        migration_started = time.perf_counter()
        applied = apply_migrations(dsn)["applied_now"]
        migration_seconds = time.perf_counter() - migration_started
        assert applied == [migration.filename for migration in load_migrations()]
        assert migration_seconds <= float(limits["migration_bootstrap_seconds_max"])
        _seed_father(dsn)
        _seed_jobs(dsn)
        token = _reader_token(dsn)
        with BoundApi(dsn) as server:
            measurements = {
                "api_authenticated_health": _measurement(
                    server, "/v2/health/status", token
                ),
                "father_browse": _measurement(
                    server, "/v2/father/browse?limit=25&source=performance", token
                ),
                "jobs_list": _measurement(
                    server, "/v2/jobs?limit=25&lane=system_performance", token
                ),
            }
        assert measurements["api_authenticated_health"]["p95_ms"] <= float(
            limits["api_authenticated_health_p95_ms_max"]
        )
        assert measurements["father_browse"]["p95_ms"] <= float(
            limits["father_browse_p95_ms_max"]
        )
        assert measurements["jobs_list"]["p95_ms"] <= float(
            limits["jobs_list_p95_ms_max"]
        )
        payload = {
            "schema_version": "suite-performance-proof-v1",
            "database": "guarded-scratch",
            "external_network_used": False,
            "paid_provider_used": False,
            "father_rows": 300,
            "job_rows": 100,
            "migration_bootstrap_seconds": round(migration_seconds, 3),
            "thresholds": limits,
            "measurements": measurements,
            "status": "passed",
        }
        (_artifact_root() / "performance.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
