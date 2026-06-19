"""Single switch between the SQLite and Postgres engines for the Suite read-API.

Controlled entirely by runtime/suite-db.json ("engine": "sqlite" | "postgres").
The Postgres path wraps psycopg2 in a thin shim that mimics the small slice of
the sqlite3 API the app actually uses (conn.execute / executemany, dict-or-index
rows, context-manager commit+close, PRAGMA no-op, '?' and ':named' params).

Flipping "engine" back to "sqlite" is the instant rollback; the SQLite file is
never deleted.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "runtime" / "suite-db.json"

_PRAGMA_RE = re.compile(r"^\s*PRAGMA\b", re.IGNORECASE)
_NAMED_RE = re.compile(r":(\w+)")

# SQLite -> Postgres dialect fixups applied to every statement on the PG path.
_CHECK_JSON_RE = re.compile(r",?\s*CHECK\s*\(\s*json_valid\([^)]*\)\s*\)", re.IGNORECASE)
_CURRENT_TS_RE = re.compile(r"\bCURRENT_TIMESTAMP\b", re.IGNORECASE)
_PG_NOW_TEXT = "to_char(now() AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS')"
_JSON_EXTRACT_RE = re.compile(r"json_extract\(\s*([^,]+?)\s*,\s*'\$\.([^']+)'\s*\)", re.IGNORECASE)
_JSON_LEN_RE = re.compile(r"json_array_length\(\s*([^)]+?)\s*\)", re.IGNORECASE)
_JSON_EACH_RE = re.compile(r"json_each\(\s*([^)]+?)\s*\)\s+AS\s+(\w+)", re.IGNORECASE)
_AUTOINC_RE = re.compile(r"\bAUTOINCREMENT\b", re.IGNORECASE)
_SERIAL_RE = re.compile(r"\bINTEGER\s+PRIMARY\s+KEY\b", re.IGNORECASE)
_ROWID_RE = re.compile(r"\browid\b", re.IGNORECASE)
_CHAR_FN_RE = re.compile(r"\bchar\(\s*(\d+)\s*\)", re.IGNORECASE)  # SQLite char(10) fn -> PG chr(10)
_SCHEMA_PREFIX_RE = re.compile(r"\b(?:main|temp)\.", re.IGNORECASE)
_TABLE_INFO_RE = re.compile(r"^\s*PRAGMA\s+table_info\(\s*['\"]?(\w+)['\"]?\s*\)\s*;?\s*$", re.IGNORECASE)
_LIKE_RE = re.compile(r"(?<!I)\bLIKE\b", re.IGNORECASE)
_CREATE_VIEW_RE = re.compile(r"CREATE\s+(TEMP\s+)?VIEW\s+IF\s+NOT\s+EXISTS", re.IGNORECASE)
_CHAR_FN_RE = re.compile(r"\bchar\(\s*(\d+)\s*\)", re.IGNORECASE)


def _dialect(sql: str) -> str:
    """Rewrite SQLite-specific SQL into Postgres equivalents (PG path only)."""
    if "main." in sql.lower() or "temp." in sql.lower():
        sql = _SCHEMA_PREFIX_RE.sub("", sql)  # SQLite schema-qualifiers don't exist on PG
    if "VIEW" in sql.upper() and "IF NOT EXISTS" in sql.upper():
        sql = _CREATE_VIEW_RE.sub(
            lambda mm: "CREATE OR REPLACE " + ("TEMP VIEW" if mm.group(1) else "VIEW"), sql
        )
    if "json_valid" in sql:
        sql = _CHECK_JSON_RE.sub("", sql)
    if "CURRENT_TIMESTAMP" in sql.upper():
        sql = _CURRENT_TS_RE.sub(_PG_NOW_TEXT, sql)
    if "json_each" in sql:
        # SQLite table-valued json_each(col) AS x  ->  PG set-returning function.
        # ::text first so it works whether col is a text column or already jsonb.
        sql = _JSON_EACH_RE.sub(r"jsonb_array_elements(NULLIF((\1)::text,'')::jsonb) AS \2(value)", sql)
    if "json_extract" in sql:
        # json_extract(col,'$.key') -> (NULLIF(col::text,'')::jsonb ->> 'key')
        sql = _JSON_EXTRACT_RE.sub(r"(NULLIF((\1)::text,'')::jsonb ->> '\2')", sql)
    if "json_array_length" in sql:
        sql = _JSON_LEN_RE.sub(r"COALESCE(jsonb_array_length(NULLIF((\1)::text,'')::jsonb),0)", sql)
    if "char(" in sql.lower():
        sql = _CHAR_FN_RE.sub(r"chr(\1)", sql)
    if "PRIMARY KEY" in sql.upper() and "INTEGER" in sql.upper():
        sql = _SERIAL_RE.sub("BIGSERIAL PRIMARY KEY", sql)
    if "AUTOINCREMENT" in sql.upper():
        sql = _AUTOINC_RE.sub("", sql)
    if "LIKE" in sql.upper():
        # SQLite LIKE is case-insensitive by default; ILIKE preserves that on PG.
        sql = _LIKE_RE.sub("ILIKE", sql)
    if "rowid" in sql.lower():
        sql = _ROWID_RE.sub("ctid", sql)  # SQLite implicit rowid -> PG physical ctid
    if "char(" in sql.lower():
        sql = _CHAR_FN_RE.sub(r"chr(\1)", sql)  # SQLite char(10) function -> PG chr(10)
    return sql


EXAMPLE_PATH = ROOT / "runtime" / "suite-db.example.json"


def config() -> dict[str, Any]:
    # The live switch is runtime/suite-db.json. If it's missing (fresh checkout/deploy),
    # seed it from the tracked template so the app still starts deterministically.
    if not CONFIG_PATH.exists() and EXAMPLE_PATH.exists():
        CONFIG_PATH.write_text(EXAMPLE_PATH.read_text())
    cfg = json.loads(CONFIG_PATH.read_text())
    pg = cfg.setdefault("postgres", {})
    if os.environ.get("SUITE_PG_HOST"):
        pg["host"] = os.environ["SUITE_PG_HOST"]
    if os.environ.get("SUITE_PG_PORT"):
        pg["port"] = int(os.environ["SUITE_PG_PORT"])
    if os.environ.get("SUITE_PG_DBNAME"):
        pg["dbname"] = os.environ["SUITE_PG_DBNAME"]
    if os.environ.get("SUITE_PG_USER"):
        pg["user"] = os.environ["SUITE_PG_USER"]
    if os.environ.get("SUITE_PG_PASSWORD") is not None:
        pg["password"] = os.environ["SUITE_PG_PASSWORD"]
    return cfg


def engine() -> str:
    return (config().get("engine") or "sqlite").lower()


def is_postgres() -> bool:
    return engine() == "postgres"


# --------------------------------------------------------------------------- #
# Postgres shim                                                               #
# --------------------------------------------------------------------------- #
def _translate(sql: str, params: Any) -> tuple[str, Any]:
    """Rewrite SQLite SQL/params into psycopg2 form."""
    m = _TABLE_INFO_RE.match(sql)
    if m:
        # PRAGMA table_info(t) -> rows shaped (cid, name, type, notnull, dflt, pk)
        return (
            "SELECT (ordinal_position-1) AS cid, column_name AS name, data_type AS type, "
            "CASE WHEN is_nullable='NO' THEN 1 ELSE 0 END AS notnull, "
            "column_default AS dflt_value, 0 AS pk "
            "FROM information_schema.columns "
            f"WHERE table_name='{m.group(1)}' AND table_schema = ANY(current_schemas(true)) "
            "ORDER BY ordinal_position",
            None,
        )
    if _PRAGMA_RE.match(sql):
        return "SELECT 1", None  # PRAGMA journal_mode/busy_timeout etc. are no-ops on PG
    # Substitute params FIRST (so dialect rewrites that introduce ':' / '%' — e.g. the
    # to_char(...'HH24:MI:SS') CURRENT_TIMESTAMP replacement — aren't mis-read as params),
    # THEN apply the SQLite->PG dialect fixups.
    if isinstance(params, dict):
        sql = _NAMED_RE.sub(r"%(\1)s", sql.replace("%", "%%"))
        return _dialect(sql), params
    if params is None or params == ():
        return _dialect(sql), (None if params is None else ())
    sql = sql.replace("%", "%%").replace("?", "%s")
    return _dialect(sql), tuple(params)


class _PgCursor:
    """Iterable cursor; rows are psycopg2 DictRow (support row[0] and row['c'])."""

    def __init__(self, cur: Any) -> None:
        self._cur = cur

    def __iter__(self):
        return iter(self._cur)

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    @property
    def lastrowid(self):  # not used by the app on the PG path
        return None


class PgConnection:
    """sqlite3.Connection look-alike backed by psycopg2."""

    def __init__(self, pg: dict[str, Any]) -> None:
        import psycopg2
        from psycopg2.extras import DictCursor

        self._conn = psycopg2.connect(
            host=pg["host"], port=pg["port"], dbname=pg["dbname"],
            user=pg["user"], password=pg.get("password") or None,
            cursor_factory=DictCursor,
        )
        self._conn.autocommit = False
        self.row_factory = None  # callers set this to sqlite3.Row; harmless here

    def execute(self, sql: str, params: Any = None) -> _PgCursor:
        tsql, tparams = _translate(sql, params)
        cur = self._conn.cursor()
        cur.execute(tsql, tparams)
        return _PgCursor(cur)

    def executemany(self, sql: str, seq) -> _PgCursor:
        rows = list(seq)
        cur = self._conn.cursor()
        if not rows:
            return _PgCursor(cur)
        if isinstance(rows[0], dict):
            tsql, _ = _translate(sql, rows[0])  # named ':x' -> '%(x)s'
            cur.executemany(tsql, rows)
        else:
            tsql, _ = _translate(sql, (1,))  # positional '?' -> '%s'
            cur.executemany(tsql, [tuple(x) for x in rows])
        return _PgCursor(cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        if not self._conn.closed:
            self._conn.close()

    def __enter__(self) -> "PgConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        self.close()  # mirror ClosingConnection: close on exit
        return False


def connect_postgres() -> PgConnection:
    return PgConnection(config()["postgres"])


# Errors to catch regardless of engine (so `except DB_ERROR:` works on both).
def db_errors() -> tuple[type[BaseException], ...]:
    errs: list[type[BaseException]] = [sqlite3.Error]
    try:
        import psycopg2
        errs.append(psycopg2.Error)
    except Exception:
        pass
    return tuple(errs)
