"""Explicit sqlite3 runner for the Palimpsest timeline spine."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

from suite.walls.timeline_spine import (
    COMMON_COLUMNS,
    TIMELINE_TABLE_NAME,
    normalize_timeline_row,
    timeline_spine_ddl_statements,
)


DatabaseTarget = str | Path


def connect_timeline_db(database: DatabaseTarget = ":memory:") -> sqlite3.Connection:
    """Open a SQLite connection; callers must run migration explicitly."""
    connection = sqlite3.connect(str(database))
    connection.row_factory = sqlite3.Row
    return connection


def migrate_timeline_db(connection: sqlite3.Connection) -> None:
    """Create the timeline table and indexes from the spine DDL contract."""
    with connection:
        for statement in timeline_spine_ddl_statements():
            connection.execute(statement)


def insert_timeline_rows(connection: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    """Normalize and insert rows with plain INSERT; duplicates raise IntegrityError."""
    sql = _insert_sql()
    inserted = 0
    with connection:
        for row in rows:
            sql_row = normalize_timeline_row(row).to_sql_row()
            connection.execute(sql, sql_row)
            inserted += 1
    return inserted


def insert_timeline_row(connection: sqlite3.Connection, row: Mapping[str, Any]) -> str:
    """Insert one normalized row and return its generated timeline_id."""
    normalized = normalize_timeline_row(row)
    with connection:
        connection.execute(_insert_sql(), normalized.to_sql_row())
    return normalized.timeline_id


def count_timeline_rows(connection: sqlite3.Connection) -> int:
    """Return total timeline spine rows."""
    row = connection.execute(f"SELECT COUNT(*) AS count FROM {TIMELINE_TABLE_NAME}").fetchone()
    return int(row["count"])


def count_timeline_rows_by_data_type(connection: sqlite3.Connection) -> dict[str, int]:
    """Return row counts keyed by data_type."""
    return _counts_by(connection, "data_type")


def count_timeline_rows_by_source_system(connection: sqlite3.Connection) -> dict[str, int]:
    """Return row counts keyed by source_system."""
    return _counts_by(connection, "source_system")


def count_timeline_rows_by_data_type_source_system(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return row counts grouped by data_type and source_system."""
    rows = connection.execute(
        f"""
        SELECT data_type, source_system, COUNT(*) AS count
        FROM {TIMELINE_TABLE_NAME}
        GROUP BY data_type, source_system
        ORDER BY data_type, source_system
        """
    ).fetchall()
    return [
        {"data_type": row["data_type"], "source_system": row["source_system"], "count": int(row["count"])}
        for row in rows
    ]


def _insert_sql() -> str:
    columns = ", ".join(COMMON_COLUMNS)
    placeholders = ", ".join(f":{column}" for column in COMMON_COLUMNS)
    return f"INSERT INTO {TIMELINE_TABLE_NAME} ({columns}) VALUES ({placeholders})"


def _counts_by(connection: sqlite3.Connection, column: str) -> dict[str, int]:
    if column not in {"data_type", "source_system"}:
        raise ValueError("unsupported timeline count column")
    rows = connection.execute(
        f"""
        SELECT {column} AS name, COUNT(*) AS count
        FROM {TIMELINE_TABLE_NAME}
        GROUP BY {column}
        ORDER BY {column}
        """
    ).fetchall()
    return {row["name"]: int(row["count"]) for row in rows}
