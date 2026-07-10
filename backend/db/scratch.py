"""Strictly guarded scratch-database lifecycle helpers for migration tests."""

from __future__ import annotations

import os
import re
import secrets
from contextlib import contextmanager
from typing import Iterator


SCRATCH_PREFIX = "suite_task3_scratch_"
_SCRATCH_RE = re.compile(r"^suite_task3_scratch_[a-z0-9]{12}$")


def generate_scratch_database_name() -> str:
    return SCRATCH_PREFIX + secrets.token_hex(6)


def validate_scratch_database_name(name: str) -> str:
    if not _SCRATCH_RE.fullmatch(name):
        raise ValueError(f"refusing unsafe scratch database name: {name!r}")
    return name


def scratch_dsn(admin_dsn: str, database_name: str) -> str:
    validate_scratch_database_name(database_name)
    try:
        from psycopg2.extensions import make_dsn
    except ImportError as exc:  # pragma: no cover - environment error
        raise RuntimeError("psycopg2 is required") from exc
    return make_dsn(admin_dsn, dbname=database_name)


def create_scratch_database(admin_dsn: str, database_name: str) -> None:
    validate_scratch_database_name(database_name)
    import psycopg2
    from psycopg2 import sql

    conn = psycopg2.connect(admin_dsn)
    conn.autocommit = True
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database_name,))
            if cursor.fetchone():
                raise RuntimeError(f"scratch database already exists: {database_name}")
            cursor.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database_name)))
    finally:
        conn.close()


def drop_scratch_database(admin_dsn: str, database_name: str) -> None:
    validate_scratch_database_name(database_name)
    import psycopg2
    from psycopg2 import sql

    conn = psycopg2.connect(admin_dsn)
    conn.autocommit = True
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
                """,
                (database_name,),
            )
            cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
    finally:
        conn.close()


@contextmanager
def temporary_scratch_database(admin_dsn: str) -> Iterator[tuple[str, str]]:
    name = generate_scratch_database_name()
    create_scratch_database(admin_dsn, name)
    try:
        yield name, scratch_dsn(admin_dsn, name)
    finally:
        drop_scratch_database(admin_dsn, name)


def admin_dsn_from_environment() -> str:
    explicit = os.environ.get("SUITE_TEST_ADMIN_DSN")
    if explicit:
        return explicit
    raise RuntimeError("SUITE_TEST_ADMIN_DSN is required for scratch-database tests")
