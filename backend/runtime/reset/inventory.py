"""Read-only PostgreSQL and filesystem inventory for a destructive reset."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from pathlib import Path
from typing import Any, Iterable

from backend.db.connection import connect

from .util import sha256_file, sha256_json


def _rows(cursor: Any, query: str, parameters: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    from psycopg2.extras import RealDictCursor

    with cursor.connection.cursor(cursor_factory=RealDictCursor) as selected:
        selected.execute(query, parameters)
        return [dict(row) for row in selected.fetchall()]


def database_inventory(dsn: str) -> dict[str, Any]:
    """Return exact public-table counts plus catalog evidence without row contents."""

    from psycopg2 import sql

    connection = connect(dsn)
    connection.set_session(readonly=True, autocommit=False)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT current_database(), current_user,
                       pg_database_size(current_database()),
                       current_setting('server_version'),
                       current_setting('server_version_num')::integer
                """
            )
            database, user, database_bytes, server_version, server_version_num = cursor.fetchone()
            cursor.execute(
                """
                SELECT rolcreatedb OR rolsuper
                FROM pg_roles
                WHERE rolname = current_user
                """
            )
            can_create_database = bool(cursor.fetchone()[0])

            tables = _rows(
                cursor,
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """,
            )
            table_rows: list[dict[str, Any]] = []
            for item in tables:
                table = str(item["table_name"])
                cursor.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
                row_count = int(cursor.fetchone()[0])
                cursor.execute(
                    """
                    SELECT pg_total_relation_size(%s::regclass),
                           pg_relation_size(%s::regclass)
                    """,
                    (f"public.{table}", f"public.{table}"),
                )
                total_bytes, heap_bytes = cursor.fetchone()
                table_rows.append(
                    {
                        "table": table,
                        "row_count": row_count,
                        "total_bytes": int(total_bytes),
                        "heap_bytes": int(heap_bytes),
                    }
                )

            columns = _rows(
                cursor,
                """
                SELECT cls.relname AS table_name,
                       attr.attnum AS ordinal_position,
                       attr.attname AS column_name,
                       format_type(attr.atttypid, attr.atttypmod) AS data_type,
                       attr.attnotnull AS not_null,
                       pg_get_expr(def.adbin, def.adrelid) AS default_expression
                FROM pg_class AS cls
                JOIN pg_namespace AS ns ON ns.oid = cls.relnamespace
                JOIN pg_attribute AS attr ON attr.attrelid = cls.oid
                LEFT JOIN pg_attrdef AS def
                  ON def.adrelid = cls.oid AND def.adnum = attr.attnum
                WHERE ns.nspname = 'public'
                  AND cls.relkind IN ('r', 'p')
                  AND attr.attnum > 0
                  AND NOT attr.attisdropped
                ORDER BY cls.relname, attr.attnum
                """,
            )
            constraints = _rows(
                cursor,
                """
                SELECT cls.relname AS table_name,
                       con.conname AS constraint_name,
                       con.contype AS constraint_type,
                       pg_get_constraintdef(con.oid, true) AS definition
                FROM pg_constraint AS con
                JOIN pg_class AS cls ON cls.oid = con.conrelid
                JOIN pg_namespace AS ns ON ns.oid = cls.relnamespace
                WHERE ns.nspname = 'public'
                ORDER BY cls.relname, con.conname
                """,
            )
            indexes = _rows(
                cursor,
                """
                SELECT tablename AS table_name, indexname AS index_name, indexdef AS definition
                FROM pg_indexes
                WHERE schemaname = 'public'
                ORDER BY tablename, indexname
                """,
            )
            extensions = _rows(
                cursor,
                """
                SELECT extname AS name, extversion AS version
                FROM pg_extension
                ORDER BY extname
                """,
            )
            active_connections = _rows(
                cursor,
                """
                SELECT pid, usename, application_name, client_addr::text,
                       state, backend_type, backend_start
                FROM pg_stat_activity
                WHERE datname = current_database() AND pid <> pg_backend_pid()
                ORDER BY pid
                """,
            )
            databases = _rows(
                cursor,
                """
                SELECT datname AS name, pg_database_size(datname) AS bytes
                FROM pg_database
                WHERE datallowconn
                ORDER BY datname
                """,
            )
        connection.rollback()
    finally:
        connection.close()

    schema_catalog = {
        "columns": columns,
        "constraints": constraints,
        "indexes": indexes,
        "extensions": extensions,
    }
    row_counts = [{"table": row["table"], "row_count": row["row_count"]} for row in table_rows]
    return {
        "database": str(database),
        "user": str(user),
        "database_bytes": int(database_bytes),
        "server_version": str(server_version),
        "server_version_num": int(server_version_num),
        "can_create_database": can_create_database,
        "tables": table_rows,
        "row_count_fingerprint": sha256_json(row_counts),
        "schema_catalog": schema_catalog,
        "schema_fingerprint": sha256_json(schema_catalog),
        "active_connections": active_connections,
        "databases": databases,
    }


def _display(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def file_evidence(path: Path, root: Path, *, content_hash: bool = True) -> dict[str, Any]:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"path": _display(path, root), "exists": False}
    kind = (
        "symlink"
        if stat.S_ISLNK(info.st_mode)
        else "file"
        if stat.S_ISREG(info.st_mode)
        else "directory"
        if stat.S_ISDIR(info.st_mode)
        else "other"
    )
    result: dict[str, Any] = {
        "path": _display(path, root),
        "exists": True,
        "kind": kind,
        "bytes": int(info.st_size),
        "mode": f"{stat.S_IMODE(info.st_mode):04o}",
        "mtime_ns": int(info.st_mtime_ns),
    }
    if content_hash and kind == "file":
        result.update(hash_kind="content-sha256", sha256=sha256_file(path))
    elif kind == "symlink":
        target = os.readlink(path)
        result.update(hash_kind="symlink-target-sha256", sha256=hashlib.sha256(target.encode()).hexdigest())
    return result


def directory_evidence(path: Path, root: Path) -> dict[str, Any]:
    """Hash path/size/mode/mtime metadata without reading multi-gigabyte source contents."""

    if not path.exists():
        return {"path": _display(path, root), "exists": False}
    if not path.is_dir() or path.is_symlink():
        return file_evidence(path, root)
    digest = hashlib.sha256()
    file_count = 0
    directory_count = 1
    symlink_count = 0
    total_bytes = 0
    for current, directories, files in os.walk(path, topdown=True, followlinks=False):
        directories.sort()
        files.sort()
        base = Path(current)
        safe_directories: list[str] = []
        for name in directories:
            child = base / name
            detail = child.lstat()
            relative = child.relative_to(path).as_posix()
            if child.is_symlink():
                symlink_count += 1
                target_hash = hashlib.sha256(os.readlink(child).encode()).hexdigest()
                digest.update(f"L\0{relative}\0{target_hash}\n".encode())
            else:
                directory_count += 1
                digest.update(
                    f"D\0{relative}\0{stat.S_IMODE(detail.st_mode):04o}\0{detail.st_mtime_ns}\n".encode()
                )
                safe_directories.append(name)
        directories[:] = safe_directories
        for name in files:
            child = base / name
            detail = child.lstat()
            relative = child.relative_to(path).as_posix()
            if child.is_symlink():
                symlink_count += 1
                target_hash = hashlib.sha256(os.readlink(child).encode()).hexdigest()
                digest.update(f"L\0{relative}\0{target_hash}\n".encode())
                continue
            if not stat.S_ISREG(detail.st_mode):
                digest.update(f"O\0{relative}\0{stat.S_IMODE(detail.st_mode):04o}\n".encode())
                continue
            file_count += 1
            total_bytes += int(detail.st_size)
            digest.update(
                f"F\0{relative}\0{detail.st_size}\0{stat.S_IMODE(detail.st_mode):04o}"
                f"\0{detail.st_mtime_ns}\n".encode()
            )
    return {
        "path": _display(path, root),
        "exists": True,
        "kind": "directory",
        "bytes": total_bytes,
        "file_count": file_count,
        "directory_count": directory_count,
        "symlink_count": symlink_count,
        "hash_kind": "path-size-mode-mtime-sha256",
        "sha256": digest.hexdigest(),
    }


def _sqlite_table_counts(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    quoted = path.resolve().as_posix().replace("?", "%3f").replace("#", "%23")
    try:
        connection = sqlite3.connect(f"file:{quoted}?mode=ro&immutable=1", uri=True, timeout=1)
    except sqlite3.Error as exc:
        return [], str(exc)
    rows: list[dict[str, Any]] = []
    error: str | None = None
    try:
        names = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        for name in names:
            safe = name.replace('"', '""')
            try:
                count = int(connection.execute(f'SELECT count(*) FROM "{safe}"').fetchone()[0])
                rows.append({"table": name, "row_count": count})
            except sqlite3.Error as exc:
                rows.append({"table": name, "row_count": None, "error": str(exc)})
    except sqlite3.Error as exc:
        error = str(exc)
    finally:
        connection.close()
    return rows, error


def sqlite_evidence(paths: Iterable[Path], root: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for base in paths:
        if not base.exists():
            continue
        candidates = [base] if base.is_file() else sorted(
            item
            for item in base.rglob("*")
            if item.is_file() and item.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
        )
        for path in candidates:
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            evidence = file_evidence(path, root)
            if int(evidence.get("bytes", 0)) == 0:
                evidence.update(sqlite=True, tables=[], row_count_total=0)
            else:
                tables, error = _sqlite_table_counts(path)
                evidence.update(
                    sqlite=error is None,
                    tables=tables,
                    row_count_total=sum(int(row["row_count"] or 0) for row in tables),
                )
                if error:
                    evidence["sqlite_error"] = error
            result.append(evidence)
    return sorted(result, key=lambda item: str(item["path"]))


def _file_manifest(directory: Path, root: Path) -> list[dict[str, Any]]:
    if not directory.is_dir():
        return []
    return [file_evidence(path, root) for path in sorted(directory.rglob("*")) if path.is_file()]


def filesystem_inventory(root: Path) -> dict[str, Any]:
    configured_repository_sources = [
        Path(value).expanduser().resolve()
        for value in (
            os.environ.get("SUITE_REPOSITORY_ARCHIVE_ROOT", "").strip(),
            os.environ.get("SUITE_LEGACY_REPOSITORY_ROOT", "").strip(),
        )
        if value
    ]
    raw_sources = [
        root / "data/children/x",
        root / "data/children/media",
        root / "data/children/meetings",
        root / "data/children/communications",
        root / "data/children/gmail",
        *configured_repository_sources,
        Path.home() / ".codex/sessions",
        Path.home() / ".codex/archived_sessions",
        Path.home() / ".claude/projects",
    ]
    deletion_roots = [
        root / "data/archive",
        root / "data/exports",
        root / "data/father/rag",
        root / "runtime/db",
        root / "runtime/events",
        root / "annotation",
        root / "agent-ops/rescue",
    ]
    secret_files = []
    secrets_root = root / "runtime/secrets"
    if secrets_root.is_dir():
        secret_files.extend(path for path in sorted(secrets_root.rglob("*")) if path.is_file())
    secret_files.extend(
        path
        for path in (
            root / "data/children/communications/matrix/matrix-signing-key.key",
            root / "data/children/communications/matrix/homeserver.yaml",
        )
        if path.is_file()
    )
    credentials: list[dict[str, Any]] = []
    for path in secret_files:
        evidence = file_evidence(path, root)
        residue = path.name in {"oauth-server.pid", "oauth-server.log"}
        evidence.update(
            classification="runtime-residue" if residue else "credential-or-provider-config",
            preserve_in_place=not residue,
            permissions_private=(int(str(evidence["mode"]), 8) & 0o077) == 0,
            contents_recorded=False,
        )
        credentials.append(evidence)

    sqlite_roots = [
        root / "data/children/x/runtime/db",
        root / "data/archive",
        root / "runtime/db",
        root / "data/father/rag",
        root,
        root / "agent-ops",
    ]
    exports = _file_manifest(root / "data/exports", root)
    result = {
        "raw_sources_preserved_in_place": [directory_evidence(path, root) for path in raw_sources],
        "task16_file_deletion_candidates": [directory_evidence(path, root) for path in deletion_roots],
        "exports_excluded_from_import": exports,
        "ai_chat_files_excluded_from_import": _file_manifest(root / "data/children/aichats", root),
        "sqlite_stores_not_imported": sqlite_evidence(sqlite_roots, root),
        "credential_evidence": credentials,
    }
    result["inventory_hash"] = sha256_json(result)
    return result


def credential_fingerprint(filesystem: dict[str, Any]) -> str:
    rows = [
        {
            "path": row.get("path"),
            "exists": row.get("exists"),
            "bytes": row.get("bytes"),
            "mode": row.get("mode"),
            "sha256": row.get("sha256"),
            "preserve_in_place": row.get("preserve_in_place"),
        }
        for row in filesystem.get("credential_evidence", [])
    ]
    return sha256_json(rows)
