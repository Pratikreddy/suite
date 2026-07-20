"""PostgreSQL-only Agent Ops reads.

Consumption builds intentionally query only the singular ``agentops`` table.
They run in a repeatable-read, read-only transaction and never accept a
filesystem artifact as input.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from .models import (
    ENTRY_STATUSES,
    PRIVACY_LEVELS,
    AgentOpsEntry,
    AgentOpsValidationError,
)


AGENTOPS_COLUMNS = (
    "agentops_id",
    "logical_key",
    "idempotency_key",
    "request_hash",
    "version",
    "registry_id",
    "source_lane_registry_id",
    "palimpsest_id",
    "entry_type",
    "title",
    "content_markdown",
    "instructions_markdown",
    "decision_markdown",
    "decision_rationale_markdown",
    "status",
    "owner_id",
    "privacy_level",
    "source_lane_id",
    "content_hash",
    "effective_at",
    "proofs_json",
    "relationships_json",
    "tags",
    "metadata_json",
    "supersedes_agentops_id",
    "created_at",
    "updated_at",
)


class AgentOpsDatabaseError(RuntimeError):
    pass


def connect_from_env() -> Any:
    """Connect without reading Suite files or accepting a SQLite fallback."""

    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor, register_uuid
    except ImportError as exc:  # pragma: no cover - deployment dependency failure
        raise AgentOpsDatabaseError("psycopg2 is required for Agent Ops") from exc

    register_uuid()
    dsn = os.environ.get("SUITE_DATABASE_URL", "").strip()
    kwargs: dict[str, Any] = {"cursor_factory": RealDictCursor}
    if dsn:
        return psycopg2.connect(dsn, **kwargs)
    return psycopg2.connect(
        host=os.environ.get("SUITE_PG_HOST", "127.0.0.1"),
        port=int(os.environ.get("SUITE_PG_PORT", "5433")),
        dbname=os.environ.get("SUITE_PG_DBNAME", "suite"),
        user=os.environ.get("SUITE_PG_USER", "p"),
        password=os.environ.get("SUITE_PG_PASSWORD") or None,
        **kwargs,
    )


def _normalized_filters(
    values: Sequence[str],
    *,
    allowed: frozenset[str],
    name: str,
) -> tuple[str, ...]:
    normalized = tuple(sorted({str(value).strip().lower() for value in values if str(value).strip()}))
    if not normalized:
        raise AgentOpsValidationError(f"at least one {name} is required")
    unknown = sorted(set(normalized) - allowed)
    if unknown:
        raise AgentOpsValidationError(f"unsupported {name}: {', '.join(unknown)}")
    return normalized


def _row_mapping(cursor: Any, row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return row
    try:
        return dict(row)
    except (TypeError, ValueError):
        names = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
        return dict(zip(names, row, strict=True))


def read_agentops_snapshot(
    connection: Any,
    *,
    statuses: Sequence[str] = ("active",),
    privacy_levels: Sequence[str] = ("public_safe", "internal", "private"),
    statement_timeout_ms: int = 30_000,
) -> tuple[AgentOpsEntry, ...]:
    statuses = _normalized_filters(statuses, allowed=ENTRY_STATUSES, name="status")
    privacy_levels = _normalized_filters(
        privacy_levels,
        allowed=PRIVACY_LEVELS,
        name="privacy level",
    )
    timeout = max(1_000, min(int(statement_timeout_ms), 300_000))

    try:
        transaction_status = connection.get_transaction_status()
        try:
            from psycopg2.extensions import TRANSACTION_STATUS_IDLE
        except ImportError as exc:  # pragma: no cover
            raise AgentOpsDatabaseError("psycopg2 is required for Agent Ops") from exc
        if transaction_status != TRANSACTION_STATUS_IDLE:
            raise AgentOpsDatabaseError("Agent Ops snapshot requires an idle PostgreSQL connection")

        with connection.cursor() as cursor:
            cursor.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = %s", (timeout,))
            cursor.execute("SELECT current_setting('server_version_num') AS server_version_num")
            row = cursor.fetchone()
            if row is None:
                raise AgentOpsDatabaseError("PostgreSQL server verification failed")
            cursor.execute(
                f"""
                WITH ranked_agentops AS (
                    SELECT {', '.join(AGENTOPS_COLUMNS)},
                           row_number() OVER (
                               PARTITION BY logical_key
                               ORDER BY version DESC, agentops_id DESC
                           ) AS current_rank
                    FROM agentops
                )
                SELECT {', '.join(AGENTOPS_COLUMNS)}
                FROM ranked_agentops
                WHERE current_rank = 1
                  AND status = ANY(%s)
                  AND privacy_level = ANY(%s::suite_privacy_level[])
                ORDER BY logical_key ASC, version ASC, agentops_id ASC
                """,
                (list(statuses), list(privacy_levels)),
            )
            raw_rows = cursor.fetchall()
            entries = tuple(
                AgentOpsEntry.from_mapping(_row_mapping(cursor, raw_row))
                for raw_row in raw_rows
            )
        seen_versions: set[tuple[str, int]] = set()
        for entry in entries:
            key = (entry.logical_key, entry.version)
            if key in seen_versions:
                raise AgentOpsValidationError(
                    f"duplicate logical_key/version in snapshot: {entry.logical_key} v{entry.version}"
                )
            seen_versions.add(key)
        connection.rollback()
        return entries
    except Exception:
        try:
            connection.rollback()
        except Exception:
            pass
        raise
