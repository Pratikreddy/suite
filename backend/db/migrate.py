"""Forward-only PostgreSQL migration runner for Suite.

Usage:
    python -m backend.db.migrate --dsn "$SUITE_DATABASE_URL" apply
    python -m backend.db.migrate --dsn "$SUITE_DATABASE_URL" status
    python -m backend.db.migrate --dsn "$SUITE_DATABASE_URL" verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any


MIGRATIONS_DIR = Path(__file__).with_name("migrations")
MIGRATION_TABLE = "suite_schema_migrations"
_MIGRATION_RE = re.compile(r"^(?P<version>[0-9]{4})_(?P<name>[a-z][a-z0-9_]*)[.]sql$")
_FORBIDDEN_TX_RE = re.compile(
    r"(?im)^\s*(BEGIN|COMMIT|ROLLBACK)(?:\s+TRANSACTION)?\s*;\s*$"
)
_LOCK_ID = int.from_bytes(
    hashlib.sha256(b"suite:postgres-schema-migrations:v1").digest()[:8],
    byteorder="big",
    signed=True,
)


class MigrationError(RuntimeError):
    """Raised when migrations are missing, changed, or fail to apply."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    filename: str
    path: Path
    checksum: str
    sql: str


@dataclass(frozen=True)
class MigrationState:
    version: int
    name: str
    filename: str
    checksum: str
    applied_checksum: str | None
    state: str
    applied_at: str | None


_CREATE_MIGRATION_TABLE = f"""
CREATE TABLE IF NOT EXISTS public.{MIGRATION_TABLE} (
    version INTEGER PRIMARY KEY CHECK (version > 0),
    name TEXT NOT NULL CHECK (name ~ '^[a-z][a-z0-9_]*$'),
    checksum CHARACTER(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{{64}}$'),
    filename TEXT NOT NULL UNIQUE CHECK (filename ~ '^[0-9]{{4}}_[a-z][a-z0-9_]*[.]sql$'),
    execution_ms INTEGER NOT NULL CHECK (execution_ms >= 0),
    installed_by TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
)
"""


def _load_driver():
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:  # pragma: no cover - environment error
        raise MigrationError(
            "psycopg2 is required; use runtime/venv/bin/python or run ./suite setup --install-dependencies"
        ) from exc
    return psycopg2, RealDictCursor


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    if not directory.is_dir():
        raise MigrationError(f"migration directory does not exist: {directory}")
    migrations: list[Migration] = []
    seen_versions: set[int] = set()
    for path in sorted(directory.iterdir()):
        if path.name.startswith(".") or path.name == "__pycache__":
            continue
        if not path.is_file():
            continue
        match = _MIGRATION_RE.fullmatch(path.name)
        if not match:
            raise MigrationError(f"invalid migration filename: {path.name}")
        version = int(match.group("version"))
        if version in seen_versions:
            raise MigrationError(f"duplicate migration version: {version:04d}")
        seen_versions.add(version)
        raw = path.read_bytes()
        try:
            sql = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MigrationError(f"migration is not UTF-8: {path.name}") from exc
        if not sql.strip():
            raise MigrationError(f"migration is empty: {path.name}")
        if _FORBIDDEN_TX_RE.search(sql):
            raise MigrationError(
                f"migration {path.name} contains transaction control; the runner owns transactions"
            )
        migrations.append(
            Migration(
                version=version,
                name=match.group("name"),
                filename=path.name,
                path=path,
                checksum=hashlib.sha256(raw).hexdigest(),
                sql=sql,
            )
        )
    versions = [item.version for item in migrations]
    expected = list(range(1, len(migrations) + 1))
    if versions != expected:
        rendered = ", ".join(f"{version:04d}" for version in versions) or "none"
        raise MigrationError(f"migration versions must be contiguous from 0001; found {rendered}")
    return migrations


def _resolve_dsn(explicit: str | None) -> str:
    if explicit:
        return explicit
    if os.environ.get("SUITE_DATABASE_URL"):
        return os.environ["SUITE_DATABASE_URL"]
    dbname = os.environ.get("SUITE_PG_DBNAME")
    if not dbname:
        raise MigrationError(
            "database DSN required via --dsn, SUITE_DATABASE_URL, or SUITE_PG_DBNAME"
        )
    parts = {
        "host": os.environ.get("SUITE_PG_HOST", "127.0.0.1"),
        "port": os.environ.get("SUITE_PG_PORT", "5433"),
        "dbname": dbname,
        "user": os.environ.get("SUITE_PG_USER", os.environ.get("USER", "")),
    }
    if os.environ.get("SUITE_PG_PASSWORD") is not None:
        parts["password"] = os.environ["SUITE_PG_PASSWORD"]
    try:
        from psycopg2.extensions import make_dsn
    except ImportError as exc:  # pragma: no cover - environment error
        raise MigrationError("psycopg2 is required to build a PostgreSQL DSN") from exc
    return make_dsn(**{key: value for key, value in parts.items() if value != ""})


def _connect(dsn: str):
    _load_driver()
    from backend.db.connection import connect

    return connect(dsn)


def _migration_table_exists(conn: Any) -> bool:
    with conn.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.suite_schema_migrations') IS NOT NULL")
        return bool(cursor.fetchone()[0])


def _applied_migrations(conn: Any) -> dict[int, dict[str, Any]]:
    if not _migration_table_exists(conn):
        return {}
    _, RealDictCursor = _load_driver()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            f"""
            SELECT version, name, checksum, filename, applied_at
            FROM public.{MIGRATION_TABLE}
            ORDER BY version
            """
        )
        return {int(row["version"]): dict(row) for row in cursor.fetchall()}


def migration_status(dsn: str, directory: Path = MIGRATIONS_DIR) -> list[MigrationState]:
    migrations = load_migrations(directory)
    conn = _connect(dsn)
    try:
        applied = _applied_migrations(conn)
    finally:
        conn.rollback()
        conn.close()
    states: list[MigrationState] = []
    by_version = {item.version: item for item in migrations}
    for migration in migrations:
        row = applied.get(migration.version)
        if row is None:
            state = "pending"
            applied_checksum = None
            applied_at = None
        elif (
            row["checksum"] != migration.checksum
            or row["name"] != migration.name
            or row["filename"] != migration.filename
        ):
            state = "drift"
            applied_checksum = str(row["checksum"])
            applied_at = row["applied_at"].isoformat()
        else:
            state = "applied"
            applied_checksum = str(row["checksum"])
            applied_at = row["applied_at"].isoformat()
        states.append(
            MigrationState(
                version=migration.version,
                name=migration.name,
                filename=migration.filename,
                checksum=migration.checksum,
                applied_checksum=applied_checksum,
                state=state,
                applied_at=applied_at,
            )
        )
    for version, row in applied.items():
        if version in by_version:
            continue
        states.append(
            MigrationState(
                version=version,
                name=str(row["name"]),
                filename=str(row["filename"]),
                checksum="",
                applied_checksum=str(row["checksum"]),
                state="missing_file",
                applied_at=row["applied_at"].isoformat(),
            )
        )
    return sorted(states, key=lambda item: item.version)


def _assert_no_drift(states: list[MigrationState]) -> None:
    bad = [item for item in states if item.state in {"drift", "missing_file"}]
    if bad:
        detail = ", ".join(f"{item.filename}:{item.state}" for item in bad)
        raise MigrationError(f"migration history is not forward-only: {detail}")


def _assert_applied_prefix(
    migrations: list[Migration], applied: dict[int, dict[str, Any]]
) -> None:
    """Reject histories where a later migration exists without every predecessor."""

    applied_versions = sorted(applied)
    expected_versions = [migration.version for migration in migrations[: len(applied_versions)]]
    if applied_versions != expected_versions:
        found = ", ".join(f"{version:04d}" for version in applied_versions) or "none"
        expected = ", ".join(f"{version:04d}" for version in expected_versions) or "none"
        raise MigrationError(
            "applied migrations must be a contiguous prefix "
            f"(found {found}; expected {expected})"
        )


def apply_migrations(dsn: str, directory: Path = MIGRATIONS_DIR) -> dict[str, Any]:
    migrations = load_migrations(directory)
    conn = _connect(dsn)
    conn.autocommit = True
    applied_now: list[str] = []
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", (_LOCK_ID,))
        conn.autocommit = False
        with conn.cursor() as cursor:
            cursor.execute(_CREATE_MIGRATION_TABLE)
        conn.commit()

        applied = _applied_migrations(conn)
        states = []
        for migration in migrations:
            row = applied.get(migration.version)
            state = "pending" if row is None else (
                "applied"
                if row["checksum"] == migration.checksum
                and row["name"] == migration.name
                and row["filename"] == migration.filename
                else "drift"
            )
            states.append(
                MigrationState(
                    migration.version,
                    migration.name,
                    migration.filename,
                    migration.checksum,
                    str(row["checksum"]) if row else None,
                    state,
                    row["applied_at"].isoformat() if row else None,
                )
            )
        for version, row in applied.items():
            if version not in {item.version for item in migrations}:
                states.append(
                    MigrationState(
                        version,
                        str(row["name"]),
                        str(row["filename"]),
                        "",
                        str(row["checksum"]),
                        "missing_file",
                        row["applied_at"].isoformat(),
                    )
                )
        _assert_no_drift(states)
        _assert_applied_prefix(migrations, applied)

        installed_by = conn.get_dsn_parameters().get("user") or "unknown"
        for migration in migrations:
            if migration.version in applied:
                continue
            started = time.monotonic()
            try:
                with conn.cursor() as cursor:
                    cursor.execute(migration.sql)
                    elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
                    cursor.execute(
                        f"""
                        INSERT INTO public.{MIGRATION_TABLE}(
                            version, name, checksum, filename, execution_ms, installed_by
                        ) VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (
                            migration.version,
                            migration.name,
                            migration.checksum,
                            migration.filename,
                            elapsed_ms,
                            installed_by,
                        ),
                    )
                conn.commit()
                applied_now.append(migration.filename)
            except Exception as exc:
                conn.rollback()
                raise MigrationError(f"migration failed: {migration.filename}: {exc}") from exc
        final_states = migration_status(dsn, directory)
        _assert_no_drift(final_states)
        return {
            "status": "ok",
            "database": conn.get_dsn_parameters().get("dbname", ""),
            "applied_now": applied_now,
            "current_version": max((item.version for item in final_states if item.state == "applied"), default=0),
            "migrations": [asdict(item) for item in final_states],
        }
    finally:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()


def verify_database(dsn: str, directory: Path = MIGRATIONS_DIR) -> dict[str, Any]:
    states = migration_status(dsn, directory)
    _assert_no_drift(states)
    pending = [item.filename for item in states if item.state == "pending"]
    if pending:
        raise MigrationError(f"pending migrations: {', '.join(pending)}")
    conn = _connect(dsn)
    checks: dict[str, bool] = {}
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    to_regclass('public.suite_schema_migrations') IS NOT NULL,
                    to_regclass('public.suite_data_registry') IS NOT NULL,
                    to_regclass('public.palimpsest') IS NOT NULL
                """
            )
            migration_table, registry_table, palimpsest_table = cursor.fetchone()
            checks.update(
                migration_table=bool(migration_table),
                registry_table=bool(registry_table),
                palimpsest_table=bool(palimpsest_table),
            )
            cursor.execute(
                """
                SELECT a.attname, format_type(a.atttypid, a.atttypmod)
                FROM pg_attribute a
                WHERE a.attrelid = 'public.palimpsest'::regclass
                  AND a.attnum > 0 AND NOT a.attisdropped
                  AND a.attname IN (
                      'palimpsest_id', 'row_type_registry_id', 'source_lane_registry_id',
                      'event_at', 'captured_at', 'metadata', 'links', 'tags', 'search_document'
                  )
                """
            )
            types = dict(cursor.fetchall())
            checks["native_uuid_ids"] = all(
                types.get(name) == "uuid"
                for name in ("palimpsest_id", "row_type_registry_id", "source_lane_registry_id")
            )
            checks["native_timestamps"] = all(
                types.get(name) == "timestamp with time zone" for name in ("event_at", "captured_at")
            )
            checks["structured_json"] = (
                types.get("metadata") == "suite_json_object"
                and types.get("links") == "suite_json_array"
            )
            checks["native_tags_and_search"] = (
                types.get("tags") == "text[]" and types.get("search_document") == "tsvector"
            )
            cursor.execute(
                """
                SELECT count(*)
                FROM pg_constraint
                WHERE conrelid = 'public.palimpsest'::regclass
                  AND contype = 'f'
                """
            )
            checks["father_foreign_keys"] = int(cursor.fetchone()[0]) >= 3
            cursor.execute(
                """
                SELECT count(*)
                FROM pg_trigger
                WHERE tgrelid = 'public.palimpsest'::regclass
                  AND NOT tgisinternal
                """
            )
            checks["father_identity_triggers"] = int(cursor.fetchone()[0]) >= 2
    finally:
        conn.rollback()
        conn.close()
    failed = sorted(name for name, ok in checks.items() if not ok)
    if failed:
        raise MigrationError(f"schema verification failed: {', '.join(failed)}")
    return {
        "status": "ok",
        "current_version": max((item.version for item in states), default=0),
        "checks": checks,
        "migrations": [asdict(item) for item in states],
    }


def _render(payload: Any, json_output: bool) -> None:
    if json_output:
        if isinstance(payload, list):
            payload = [asdict(item) if is_dataclass(item) else item for item in payload]
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        return
    if isinstance(payload, list):
        for item in payload:
            print(f"{item.version:04d} {item.state:12s} {item.filename}")
        return
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", help="PostgreSQL DSN; never printed")
    parser.add_argument("--migrations-dir", type=Path, default=MIGRATIONS_DIR)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("command", choices=("apply", "status", "verify"))
    args = parser.parse_args(argv)
    try:
        dsn = _resolve_dsn(args.dsn)
        if args.command == "apply":
            payload = apply_migrations(dsn, args.migrations_dir)
        elif args.command == "status":
            payload = migration_status(dsn, args.migrations_dir)
            _assert_no_drift(payload)
        else:
            payload = verify_database(dsn, args.migrations_dir)
        _render(payload, args.json)
        return 0
    except MigrationError as exc:
        print(f"migration error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
