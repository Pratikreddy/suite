#!/usr/bin/env python3
"""Run a disposable scratch API plus the real UI-origin proxy for Chrome proof."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import socket
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import uvicorn
from psycopg2.extras import execute_values

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agentops.api import write_api_payload
from backend.api_v2 import ApiConfig, create_app
from backend.api_v2.app import build_canonical_route_registry
from backend.api_v2.spa import attach_spa
from backend.api_v2.security import ALLOWED_SCOPES, create_api_token
from backend.collectors.providers import FixtureProvider
from backend.db.connection import connect
from backend.db.ids import palimpsest_id, registry_id, stable_uuid
from backend.db.migrate import apply_migrations
from backend.db.scratch import temporary_scratch_database
from backend.jobs.repository import submit_job
from backend.integrations import ObsidianVaultConfig, PratikrBundleConfig


DOMAIN_SOURCES = (
    "x", "meetings", "media", "finances", "gmail", "communications",
    "switchboard", "apple_notes", "articles", "maps", "charts", "youtube",
    "pratikr_web", "aichats", "repos",
)


def _port() -> int:
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])
    finally:
        listener.close()


def _seed_father(dsn: str) -> None:
    row_registry = registry_id("row_type", "browser_proof", "record")
    connection = connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO suite_data_registry(
                    registry_id, registry_level, child_table, row_type,
                    data_id_column, identity_namespace, privacy_default, description
                ) VALUES (%s, 'row_type', 'browser_proof', 'record', 'record_id',
                          %s, 'internal', 'disposable Chrome proof row')
                """,
                (row_registry, stable_uuid("namespace", "browser_proof", "row")),
            )
            source_registries = {}
            for source in DOMAIN_SOURCES:
                source_id = registry_id("source_lane", "browser_proof", source)
                source_registries[source] = source_id
                cursor.execute(
                    """
                    INSERT INTO suite_data_registry(
                        registry_id, registry_level, child_table, source_lane_id,
                        data_id_column, identity_namespace, privacy_default, description
                    ) VALUES (%s, 'source_lane', 'browser_proof', %s, 'record_id',
                              %s, 'internal', 'disposable Chrome proof source')
                    """,
                    (source_id, source, stable_uuid("namespace", "browser_proof", source)),
                )
            captured = datetime(2026, 7, 10, tzinfo=UTC)
            rows = []
            ordinal = 0
            for source in DOMAIN_SOURCES:
                for item in range(3):
                    stable_id = f"{source}-proof-{item}"
                    title = f"{source.replace('_', ' ').title()} proof {item + 1}"
                    tags = ["production-proof"]
                    metadata = {"projection_status": "accepted", "trust_state": "accepted"}
                    if item == 0:
                        tags.append("signals")
                        metadata["signal"] = "Reviewed browser proof signal"
                        metadata["signal_strength"] = "high"
                    rows.append(
                        (
                            palimpsest_id(row_registry, source_registries[source], stable_id),
                            row_registry,
                            source_registries[source],
                            stable_id,
                            "repository" if source == "repos" else "proof.record",
                            title,
                            f"Safe scratch evidence for the {source} product surface.",
                            source,
                            stable_id,
                            captured + timedelta(seconds=ordinal),
                            captured + timedelta(seconds=ordinal),
                            hashlib.sha256(f"{source}:{item}".encode()).hexdigest(),
                            tags,
                            json.dumps(metadata, sort_keys=True),
                        )
                    )
                    ordinal += 1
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
                    "(%s,%s,%s,%s,%s,%s,%s,'Disposable local browser proof only','active',"
                    "%s,%s,%s,%s,'internal',%s,%s,%s::jsonb)"
                ),
                page_size=100,
            )
        connection.commit()
    finally:
        connection.close()


def _seed_control_rows(dsn: str) -> None:
    connection = connect(dsn)
    try:
        status, _result = write_api_payload(
            connection,
            {
                "logical_key": "browser-proof/task14",
                "idempotency_key": "browser-proof:agentops:0001",
                "entry_type": "task",
                "title": "Production browser proof",
                "content_markdown": "Disposable scratch proof for the completed Suite interface.",
                "instructions_markdown": "Verify every product surface through the UI origin.",
                "decision_markdown": "Use Father-backed product reads.",
                "decision_rationale_markdown": "The architecture contract requires Father reads.",
                "status": "active",
                "owner_id": "task14-system-test",
                "privacy_level": "internal",
                "effective_at": "2026-07-10T00:00:00Z",
                "proofs": [],
                "relationships": [],
                "tags": ["browser-proof"],
                "metadata": {"disposable": True},
            },
        )
        assert status == 201
        for index in range(12):
            _job, created = submit_job(
                connection,
                {
                    "idempotency_key": f"browser:proof:job-{index:04d}",
                    "job_type": "system.noop",
                    "lane": "browser_proof",
                    "lock_scope": f"lane:browser_proof:job:{index:04d}",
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


def _token(dsn: str) -> str:
    connection = connect(dsn)
    try:
        return str(
            create_api_token(
                connection,
                principal_name="task14-browser-owner",
                role="owner",
                scopes=sorted(ALLOWED_SCOPES),
                label="disposable connected Chrome proof",
                expires_at=datetime.now(UTC) + timedelta(hours=2),
            )["token"]
        )
    finally:
        connection.close()


def _write_control(path: Path, payload: dict[str, object]) -> None:
    if path.exists():
        raise RuntimeError("browser control file already exists")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, (json.dumps(payload, sort_keys=True) + "\n").encode())
    finally:
        os.close(descriptor)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-dsn", required=True)
    parser.add_argument("--control-file", required=True, type=Path)
    args = parser.parse_args()
    control = args.control_file.expanduser().resolve()
    if control.parent != Path("/tmp").resolve() or control.suffix != ".json":
        raise RuntimeError("browser control file must be a JSON file directly under /tmp")
    web_port = _port()
    # Chrome cookies do not include the port. Use the localhost host name for
    # disposable proof so a prior 127.0.0.1 Suite session cannot create a
    # false dual-auth failure after a scratch server restart.
    origin = f"http://localhost:{web_port}"
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_args: stop.set())
    signal.signal(signal.SIGINT, lambda *_args: stop.set())

    with temporary_scratch_database(args.admin_dsn) as (database_name, dsn), tempfile.TemporaryDirectory(
        prefix="suite-browser-proof-"
    ) as generated:
        applied = apply_migrations(dsn)["applied_now"]
        _seed_father(dsn)
        _seed_control_rows(dsn)
        token = _token(dsn)
        registry = build_canonical_route_registry()
        document = registry.document("suite-api-v2-1")
        manifest_hash = hashlib.sha256(
            json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        app = create_app(
            ApiConfig(
                connection_factory=lambda: connect(dsn),
                allowed_origins=(origin,),
                read_rate_limit=5000,
                write_rate_limit=500,
                extensions={
                    "obsidian_config": ObsidianVaultConfig(
                        Path(generated) / "obsidian", ()
                    ),
                    "pratikr_bundle_config": PratikrBundleConfig(
                        Path(generated) / "pratikr", ()
                    ),
                    "collector_providers": {
                        "webs": FixtureProvider(
                            [],
                            provider_name="browser_proof_pratikr_events",
                            configuration_key="browser-proof:pratikr-events",
                        )
                    },
                },
            ),
            registry=registry,
        )
        attach_spa(app, ROOT / "frontend" / "app")
        web_socket = socket.socket()
        web_socket.bind(("127.0.0.1", web_port))
        web_server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", lifespan="off", access_log=False)
        )
        web_thread = threading.Thread(
            target=web_server.run,
            kwargs={"sockets": [web_socket]},
            daemon=True,
        )
        web_thread.start()
        deadline = time.monotonic() + 5
        while not web_server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        if not web_server.started:
            raise RuntimeError("browser proof web process did not start")
        try:
            _write_control(
                control,
                {
                    "pid": os.getpid(),
                    "ui_origin": origin,
                    "access_token": token,
                    "scratch_database": database_name,
                    "migration_count": len(applied),
                    "route_count": len(document["routes"]),
                    "manifest_sha256": manifest_hash,
                },
            )
            print(
                json.dumps(
                    {
                        "status": "ready",
                        "ui_origin": origin,
                        "database": "guarded-scratch",
                        "migration_count": len(applied),
                        "route_count": len(document["routes"]),
                        "manifest_sha256": manifest_hash,
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            while not stop.wait(0.25):
                pass
        finally:
            try:
                control.unlink(missing_ok=True)
            finally:
                web_server.should_exit = True
                web_thread.join(timeout=5)
                if web_thread.is_alive():
                    raise RuntimeError("browser proof web process did not stop cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
