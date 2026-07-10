"""PostgreSQL connection boundary for the model gate; no SQLite fallback."""

from __future__ import annotations

import os
from typing import Any

from .contracts import ModelGateDatabaseError


def connect_from_env() -> Any:
    try:
        from psycopg2 import connect
        from psycopg2.extras import RealDictCursor, register_uuid
    except ImportError as exc:  # pragma: no cover - deployment dependency
        raise ModelGateDatabaseError("psycopg2 is required for the model gate") from exc
    kwargs: dict[str, Any] = {"cursor_factory": RealDictCursor}
    dsn = os.environ.get("SUITE_DATABASE_URL", "").strip()
    if dsn:
        connection = connect(dsn, **kwargs)
    else:
        connection = connect(
            host=os.environ.get("SUITE_PG_HOST", "127.0.0.1"),
            port=int(os.environ.get("SUITE_PG_PORT", "5433")),
            dbname=os.environ.get("SUITE_PG_DBNAME", "suite"),
            user=os.environ.get("SUITE_PG_USER", "p"),
            password=os.environ.get("SUITE_PG_PASSWORD") or None,
            **kwargs,
        )
    register_uuid(conn_or_curs=connection)
    return connection


def ensure_idle(connection: Any, operation: str) -> None:
    try:
        from psycopg2.extensions import TRANSACTION_STATUS_IDLE
    except ImportError as exc:  # pragma: no cover
        raise ModelGateDatabaseError("psycopg2 is required for the model gate") from exc
    if connection.get_transaction_status() != TRANSACTION_STATUS_IDLE:
        raise ModelGateDatabaseError(f"model-gate {operation} requires an idle PostgreSQL connection")
