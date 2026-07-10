"""Native psycopg2 connections for the PostgreSQL-only Suite foundation."""

from __future__ import annotations

from typing import Any


def connect(dsn: str, **kwargs: Any):
    """Connect with native UUID adaptation enabled for inserts and reads."""

    try:
        import psycopg2
        from psycopg2.extras import register_uuid
    except ImportError as exc:  # pragma: no cover - environment error
        raise RuntimeError(
            "psycopg2 is required; use runtime/venv/bin/python or run ./suite setup --install-dependencies"
        ) from exc
    conn = psycopg2.connect(dsn, **kwargs)
    register_uuid(conn_or_curs=conn)
    return conn
