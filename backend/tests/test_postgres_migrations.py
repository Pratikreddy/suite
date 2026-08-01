from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.ids import agentops_id, palimpsest_id, registry_id, stable_uuid
from backend.db.migrate import (
    MIGRATIONS_DIR,
    MigrationError,
    _assert_applied_prefix,
    apply_migrations,
    load_migrations,
    migration_status,
    verify_database,
)
from backend.db.scratch import (
    generate_scratch_database_name,
    scratch_dsn,
    temporary_scratch_database,
    validate_scratch_database_name,
)


def test_deterministic_ids_are_stable_and_scoped() -> None:
    first = stable_uuid("test.scope", {"b": 2, "a": 1}, ["x", 3])
    second = stable_uuid("test.scope", {"a": 1, "b": 2}, ["x", 3])
    assert first == second
    assert first.version == 5
    assert first != stable_uuid("different.scope", {"a": 1, "b": 2}, ["x", 3])
    row_registry = registry_id("row_type", "agentops", "instruction")
    source_registry = registry_id("source_lane", "agentops", "agentops_direct")
    agentops = agentops_id("architecture/root", 1)
    assert str(row_registry) == "16ace6d9-f70a-5c8f-9e9b-7bd969737c3a"
    assert str(source_registry) == "8b285b97-cbba-5ddf-a58c-d84308c71142"
    assert str(agentops) == "1321c394-1722-5e09-ae8f-fadc5ef86501"
    assert str(palimpsest_id(row_registry, source_registry, str(agentops))) == (
        "11eadca9-e5f1-5307-8503-850a2dd668cf"
    )
    with pytest.raises(ValueError):
        agentops_id("architecture/root", 0)


def test_migration_files_are_contiguous_and_forward_only(tmp_path: Path) -> None:
    migrations = load_migrations()
    assert [item.version for item in migrations] == list(range(1, len(migrations) + 1))
    assert migrations[0].filename == "0001_core.sql"

    bad = tmp_path / "0001_bad.sql"
    bad.write_text("BEGIN;\nSELECT 1;\nCOMMIT;\n")
    with pytest.raises(MigrationError, match="transaction control"):
        load_migrations(tmp_path)

    with pytest.raises(MigrationError, match="contiguous prefix"):
        _assert_applied_prefix(migrations, {2: {}})


def test_scratch_name_guard_is_strict() -> None:
    name = generate_scratch_database_name()
    assert validate_scratch_database_name(name) == name
    for unsafe in ("suite", "postgres", "suite_task3_scratch_x;drop database suite", "task3_scratch_abc"):
        with pytest.raises(ValueError):
            validate_scratch_database_name(unsafe)


@pytest.mark.skipif(
    not os.environ.get("SUITE_TEST_ADMIN_DSN"),
    reason="SUITE_TEST_ADMIN_DSN is required for the PostgreSQL scratch test",
)
def test_empty_postgres_bootstrap_repeat_apply_and_contract(tmp_path: Path) -> None:
    from psycopg2.errors import CheckViolation, UniqueViolation

    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]
    core_migrations = tmp_path / "core_migrations"
    core_migrations.mkdir()
    shutil.copy2(MIGRATIONS_DIR / "0001_core.sql", core_migrations / "0001_core.sql")
    with temporary_scratch_database(admin_dsn) as (database_name, dsn):
        assert database_name in scratch_dsn(admin_dsn, database_name)

        before = migration_status(dsn, core_migrations)
        assert [item.state for item in before] == ["pending"]

        first = apply_migrations(dsn, core_migrations)
        assert first["applied_now"] == ["0001_core.sql"]
        verified = verify_database(dsn, core_migrations)
        assert all(verified["checks"].values())

        second = apply_migrations(dsn, core_migrations)
        assert second["applied_now"] == []
        assert [item.state for item in migration_status(dsn, core_migrations)] == ["applied"]

        conn = connect(dsn)
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT tablename
                    FROM pg_tables
                    WHERE schemaname = 'public'
                    ORDER BY tablename
                    """
                )
                assert [row[0] for row in cursor.fetchall()] == [
                    "palimpsest",
                    "suite_data_registry",
                    "suite_schema_migrations",
                ]

                row_registry_id = registry_id("row_type", "agentops", "instruction")
                source_registry_id = registry_id("source_lane", "agentops", "agentops_direct")
                cursor.execute(
                    """
                    INSERT INTO suite_data_registry(
                        registry_id, registry_level, child_table, row_type,
                        data_id_column, identity_namespace, privacy_default
                    ) VALUES (%s, 'row_type', 'agentops', 'instruction', 'agentops_id', %s, 'private')
                    """,
                    (row_registry_id, stable_uuid("namespace", "agentops", "instruction")),
                )
                cursor.execute(
                    """
                    INSERT INTO suite_data_registry(
                        registry_id, registry_level, child_table, source_lane_id,
                        data_id_column, identity_namespace, privacy_default
                    ) VALUES (%s, 'source_lane', 'agentops', 'agentops_direct', 'agentops_id', %s, 'private')
                    """,
                    (source_registry_id, stable_uuid("namespace", "agentops", "agentops_direct")),
                )
                stable_type_id = str(agentops_id("architecture/root", 1))
                father_id = palimpsest_id(row_registry_id, source_registry_id, stable_type_id)
                cursor.execute(
                    """
                    INSERT INTO palimpsest(
                        palimpsest_id, row_type_registry_id, source_lane_registry_id,
                        type_stable_id, kind, title, summary, source_system,
                        source_record_id, event_at, captured_at, privacy_level,
                        content_hash, tags, links, metadata
                    ) VALUES (
                        %s, %s, %s, %s, 'agentops_instruction', 'Architecture root',
                        'Canonical architecture instruction', 'agentops', %s,
                        '2026-07-10T00:00:00Z', '2026-07-10T00:00:01Z', 'private',
                        %s, ARRAY['architecture'], '[{"kind":"source","url":"https://example.invalid/source"}]',
                        '{"version":1}'
                    )
                    """,
                    (
                        father_id,
                        row_registry_id,
                        source_registry_id,
                        stable_type_id,
                        "architecture/root@1",
                        hashlib.sha256(b"architecture root").hexdigest(),
                    ),
                )
            conn.commit()

            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT palimpsest_id, pg_typeof(metadata)::text, pg_typeof(event_at)::text FROM palimpsest"
                )
                row = cursor.fetchone()
                assert row == (father_id, "suite_json_object", "timestamp with time zone")

            with pytest.raises(UniqueViolation):
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO palimpsest(
                            palimpsest_id, row_type_registry_id, source_lane_registry_id,
                            type_stable_id, kind, title, source_system, source_record_id,
                            event_at, captured_at, privacy_level, content_hash
                        ) SELECT %s, row_type_registry_id, source_lane_registry_id,
                            type_stable_id, kind, title, source_system, source_record_id,
                            event_at, captured_at, privacy_level, content_hash
                        FROM palimpsest LIMIT 1
                        """,
                        (stable_uuid("test.father", "duplicate-source"),),
                    )
            conn.rollback()

            with pytest.raises(CheckViolation):
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO palimpsest(
                            palimpsest_id, row_type_registry_id, source_lane_registry_id,
                            type_stable_id, kind, title, source_system, source_record_id,
                            event_at, captured_at, privacy_level, content_hash, links
                        ) VALUES (
                            %s, %s, %s, 'bad-links', 'note', 'Bad links', 'agentops', 'bad-links',
                            '2026-07-10T00:00:02Z', '2026-07-10T00:00:01Z', 'private', %s,
                            '{"not":"an array"}'
                        )
                        """,
                        (
                            stable_uuid("test.father", "bad-links"),
                            row_registry_id,
                            source_registry_id,
                            hashlib.sha256(b"bad links").hexdigest(),
                        ),
                    )
            conn.rollback()

            preserved = apply_migrations(dsn, core_migrations)
            assert preserved["applied_now"] == []
            with conn.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM palimpsest")
                assert cursor.fetchone()[0] == 1

            drift_migrations = tmp_path / "drift_migrations"
            shutil.copytree(core_migrations, drift_migrations)
            drift_file = drift_migrations / "0001_core.sql"
            drift_file.write_text(drift_file.read_text() + "\n-- forbidden history rewrite\n")
            assert migration_status(dsn, drift_migrations)[0].state == "drift"
            with pytest.raises(MigrationError, match="not forward-only"):
                apply_migrations(dsn, drift_migrations)

            failing_migrations = tmp_path / "failing_migrations"
            shutil.copytree(core_migrations, failing_migrations)
            (failing_migrations / "0002_broken.sql").write_text(
                "CREATE TABLE transaction_probe(value INTEGER);\nSELECT 1 / 0;\n"
            )
            with pytest.raises(MigrationError, match="0002_broken.sql"):
                apply_migrations(dsn, failing_migrations)
            with conn.cursor() as cursor:
                cursor.execute("SELECT to_regclass('public.transaction_probe')")
                assert cursor.fetchone()[0] is None
                cursor.execute("SELECT count(*) FROM suite_schema_migrations")
                assert cursor.fetchone()[0] == 1
        finally:
            conn.close()
