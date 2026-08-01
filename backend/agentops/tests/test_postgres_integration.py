from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend.agentops.api import build_api_payload, write_api_payload
from backend.agentops.postgres import read_agentops_snapshot
from backend.db.connection import connect
from backend.db.migrate import apply_migrations, verify_database
from backend.db.scratch import temporary_scratch_database
from backend.runtime.reset.agentops_seed import (
    build_current_seed_requests,
    seed_current_agentops,
)


pytestmark = pytest.mark.skipif(
    not os.environ.get("SUITE_TEST_ADMIN_DSN"),
    reason="SUITE_TEST_ADMIN_DSN is required for PostgreSQL Agent Ops integration tests",
)


def write_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "logical_key": "suite.agentops.table-first",
        "idempotency_key": "integration-write-0001",
        "entry_type": "instruction",
        "title": "Agent Ops is table-first",
        "content_markdown": "PostgreSQL stores the complete durable Agent Ops record.",
        "instructions_markdown": "Generate disposable files only from the Agent Ops table.",
        "status": "active",
        "owner_id": "suite-manager",
        "privacy_level": "internal",
        "effective_at": "2026-07-10T00:00:00Z",
        "proofs": [
            {
                "proof_id": "architecture-diagram",
                "proof_type": "media",
                "label": "Hand-drawn architecture",
                "reference": "media:architecture-diagram",
                "metadata": {"source": "operator"},
            }
        ],
        "relationships": [
            {
                "relation_type": "governs",
                "target_type": "component",
                "target_id": "agentops-consumption-layer",
                "metadata": {"projection": "shared-relationship-layer"},
            }
        ],
        "tags": ["architecture", "agentops"],
        "metadata": {"approved": True, "files_are_source": False},
    }
    body.update(overrides)
    return body


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        item.relative_to(root).as_posix(): item.read_bytes()
        for item in sorted(root.rglob("*"))
        if item.is_file()
    }


def test_agentops_api_cli_and_generator_end_to_end(tmp_path: Path) -> None:
    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]
    with temporary_scratch_database(admin_dsn) as (_, dsn):
        applied = apply_migrations(dsn)
        assert applied["current_version"] >= 2
        assert verify_database(dsn)["status"] == "ok"

        connection = connect(dsn)
        try:
            status, created = write_api_payload(connection, write_body())
            assert status == 201
            assert created["created"] is True
            first = created["entry"]

            status, replay = write_api_payload(connection, write_body())
            assert status == 200
            assert replay["idempotent_replay"] is True
            assert replay["entry"]["agentops_id"] == first["agentops_id"]

            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM agentops")
                assert cursor.fetchone()[0] == 1
                cursor.execute("SELECT count(*) FROM palimpsest WHERE source_system = 'agentops'")
                assert cursor.fetchone()[0] == 1
            connection.rollback()

            status, missing_predecessor = write_api_payload(
                connection,
                write_body(idempotency_key="integration-write-0002", title="Version two"),
            )
            assert status == 409
            assert "expected_previous_agentops_id" in missing_predecessor["detail"]

            second_body = write_body(
                idempotency_key="integration-write-0002",
                title="Version two",
                content_markdown="The table remains truth after a versioned correction.",
                instructions_markdown="Rebuild every consumption artifact after this row commits.",
                effective_at="2026-07-10T01:00:00+00:00",
                expected_previous_agentops_id=first["agentops_id"],
            )
            status, second = write_api_payload(connection, second_body)
            assert status == 201
            assert second["entry"]["version"] == 2
            assert second["entry"]["supersedes_agentops_id"] == first["agentops_id"]

            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT state::text FROM palimpsest WHERE palimpsest_id = %s",
                    (first["palimpsest_id"],),
                )
                assert cursor.fetchone()[0] == "superseded"
                cursor.execute(
                    "SELECT state::text FROM palimpsest WHERE palimpsest_id = %s",
                    (second["entry"]["palimpsest_id"],),
                )
                assert cursor.fetchone()[0] == "active"
                connection.rollback()

            snapshot = read_agentops_snapshot(connection)
            assert len(snapshot) == 1
            assert snapshot[0].version == 2
            assert snapshot[0].content_markdown == second_body["content_markdown"]

            output_root = tmp_path / "api-build"
            status, first_build = build_api_payload(
                connection,
                {},
                configured_output_root=output_root,
            )
            assert status == 200
            first_files = tree_bytes(output_root)
            assert first_files
            release = Path(first_build["release_path"])
            manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
            assert manifest["durable_source"] == "postgresql.agentops"
            assert manifest["generated_files_are_source"] is False
            generated_json = json.loads((release / "agent-ops.json").read_text(encoding="utf-8"))
            assert generated_json["entries"][0]["version"] == 2
            assert generated_json["entries"][0]["proofs"][0]["metadata"]["source"] == "operator"

            shutil.rmtree(output_root)
            status, rebuilt = build_api_payload(
                connection,
                {},
                configured_output_root=output_root,
            )
            assert status == 200
            assert rebuilt["release_id"] == first_build["release_id"]
            assert tree_bytes(output_root) == first_files

            dry_root = tmp_path / "dry-run-never-created"
            status, dry_run = build_api_payload(
                connection,
                {"dry_run": True},
                configured_output_root=dry_root,
            )
            assert status == 200
            assert dry_run["dry_run"] is True
            assert not dry_root.exists()

            with connection.cursor() as cursor:
                with pytest.raises(Exception, match="append-only"):
                    cursor.execute(
                        "UPDATE agentops SET title = 'illegal mutation' WHERE agentops_id = %s",
                        (second["entry"]["agentops_id"],),
                    )
            connection.rollback()
        finally:
            connection.close()

        cli_body = write_body(
            logical_key="suite.agentops.cli-write",
            idempotency_key="integration-cli-write-0001",
            title="CLI write",
        )
        cli_env = {**os.environ, "SUITE_DATABASE_URL": dsn}
        write_process = subprocess.run(
            [sys.executable, "-m", "backend.agentops.cli", "write"],
            cwd=Path(__file__).resolve().parents[3],
            env=cli_env,
            input=json.dumps(cli_body),
            text=True,
            capture_output=True,
            check=False,
        )
        assert write_process.returncode == 0, write_process.stderr or write_process.stdout
        write_result = json.loads(write_process.stdout)
        assert write_result["created"] is True

        cli_root = tmp_path / "cli-build"
        build_process = subprocess.run(
            [
                sys.executable,
                "-m",
                "backend.agentops.cli",
                "build",
                "--output-root",
                str(cli_root),
            ],
            cwd=Path(__file__).resolve().parents[3],
            env=cli_env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert build_process.returncode == 0, build_process.stderr or build_process.stdout
        build_result = json.loads(build_process.stdout)
        assert build_result["row_count"] == 2
        assert (cli_root / "current.json").is_file()


def test_write_validation_rejects_generated_file_shape_without_database() -> None:
    class ConnectionMustNotBeUsed:
        def get_transaction_status(self) -> int:  # pragma: no cover - a failure would call it
            raise AssertionError("database must not be touched for an invalid body")

    status, payload = write_api_payload(
        ConnectionMustNotBeUsed(),
        {"release_id": "generated-file", "entries": []},
    )
    assert status == 400
    assert payload["error"] == "invalid_agentops_write"


def test_agentops_tasks_sync_short_versions_to_switchboard() -> None:
    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]
    with temporary_scratch_database(admin_dsn) as (_, dsn):
        apply_migrations(dsn)
        connection = connect(dsn)
        try:
            first_body = write_body(
                logical_key="suite.task.switchboard-proof",
                idempotency_key="integration-switchboard-0001",
                entry_type="task",
                title="Finish the approved lane cleanup",
                content_markdown="Detailed Agent Ops instructions stay in Agent Ops; Switchboard gets this short working summary.",
                status="active",
            )
            status, first = write_api_payload(connection, first_body)
            assert status == 201
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT source_version,status_from,status_to,details->>'agentops_id'
                    FROM switchboard WHERE source_lane_id='agentops_control'
                    """
                )
                assert cursor.fetchone() == (1, "", "active", first["entry"]["agentops_id"])
                cursor.execute(
                    """
                    SELECT title,summary,metadata->>'full_detail_source'
                    FROM palimpsest
                    WHERE source_system='switchboard' AND source_record_id=%s
                    """,
                    (first_body["logical_key"],),
                )
                father = cursor.fetchone()
                assert father[0] == first_body["title"]
                assert "Detailed Agent Ops" in father[1]
                assert father[2] == "postgresql.agentops"
            connection.rollback()

            second_body = {
                **first_body,
                "idempotency_key": "integration-switchboard-0002",
                "status": "completed",
                "content_markdown": "Approved lane cleanup completed.",
                "expected_previous_agentops_id": first["entry"]["agentops_id"],
            }
            status, second = write_api_payload(connection, second_body)
            assert status == 201
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT source_version,status_from,status_to
                    FROM switchboard WHERE source_lane_id='agentops_control'
                    ORDER BY source_version
                    """
                )
                assert cursor.fetchall() == [(1, "", "active"), (2, "active", "completed")]
                cursor.execute(
                    """
                    SELECT summary,metadata->>'agentops_version'
                    FROM palimpsest
                    WHERE source_system='switchboard' AND source_record_id=%s
                    """,
                    (second_body["logical_key"],),
                )
                assert cursor.fetchone() == ("Approved lane cleanup completed.", "2")
            connection.rollback()
        finally:
            connection.close()


def test_empty_reset_seeds_current_goal_rows_without_file_first_import(tmp_path: Path) -> None:
    objective = tmp_path / "goal-objective.md"
    objective.write_text(
        "## Complete task list\n\n"
        + "\n\n".join(
            f"{number}. **Task {number}**\n\nFinish current task {number}."
            for number in range(1, 19)
        )
        + "\n\n## Current before proof\n\nAll tasks have been approved.\n",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[3]
    requests = build_current_seed_requests(
        objective_path=objective,
        completion_matrix_path=root / "tests/system/completion-matrix.json",
        architecture_contract_path=root / "architecture/suite-architecture.v1.json",
        effective_at="2026-07-10T00:00:00Z",
        owner_id="suite-manager",
        status_by_task={number: "active" for number in range(1, 19)},
    )
    assert len(requests) == 21
    assert [row["logical_key"] for row in requests[:18]] == [
        f"suite.completion.task-{number:02d}" for number in range(1, 19)
    ]

    with temporary_scratch_database(os.environ["SUITE_TEST_ADMIN_DSN"]) as (_, dsn):
        apply_migrations(dsn)
        connection = connect(dsn)
        try:
            first = seed_current_agentops(connection, requests)
            replay = seed_current_agentops(connection, requests)
            assert first["created"] == 21
            assert first["legacy_folder_imported"] is False
            assert first["permanent_seed_file_used"] is False
            assert replay["created"] == 0
            assert replay["idempotent_replays"] == 21
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*), count(DISTINCT logical_key), "
                    "count(DISTINCT palimpsest_id) FROM agentops"
                )
                assert cursor.fetchone() == (21, 21, 21)
            connection.rollback()
        finally:
            connection.close()
