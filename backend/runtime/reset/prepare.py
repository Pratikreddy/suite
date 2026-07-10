"""Scratch-only proof that a fresh Suite database can be built from migrations."""

from __future__ import annotations

from typing import Any

from backend.db.connection import connect
from backend.db.migrate import apply_migrations, load_migrations, verify_database
from backend.db.scratch import temporary_scratch_database, validate_scratch_database_name

from .errors import ResetError
from .inventory import database_inventory
from .util import sha256_json


SEEDED_TABLES = frozenset(
    {"suite_data_registry", "suite_father_search_state", "suite_schema_migrations"}
)


def _database_name(dsn: str) -> str:
    connection = connect(dsn, connect_timeout=3)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            return str(cursor.fetchone()[0])
    finally:
        connection.close()


def _validate_admin_dsn(admin_dsn: str) -> str:
    database = _database_name(admin_dsn)
    if database.lower() in {"suite", "template0", "template1"} or database.startswith(
        "suite_task3_scratch_"
    ):
        raise ResetError(
            "scratch reset preparation requires a maintenance database, never Suite or another scratch database"
        )
    return database


def _seed_fingerprint(dsn: str) -> str:
    connection = connect(dsn, connect_timeout=3)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT registry_id::text, registry_level::text, child_table,
                       coalesce(row_type, ''), coalesce(source_lane_id, ''),
                       coalesce(consumption_lane_id, ''), coalesce(relationship_lane_id, ''),
                       data_id_column, identity_namespace::text, cardinality::text,
                       privacy_default::text, description, rules, is_active
                FROM suite_data_registry
                ORDER BY registry_id
                """
            )
            registry = cursor.fetchall()
            cursor.execute(
                """
                SELECT generation
                FROM suite_father_search_state
                ORDER BY singleton
                """
            )
            search_state = cursor.fetchall()
            cursor.execute(
                """
                SELECT version, name, checksum::text, filename
                FROM suite_schema_migrations
                ORDER BY version
                """
            )
            migrations = cursor.fetchall()
        connection.rollback()
    finally:
        connection.close()
    return sha256_json(
        {
            "registry": registry,
            "father_search_state": search_state,
            "migrations": migrations,
        }
    )


def verify_fresh_database(dsn: str) -> dict[str, Any]:
    """Prove a migrated scratch database contains only deterministic seed rows."""

    database = validate_scratch_database_name(_database_name(dsn))
    migration_verification = verify_database(dsn)
    inventory = database_inventory(dsn)
    counts = {str(row["table"]): int(row["row_count"]) for row in inventory["tables"]}
    unexpected = {
        table: count
        for table, count in counts.items()
        if table not in SEEDED_TABLES and count != 0
    }
    migrations = load_migrations()
    checks = {
        "scratch_name_guard": database.startswith("suite_task3_scratch_"),
        "migrations_verified": migration_verification.get("status") == "ok",
        "migration_count": counts.get("suite_schema_migrations") == len(migrations),
        "registry_seeded": counts.get("suite_data_registry", 0) > 0,
        "father_search_seeded_once": counts.get("suite_father_search_state") == 1,
        "all_product_tables_empty": not unexpected,
        "no_other_connections": not inventory["active_connections"],
    }
    if not all(checks.values()):
        raise ResetError(
            "fresh scratch database verification failed: "
            + ", ".join(key for key, value in checks.items() if not value)
        )
    return {
        "status": "ready_for_empty_cutover",
        "database": database,
        "current_version": migration_verification["current_version"],
        "migration_files": [migration.filename for migration in migrations],
        "table_count": len(counts),
        "seeded_table_counts": {table: counts[table] for table in sorted(SEEDED_TABLES)},
        "empty_product_table_count": len(counts) - len(SEEDED_TABLES),
        "unexpected_product_rows": unexpected,
        "checks": checks,
        "schema_fingerprint": inventory["schema_fingerprint"],
        "seed_fingerprint": _seed_fingerprint(dsn),
    }


def prepare_disposable_database(admin_dsn: str) -> dict[str, Any]:
    """Build, verify, and drop a guarded scratch database; no live target is accepted."""

    admin_database = _validate_admin_dsn(admin_dsn)
    with temporary_scratch_database(admin_dsn) as (database, dsn):
        applied = apply_migrations(dsn)
        verification = verify_fresh_database(dsn)
        if applied["applied_now"] != verification["migration_files"]:
            raise ResetError("scratch database did not apply the complete migration set exactly once")
        return {
            "schema_version": "suite-reset-preparation-v1",
            "status": "verified_and_dropped",
            "admin_database": admin_database,
            "scratch_database": database,
            "historical_rows_imported": 0,
            "old_exports_imported": 0,
            "old_ai_chats_imported": 0,
            "verification": verification,
        }
