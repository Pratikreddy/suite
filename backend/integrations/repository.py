"""PostgreSQL receipts and safe generated-tree replacement.

Callers pass one connection.  Files are rendered in a sibling staging folder
and only the configured managed folder can be exchanged.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from backend.db.ids import stable_uuid

from .contracts import (
    ExportedFile,
    IntegrationConflict,
    IntegrationContractError,
    canonical_json,
    safe_join,
    sha256_bytes,
    sha256_json,
    validate_idempotency_key,
)


LANE_REGISTRY_IDS = {
    "obsidian": uuid.UUID("8c5be089-835c-50e8-b872-1a7528cd423c"),
    "pratikr_public_export": uuid.UUID("db8f3759-a82e-5069-b2a1-8e47c5d8fc2d"),
}

_LOCAL_PATH = re.compile(
    r"(?:file:|~[/\\]|/(?:Users|home|private|tmp|var|opt|etc)/|[A-Za-z]:[/\\])",
    re.IGNORECASE,
)


def _db_helpers():
    try:
        from psycopg2.extras import Json, RealDictCursor
    except ImportError as exc:  # pragma: no cover - environment failure
        raise RuntimeError("psycopg2 is required for integration receipts") from exc
    return Json, RealDictCursor


def _mapping(row: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, uuid.UUID):
            result[key] = str(value)
        elif isinstance(value, datetime):
            result[key] = value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        else:
            result[key] = value
    return result


def export_id(lane: str, idempotency_key: str) -> uuid.UUID:
    validate_idempotency_key(idempotency_key)
    if lane not in LANE_REGISTRY_IDS:
        raise IntegrationContractError("unsupported consumption lane")
    return stable_uuid("consumption.export", lane, idempotency_key)


def lock_lane(conn: Any, lane: str) -> None:
    """Serialize one lane while keeping unrelated exports independent."""

    if lane not in LANE_REGISTRY_IDS:
        raise IntegrationContractError("unsupported consumption lane")
    key = int.from_bytes(LANE_REGISTRY_IDS[lane].bytes[:8], "big", signed=True)
    with conn.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (key,))


def safe_failure_detail(value: Any, limit: int = 500) -> str:
    text = str(value or "").replace("\x00", " ")
    return _LOCAL_PATH.sub("[local-path-redacted]", text)[:limit]


def approved_attachment_files(
    fathers: Sequence[Mapping[str, Any]],
    approved_roots: Sequence[Path],
    *,
    public_only: bool,
    max_file_bytes: int = 25_000_000,
    max_total_bytes: int = 250_000_000,
) -> tuple[ExportedFile, ...]:
    """Copy only explicit, regular-file attachments inside configured roots."""

    roots = tuple(root.resolve(strict=True) for root in approved_roots if root.is_dir())
    if not roots:
        raise IntegrationConflict("media_roots_unconfigured", "approved media roots are unavailable")
    result: list[ExportedFile] = []
    seen: set[str] = set()
    total = 0
    for father in fathers:
        metadata = father.get("metadata") if isinstance(father.get("metadata"), Mapping) else {}
        containers = [father.get("links"), metadata.get("attachments")]
        for container in containers:
            rows = container if isinstance(container, list) else []
            for row in rows:
                if not isinstance(row, Mapping):
                    continue
                if public_only and row.get("public_approved") is not True:
                    continue
                raw = next(
                    (row.get(key) for key in ("media_path", "attachment_path", "local_path", "path") if row.get(key)),
                    None,
                )
                if not isinstance(raw, str) or not Path(raw).expanduser().is_absolute():
                    continue
                candidate = Path(raw).expanduser()
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                resolved = candidate.resolve(strict=True)
                if not any(resolved.is_relative_to(root) for root in roots):
                    continue
                size = resolved.stat().st_size
                if size > max_file_bytes or total + size > max_total_bytes:
                    raise IntegrationConflict("media_limit_exceeded", "approved media exceeds export limits")
                content = resolved.read_bytes()
                digest = sha256_bytes(content)
                if digest in seen:
                    continue
                seen.add(digest)
                total += len(content)
                suffix = resolved.suffix.lower() if re.fullmatch(r"\.[a-z0-9]{1,10}", resolved.suffix.lower()) else ""
                result.append(
                    ExportedFile(
                        relative_path=f"media/{digest}{suffix}",
                        content=content,
                        item_kind="approved_attachment",
                        palimpsest_id=str(father["palimpsest_id"]),
                        metadata={"original_suffix": suffix, "public_approved": public_only},
                    )
                )
    return tuple(result)


def father_state(conn: Any) -> dict[str, Any]:
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT state.generation AS source_father_generation,
                   max(father.updated_at) AS source_watermark,
                   count(father.*) FILTER (WHERE father.state = 'active') AS active_count
            FROM suite_father_search_state AS state
            LEFT JOIN palimpsest AS father ON TRUE
            WHERE state.singleton = TRUE
            GROUP BY state.generation
            """
        )
        row = cursor.fetchone()
    if row is None:
        raise IntegrationConflict("father_state_missing", "Father generation state is unavailable")
    return dict(row)


def fetch_active_fathers(conn: Any) -> tuple[dict[str, Any], ...]:
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, kind, title, summary, body_text,
                   state::text AS state, source_system, source_record_id,
                   source_uri, event_at, captured_at,
                   privacy_level::text AS privacy_level, content_hash::text,
                   tags, links, metadata, annotation
            FROM palimpsest
            WHERE state = 'active'
            ORDER BY palimpsest_id
            """
        )
        return tuple(dict(row) for row in cursor.fetchall())


def fetch_current_relationships(
    conn: Any,
    father_ids: Iterable[str],
) -> tuple[dict[str, Any], ...]:
    ids = [uuid.UUID(str(item)) for item in father_ids]
    if not ids:
        return ()
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT relationship_edge_id, relationship_stable_id,
                   relationship_type, direction::text AS direction,
                   from_palimpsest_id, to_palimpsest_id,
                   trust_state::text AS trust_state,
                   privacy_level::text AS privacy_level,
                   valid_from, valid_to, asserted_at, relationship_hash::text,
                   metadata
            FROM suite_current_relationship_edges
            WHERE from_palimpsest_id = ANY(%s)
              AND to_palimpsest_id = ANY(%s)
            ORDER BY relationship_stable_id, relationship_edge_id
            """,
            (ids, ids),
        )
        return tuple(dict(row) for row in cursor.fetchall())


def fetch_approved_public_fathers(
    conn: Any,
    kinds: Sequence[str],
) -> tuple[dict[str, Any], ...]:
    """Return only explicitly approved, accepted, public-safe Father truth."""

    if not kinds:
        return ()
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, kind, title, summary, body_text,
                   source_system, source_record_id, source_uri,
                   event_at, captured_at, content_hash::text,
                   tags, links, metadata, annotation
            FROM palimpsest
            WHERE state = 'active'
              AND privacy_level = 'public_safe'
              AND kind = ANY(%s)
              AND COALESCE(annotation ->> 'public_approved', 'false') = 'true'
              AND COALESCE(
                    NULLIF(annotation ->> 'trust_state', ''),
                    NULLIF(metadata ->> 'trust_state', ''),
                    NULLIF(metadata #>> '{model_gate,trust_state}', '')
                  ) IN ('accepted', 'verified', 'asserted')
            ORDER BY palimpsest_id
            """,
            (list(kinds),),
        )
        return tuple(dict(row) for row in cursor.fetchall())


def get_receipt_by_idempotency(
    conn: Any,
    lane: str,
    idempotency_key: str,
) -> dict[str, Any] | None:
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT * FROM consumption_export_receipts
            WHERE lane = %s AND idempotency_key = %s
            """,
            (lane, idempotency_key),
        )
        row = cursor.fetchone()
    return dict(row) if row else None


def get_receipt(conn: Any, receipt_id: str | uuid.UUID) -> dict[str, Any] | None:
    try:
        durable_id = uuid.UUID(str(receipt_id))
    except (TypeError, ValueError) as exc:
        raise IntegrationContractError("export_id must be a UUID") from exc
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT * FROM consumption_export_receipts WHERE export_id = %s",
            (durable_id,),
        )
        row = cursor.fetchone()
    return dict(row) if row else None


def receipt_response(row: Mapping[str, Any]) -> dict[str, Any]:
    safe = _mapping(row)
    return {
        "schema_version": str(safe["schema_version"]),
        "export_id": str(safe["export_id"]),
        "lane": str(safe["lane"]),
        "status": str(safe["status"]),
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "source_father_generation": int(safe["source_father_generation"]),
        "source_watermark": safe.get("source_watermark"),
        "manifest_hash": safe.get("manifest_hash"),
        "record_count": int(safe["record_count"]),
        "attachment_count": int(safe["attachment_count"]),
        "byte_count": int(safe["byte_count"]),
        "target_label": str(safe["target_label"]),
        "completed_at": safe.get("completed_at"),
        "failure_code": str(safe.get("failure_code") or ""),
        "failure_detail": str(safe.get("failure_detail") or ""),
    }


def latest_status(conn: Any, lane: str) -> dict[str, Any] | None:
    _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT receipt.*, checkpoint.generation AS checkpoint_generation
            FROM consumption_export_receipts AS receipt
            LEFT JOIN consumption_export_checkpoints AS checkpoint USING(lane)
            WHERE receipt.lane = %s
            ORDER BY receipt.completed_at DESC, receipt.export_id DESC
            LIMIT 1
            """,
            (lane,),
        )
        row = cursor.fetchone()
    return dict(row) if row else None


def assert_replay_matches(
    existing: Mapping[str, Any],
    request_hash: str,
    configuration_fingerprint: str,
) -> None:
    if str(existing["request_hash"]) != request_hash:
        raise IntegrationConflict(
            "idempotency_conflict", "idempotency key was already used for a different request"
        )
    if str(existing["configuration_fingerprint"]) != configuration_fingerprint:
        raise IntegrationConflict(
            "configuration_changed", "integration configuration changed since this request"
        )


def record_success(
    conn: Any,
    *,
    lane: str,
    durable_export_id: uuid.UUID,
    idempotency_key: str,
    request_hash: str,
    configuration_fingerprint: str,
    source_state: Mapping[str, Any],
    schema_version: str,
    target_label: str,
    manifest: Mapping[str, Any],
    files: Sequence[ExportedFile],
    record_count: int,
    attachment_count: int,
    started_at: datetime,
    completed_at: datetime,
) -> dict[str, Any]:
    Json, _ = _db_helpers()
    manifest_hash = sha256_json(manifest)
    byte_count = sum(item.byte_count for item in files)
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO consumption_export_receipts(
                export_id, lane, consumption_lane_registry_id,
                idempotency_key, request_hash, configuration_fingerprint,
                source_father_generation, source_watermark, status,
                schema_version, target_label, manifest_hash,
                record_count, attachment_count, byte_count,
                manifest, metadata, started_at, completed_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, 'succeeded',
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                durable_export_id,
                lane,
                LANE_REGISTRY_IDS[lane],
                idempotency_key,
                request_hash,
                configuration_fingerprint,
                source_state["source_father_generation"],
                source_state.get("source_watermark"),
                schema_version,
                target_label,
                manifest_hash,
                record_count,
                attachment_count,
                byte_count,
                Json(dict(manifest)),
                Json({"father_only": True, "generated_output_is_truth": False}),
                started_at,
                completed_at,
            ),
        )
        for ordinal, item in enumerate(files):
            cursor.execute(
                """
                INSERT INTO consumption_export_items(
                    export_id, ordinal, palimpsest_id, item_kind,
                    relative_path, content_hash, byte_count, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    durable_export_id,
                    ordinal,
                    uuid.UUID(item.palimpsest_id) if item.palimpsest_id else None,
                    item.item_kind,
                    item.relative_path,
                    item.content_hash,
                    item.byte_count,
                    Json(dict(item.metadata)),
                ),
            )
        cursor.execute(
            """
            INSERT INTO consumption_export_checkpoints(
                lane, consumption_lane_registry_id, generation, last_export_id,
                configuration_fingerprint, source_father_generation,
                source_watermark, manifest_hash, record_count,
                attachment_count, updated_at
            ) VALUES (%s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (lane) DO UPDATE SET
                generation = consumption_export_checkpoints.generation + 1,
                last_export_id = EXCLUDED.last_export_id,
                configuration_fingerprint = EXCLUDED.configuration_fingerprint,
                source_father_generation = EXCLUDED.source_father_generation,
                source_watermark = EXCLUDED.source_watermark,
                manifest_hash = EXCLUDED.manifest_hash,
                record_count = EXCLUDED.record_count,
                attachment_count = EXCLUDED.attachment_count,
                updated_at = EXCLUDED.updated_at
            """,
            (
                lane,
                LANE_REGISTRY_IDS[lane],
                durable_export_id,
                configuration_fingerprint,
                source_state["source_father_generation"],
                source_state.get("source_watermark"),
                manifest_hash,
                record_count,
                attachment_count,
                completed_at,
            ),
        )
    conn.commit()
    row = get_receipt(conn, durable_export_id)
    conn.rollback()
    if row is None:  # pragma: no cover - committed invariant
        raise RuntimeError("consumption receipt disappeared after commit")
    return row


def record_failure(
    conn: Any,
    *,
    lane: str,
    durable_export_id: uuid.UUID,
    idempotency_key: str,
    request_hash: str,
    configuration_fingerprint: str,
    source_state: Mapping[str, Any],
    schema_version: str,
    target_label: str,
    failure_code: str,
    failure_detail: str,
    started_at: datetime,
    completed_at: datetime,
) -> dict[str, Any]:
    Json, _ = _db_helpers()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO consumption_export_receipts(
                export_id, lane, consumption_lane_registry_id,
                idempotency_key, request_hash, configuration_fingerprint,
                source_father_generation, source_watermark, status,
                schema_version, target_label, failure_code, failure_detail,
                manifest, metadata, started_at, completed_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, 'failed',
                %s, %s, %s, %s, '{}'::jsonb, %s, %s, %s
            )
            """,
            (
                durable_export_id,
                lane,
                LANE_REGISTRY_IDS[lane],
                idempotency_key,
                request_hash,
                configuration_fingerprint,
                source_state["source_father_generation"],
                source_state.get("source_watermark"),
                schema_version,
                target_label,
                failure_code,
                safe_failure_detail(failure_detail),
                Json({"father_only": True, "generated_output_is_truth": False}),
                started_at,
                completed_at,
            ),
        )
    conn.commit()
    row = get_receipt(conn, durable_export_id)
    conn.rollback()
    if row is None:  # pragma: no cover - committed invariant
        raise RuntimeError("failed consumption receipt disappeared after commit")
    return row


def marker_payload(lane: str, manifest_hash: str) -> bytes:
    value = {
        "schema_version": "suite-generated-tree-v1",
        "lane": lane,
        "manifest_hash": manifest_hash,
        "source_of_truth": False,
    }
    return (canonical_json(value) + "\n").encode("utf-8")


def _managed_marker(root: Path) -> Path:
    return root / ".suite-generated.json"


def _validate_existing_managed_root(root: Path, lane: str) -> None:
    if not root.exists():
        return
    if root.is_symlink() or not root.is_dir():
        raise IntegrationConflict("unsafe_target", "managed integration target is not a directory")
    marker = _managed_marker(root)
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationConflict(
            "unmanaged_target", "existing target is not owned by Suite; refusing to overwrite"
        ) from exc
    if payload.get("schema_version") != "suite-generated-tree-v1" or payload.get("lane") != lane:
        raise IntegrationConflict(
            "unmanaged_target", "existing target marker does not match this integration"
        )


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _darwin_swap(first: Path, second: Path) -> bool:
    if platform.system() != "Darwin":
        return False
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        renamex_np = libc.renamex_np
        renamex_np.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        renamex_np.restype = ctypes.c_int
        # RENAME_SWAP from <sys/stdio.h>.
        result = renamex_np(os.fsencode(first), os.fsencode(second), 0x00000002)
        return result == 0
    except (AttributeError, OSError):  # pragma: no cover - non-Darwin fallback
        return False


def replace_generated_tree(
    root: Path,
    lane: str,
    files: Sequence[ExportedFile],
    *,
    durable_export_id: uuid.UUID,
) -> str:
    """Write, validate and exchange only one explicitly managed generated tree."""

    root = root.resolve(strict=False)
    _validate_existing_managed_root(root, lane)
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.parent.is_symlink():
        raise IntegrationConflict("unsafe_target", "managed target parent cannot be a symlink")
    stage = root.parent / f".{root.name}.suite-stage-{durable_export_id}"
    previous = root.parent / f".{root.name}.suite-previous-{durable_export_id}"
    for transient in (stage, previous):
        if transient.exists():
            shutil.rmtree(transient)
    stage.mkdir(mode=0o700)
    paths: set[str] = set()
    try:
        for item in files:
            if item.relative_path in paths:
                raise IntegrationContractError(
                    f"duplicate generated path: {item.relative_path}"
                )
            paths.add(item.relative_path)
            output = safe_join(stage, item.relative_path)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("wb") as handle:
                handle.write(item.content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(output, 0o600)
        for directory in sorted(
            (item for item in stage.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            _fsync_directory(directory)
        _fsync_directory(stage)

        digest = tree_hash(stage)
        if root.exists():
            if _darwin_swap(stage, root):
                shutil.rmtree(stage)
            else:
                os.rename(root, previous)
                try:
                    os.rename(stage, root)
                except Exception:
                    os.rename(previous, root)
                    raise
                shutil.rmtree(previous)
        else:
            os.rename(stage, root)
        _fsync_directory(root.parent)
        return digest
    except Exception:
        if stage.exists():
            shutil.rmtree(stage)
        if previous.exists() and not root.exists():
            os.rename(previous, root)
        raise


def tree_hash(root: Path) -> str:
    rows: list[dict[str, Any]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        content = path.read_bytes()
        rows.append(
            {"relative_path": relative, "content_hash": sha256_bytes(content), "bytes": len(content)}
        )
    return sha256_json(rows)
