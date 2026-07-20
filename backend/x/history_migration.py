"""Migrate immutable Twit post/comment versions into PostgreSQL X detail.

The SQLite database is opened immutable and read-only.  Product Fathers are
not created here: every source version must resolve to an existing x Child and
its existing palimpsest Father before anything can be inserted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from backend.db.connection import connect
from backend.db.ids import stable_uuid


ROW_HASH_CONTRACT = "x-sqlite-source-row-v1"
MIGRATION_LOCK = "suite:x-source-history-migration"


class XHistoryMigrationError(RuntimeError):
    """The source snapshot or PostgreSQL destination violated the contract."""


@dataclass(frozen=True)
class ParentIdentity:
    row_type_registry_id: UUID
    source_lane_registry_id: UUID
    palimpsest_id: UUID


@dataclass(frozen=True)
class SourceVersion:
    x_source_version_id: UUID
    parent_source_record_id: str
    source_kind: str
    source_entity_stable_id: str
    source_entity_rowid: int
    source_version_rowid: int
    version_hash: str
    observed_at: datetime
    source_event_at: datetime | None
    source_event_at_text: str
    source_url: str
    author_handle: str
    author_name: str
    text_content: str | None
    stats_json_text: str | None
    raw_payload_text: str
    source_method: str
    source_row_sha256: str
    raw_payload_sha256: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_hash(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _timestamp(value: Any, *, required: bool, field: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        if required:
            raise XHistoryMigrationError(f"{field} is missing")
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise XHistoryMigrationError(f"{field} is not an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise XHistoryMigrationError(f"{field} has no timezone")
    return parsed.astimezone(UTC)


def open_source(path: Path) -> sqlite3.Connection:
    resolved = path.expanduser().resolve(strict=True)
    connection = sqlite3.connect(
        f"file:{resolved.as_posix()}?immutable=1",
        uri=True,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    check = connection.execute("PRAGMA quick_check").fetchone()
    if check is None or str(check[0]) != "ok":
        connection.close()
        raise XHistoryMigrationError("Twit SQLite snapshot failed quick_check")
    return connection


def _source_version(payload: Mapping[str, Any]) -> SourceVersion:
    kind = str(payload["source_kind"])
    stable_id = str(payload["source_entity_stable_id"] or "").strip()
    parent_id = str(payload["parent_source_record_id"] or "").strip()
    version_hash = str(payload["version_hash"] or "").strip().lower()
    raw_payload = str(payload["raw_payload_text"])
    if kind not in {"post", "comment"}:
        raise XHistoryMigrationError(f"unsupported X source kind: {kind}")
    if not stable_id or not parent_id:
        raise XHistoryMigrationError("X source identity is empty")
    if len(version_hash) != 64 or any(ch not in "0123456789abcdef" for ch in version_hash):
        raise XHistoryMigrationError("X version_hash is not lowercase SHA-256")
    event_text = str(payload.get("source_event_at_text") or "").strip()
    stable_payload = {
        "contract": ROW_HASH_CONTRACT,
        "parent_source_record_id": parent_id,
        "source_kind": kind,
        "source_entity_stable_id": stable_id,
        "version_hash": version_hash,
        "observed_at": str(payload["observed_at"]),
        "source_event_at_text": event_text,
        "source_url": str(payload.get("source_url") or ""),
        "author_handle": str(payload.get("author_handle") or ""),
        "author_name": str(payload.get("author_name") or ""),
        "text_content": payload.get("text_content"),
        "stats_json_text": payload.get("stats_json_text"),
        "raw_payload_text": raw_payload,
        "source_method": str(payload.get("source_method") or ""),
    }
    return SourceVersion(
        x_source_version_id=stable_uuid("x.source.version", kind, stable_id, version_hash),
        parent_source_record_id=parent_id,
        source_kind=kind,
        source_entity_stable_id=stable_id,
        source_entity_rowid=int(payload["source_entity_rowid"]),
        source_version_rowid=int(payload["source_version_rowid"]),
        version_hash=version_hash,
        observed_at=_timestamp(payload["observed_at"], required=True, field="observed_at"),  # type: ignore[arg-type]
        source_event_at=_timestamp(event_text, required=False, field="source_event_at"),
        source_event_at_text=event_text,
        source_url=stable_payload["source_url"],
        author_handle=stable_payload["author_handle"],
        author_name=stable_payload["author_name"],
        text_content=payload.get("text_content"),
        stats_json_text=payload.get("stats_json_text"),
        raw_payload_text=raw_payload,
        source_method=stable_payload["source_method"],
        source_row_sha256=_canonical_hash(stable_payload),
        raw_payload_sha256=_sha256_text(raw_payload),
    )


def iter_source_versions(connection: sqlite3.Connection) -> Iterator[SourceVersion]:
    post_query = """
        SELECT 'post' AS source_kind,
               p.status_id AS parent_source_record_id,
               p.status_id AS source_entity_stable_id,
               p.id AS source_entity_rowid,
               pv.id AS source_version_rowid,
               pv.version_hash,
               pv.observed_at,
               pv.post_timestamp AS source_event_at_text,
               p.post_url AS source_url,
               p.author_handle,
               p.author_name,
               pv.text AS text_content,
               pv.stats_json AS stats_json_text,
               pv.raw_json AS raw_payload_text,
               COALESCE(pv.source, '') AS source_method
        FROM post_versions pv
        JOIN posts p ON p.id = pv.post_id
        ORDER BY pv.id
    """
    comment_query = """
        SELECT 'comment' AS source_kind,
               p.status_id AS parent_source_record_id,
               c.reply_hash AS source_entity_stable_id,
               c.id AS source_entity_rowid,
               cv.id AS source_version_rowid,
               cv.version_hash,
               cv.observed_at,
               cv.comment_timestamp AS source_event_at_text,
               COALESCE(c.comment_url, '') AS source_url,
               c.author_handle,
               c.author_name,
               cv.text AS text_content,
               NULL AS stats_json_text,
               cv.raw_json AS raw_payload_text,
               COALESCE(cv.source, '') AS source_method
        FROM comment_versions cv
        JOIN comments c ON c.id = cv.comment_id
        JOIN posts p ON p.id = c.parent_post_id
        ORDER BY cv.id
    """
    for query in (post_query, comment_query):
        for row in connection.execute(query):
            yield _source_version(dict(row))


def _parent_identities(connection: Any) -> dict[str, ParentIdentity]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (source_record_id)
                   source_record_id, row_type_registry_id,
                   source_lane_registry_id, palimpsest_id
            FROM x
            ORDER BY source_record_id, source_version DESC
            """
        )
        rows = cursor.fetchall()
    return {
        str(row[0]): ParentIdentity(
            row_type_registry_id=UUID(str(row[1])),
            source_lane_registry_id=UUID(str(row[2])),
            palimpsest_id=UUID(str(row[3])),
        )
        for row in rows
    }


INSERT_SQL = """
    INSERT INTO x_source_versions(
        x_source_version_id, row_type_registry_id, source_lane_registry_id,
        palimpsest_id, parent_source_record_id, source_kind,
        source_entity_stable_id, source_entity_rowid, source_version_rowid,
        version_hash, observed_at, source_event_at, source_event_at_text,
        source_url, author_handle, author_name, text_content, stats_json_text,
        raw_payload_text, source_method, source_database_sha256,
        source_row_sha256, raw_payload_sha256, migration_batch_id
    ) VALUES %s
    ON CONFLICT (x_source_version_id) DO NOTHING
    RETURNING x_source_version_id
"""


def _insert_values(
    row: SourceVersion,
    parent: ParentIdentity,
    source_database_sha256: str,
    migration_batch_id: UUID,
) -> tuple[Any, ...]:
    return (
        row.x_source_version_id,
        parent.row_type_registry_id,
        parent.source_lane_registry_id,
        parent.palimpsest_id,
        row.parent_source_record_id,
        row.source_kind,
        row.source_entity_stable_id,
        row.source_entity_rowid,
        row.source_version_rowid,
        row.version_hash,
        row.observed_at,
        row.source_event_at,
        row.source_event_at_text,
        row.source_url,
        row.author_handle,
        row.author_name,
        row.text_content,
        row.stats_json_text,
        row.raw_payload_text,
        row.source_method,
        source_database_sha256,
        row.source_row_sha256,
        row.raw_payload_sha256,
        migration_batch_id,
    )


def migrate_history(
    *,
    sqlite_path: Path,
    dsn: str,
    apply: bool,
    page_size: int = 250,
) -> dict[str, Any]:
    try:
        from psycopg2.extras import execute_values
    except ImportError as exc:  # pragma: no cover - runtime dependency
        raise RuntimeError("psycopg2 is required") from exc

    source_database_sha256 = _sha256_file(sqlite_path)
    migration_batch_id = stable_uuid("x.source.history.batch", source_database_sha256)
    source = open_source(sqlite_path)
    destination = connect(dsn)
    inserted = 0
    try:
        destination.set_session(isolation_level="REPEATABLE READ", readonly=False, autocommit=False)
        with destination.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (MIGRATION_LOCK,),
            )
            cursor.execute("SELECT to_regclass('public.x_source_versions')")
            if cursor.fetchone()[0] is None:
                raise XHistoryMigrationError("migration 0028_x_source_versions is not applied")

        parents = _parent_identities(destination)
        expected: dict[UUID, tuple[str, str, UUID]] = {}
        source_counts = {"post": 0, "comment": 0}
        unmatched_parent_ids: set[str] = set()
        duplicate_identities: list[str] = []
        for row in iter_source_versions(source):
            source_counts[row.source_kind] += 1
            parent = parents.get(row.parent_source_record_id)
            if parent is None:
                unmatched_parent_ids.add(row.parent_source_record_id)
                continue
            identity = (row.source_row_sha256, row.version_hash, parent.palimpsest_id)
            prior = expected.get(row.x_source_version_id)
            if prior is not None and prior != identity:
                duplicate_identities.append(str(row.x_source_version_id))
            expected[row.x_source_version_id] = identity

        if unmatched_parent_ids or duplicate_identities:
            destination.rollback()
            return {
                "ok": False,
                "applied": False,
                "source_database_sha256": source_database_sha256,
                "source_counts": source_counts,
                "expected_versions": len(expected),
                "unmatched_parent_count": len(unmatched_parent_ids),
                "unmatched_parent_ids": sorted(unmatched_parent_ids),
                "duplicate_identity_count": len(duplicate_identities),
                "duplicate_identity_ids": sorted(duplicate_identities)[:100],
            }

        if apply:
            source.close()
            source = open_source(sqlite_path)
            batch: list[tuple[Any, ...]] = []
            with destination.cursor() as cursor:
                for row in iter_source_versions(source):
                    batch.append(
                        _insert_values(
                            row,
                            parents[row.parent_source_record_id],
                            source_database_sha256,
                            migration_batch_id,
                        )
                    )
                    if len(batch) >= page_size:
                        execute_values(cursor, INSERT_SQL, batch, page_size=page_size)
                        inserted += len(cursor.fetchall())
                        batch.clear()
                if batch:
                    execute_values(cursor, INSERT_SQL, batch, page_size=page_size)
                    inserted += len(cursor.fetchall())

        with destination.cursor() as cursor:
            cursor.execute(
                """
                SELECT x_source_version_id, source_row_sha256::text,
                       version_hash::text, palimpsest_id, source_kind
                FROM x_source_versions
                """
            )
            destination_rows = cursor.fetchall()
        actual = {
            UUID(str(row[0])): (str(row[1]), str(row[2]), UUID(str(row[3])))
            for row in destination_rows
        }
        missing = sorted(str(value) for value in expected.keys() - actual.keys())
        extra = sorted(str(value) for value in actual.keys() - expected.keys())
        mismatched = sorted(
            str(key)
            for key in expected.keys() & actual.keys()
            if expected[key] != actual[key]
        )
        destination_counts = {"post": 0, "comment": 0}
        for row in destination_rows:
            destination_counts[str(row[4])] += 1
        ok = not missing and not mismatched and len(expected) == sum(source_counts.values())
        result = {
            "ok": ok,
            "applied": bool(apply and ok),
            "source_database_sha256": source_database_sha256,
            "migration_batch_id": str(migration_batch_id),
            "source_counts": source_counts,
            "expected_versions": len(expected),
            "inserted": inserted,
            "idempotent_existing": len(expected) - inserted,
            "destination_counts": destination_counts,
            "destination_total": len(destination_rows),
            "unmatched_parent_count": 0,
            "missing_count": len(missing),
            "mismatched_count": len(mismatched),
            "historical_only_count": len(extra),
            "missing_ids": missing[:100],
            "mismatched_ids": mismatched[:100],
            "historical_only_ids": extra[:100],
            "source_sqlite_modified": False,
            "new_product_fathers_created": 0,
        }
        if apply and ok:
            destination.commit()
        else:
            destination.rollback()
        return result
    except Exception:
        destination.rollback()
        raise
    finally:
        source.close()
        destination.close()


def _dsn(value: str) -> str:
    resolved = value.strip() or os.environ.get("SUITE_DATABASE_URL", "").strip()
    if not resolved:
        raise SystemExit("--dsn or SUITE_DATABASE_URL is required")
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite-path", required=True)
    parser.add_argument("--dsn", default="")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    result = migrate_history(
        sqlite_path=Path(args.sqlite_path),
        dsn=_dsn(args.dsn),
        apply=bool(args.apply),
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
