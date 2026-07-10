"""Atomic PostgreSQL collector execution, versioning, projection, and checkpoints."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Mapping

from backend.db.ids import palimpsest_id, stable_uuid
from backend.aichats.recovery import (
    CONVERSATION_ROW_REGISTRY_ID,
    build_conversation_projection,
)
from backend.projection import ChildIdentity, FatherProjection, project_child, read_father
from backend.projection.contracts import canonical_json, sha256_json

from .adapters import adapt_record
from .contracts import (
    CollectorContractError,
    CollectorProvider,
    CollectorResult,
    ProviderError,
    bounded_limit,
    validate_provider_identity,
)
from .registry import LaneSpec, lane_spec


_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,199}$")
_LOCAL_PATH_RE = re.compile(
    r"(?:file:|~[/\\]|/(?:Users|home|private|tmp|var|opt|etc)/|[A-Za-z]:[/\\])",
    re.IGNORECASE,
)


def _db_helpers():
    try:
        from psycopg2 import sql
        from psycopg2.extras import Json, RealDictCursor
    except ImportError as exc:  # pragma: no cover - environment failure
        raise RuntimeError("psycopg2 is required for collectors") from exc
    return sql, Json, RealDictCursor


def _now() -> datetime:
    return datetime.now(UTC)


def _source_id(lane: str, provider: CollectorProvider) -> uuid.UUID:
    return stable_uuid(
        "collector.source", lane, provider.provider_name, provider.configuration_key
    )


def _run_id(source_id: uuid.UUID, idempotency_key: str) -> uuid.UUID:
    return stable_uuid("collector.run", source_id, idempotency_key)


def _lock(conn: Any, durable_id: uuid.UUID) -> None:
    key = int.from_bytes(durable_id.bytes[:8], byteorder="big", signed=True)
    with conn.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (key,))


def _safe_error(value: Any, limit: int = 1000) -> str:
    text = str(value or "").replace("\x00", " ")
    return _LOCAL_PATH_RE.sub("[local-path-redacted]", text)[:limit]


def _validate_idempotency(value: str) -> str:
    if not _IDEMPOTENCY_RE.fullmatch(value):
        raise CollectorContractError(
            "idempotency_key must be 8-200 safe letters, numbers, dots, colons, underscores, or dashes"
        )
    return value


def _upsert_source(
    conn: Any,
    spec: LaneSpec,
    provider: CollectorProvider,
    source_id: uuid.UUID,
    status: str,
    *,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    error_code: str = "",
    error_detail: str = "",
) -> None:
    _, Json, _ = _db_helpers()
    configured_at = None if status == "unconfigured" else started_at or _now()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO collector_sources(
                collector_source_id, lane, source_lane_registry_id, provider,
                configuration_key, configuration_fingerprint, status,
                last_error_code, last_error_detail, metadata, configured_at,
                last_started_at, last_finished_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (collector_source_id) DO UPDATE SET
                source_lane_registry_id = EXCLUDED.source_lane_registry_id,
                configuration_fingerprint = EXCLUDED.configuration_fingerprint,
                status = EXCLUDED.status,
                last_error_code = EXCLUDED.last_error_code,
                last_error_detail = EXCLUDED.last_error_detail,
                configured_at = CASE
                    WHEN EXCLUDED.status = 'unconfigured' THEN NULL
                    ELSE COALESCE(collector_sources.configured_at, EXCLUDED.configured_at)
                END,
                last_started_at = COALESCE(EXCLUDED.last_started_at, collector_sources.last_started_at),
                last_finished_at = COALESCE(EXCLUDED.last_finished_at, collector_sources.last_finished_at),
                metadata = EXCLUDED.metadata
            """,
            (
                source_id,
                spec.lane,
                spec.source_lane_registry_id,
                provider.provider_name,
                provider.configuration_key,
                provider.configuration_fingerprint,
                status,
                error_code,
                error_detail,
                Json({"contract_version": 1, "secrets_stored": False}),
                configured_at,
                started_at,
                finished_at,
            ),
        )


def _checkpoint(conn: Any, source_id: uuid.UUID, *, for_update: bool = True) -> dict[str, Any]:
    _, _, RealDictCursor = _db_helpers()
    suffix = " FOR UPDATE" if for_update else ""
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT cursor, generation, last_successful_run_id FROM collector_checkpoints "
            "WHERE collector_source_id = %s" + suffix,
            (source_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return {"cursor": {}, "generation": 0, "last_successful_run_id": None}
    return dict(row)


def _existing_run(conn: Any, source_id: uuid.UUID, idempotency_key: str) -> Mapping[str, Any] | None:
    _, _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT * FROM collector_runs WHERE collector_source_id = %s AND idempotency_key = %s",
            (source_id, idempotency_key),
        )
        row = cursor.fetchone()
    return dict(row) if row else None


def _result_from_run(row: Mapping[str, Any], lane: str, *, replayed: bool) -> CollectorResult:
    metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
    father_ids = metadata.get("father_ids") if isinstance(metadata.get("father_ids"), list) else []
    return CollectorResult(
        status=str(row["status"]),  # type: ignore[arg-type]
        lane=lane,
        collector_source_id=str(row["collector_source_id"]),
        collector_run_id=str(row["collector_run_id"]),
        idempotency_key=str(row["idempotency_key"]),
        cursor_before=dict(row["cursor_before"]),
        cursor_after=dict(row["cursor_after"]),
        records_seen=int(row["records_seen"]),
        records_inserted=int(row["records_inserted"]),
        records_unchanged=int(row["records_unchanged"]),
        records_tombstoned=int(row["records_tombstoned"]),
        father_ids=tuple(str(value) for value in father_ids),
        error_code=str(row["error_code"]),
        error_detail=str(row["error_detail"]),
        replayed=replayed,
    )


def _insert_run(
    conn: Any,
    *,
    run_id: uuid.UUID,
    source_id: uuid.UUID,
    idempotency_key: str,
    status: str,
    cursor_before: Mapping[str, Any],
    cursor_after: Mapping[str, Any],
    seen: int,
    inserted: int,
    unchanged: int,
    tombstoned: int,
    input_hash: str,
    started_at: datetime,
    finished_at: datetime,
    father_ids: tuple[str, ...] = (),
    error_code: str = "",
    error_detail: str = "",
) -> None:
    _, Json, _ = _db_helpers()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO collector_runs(
                collector_run_id, collector_source_id, idempotency_key, status,
                cursor_before, cursor_after, records_seen, records_inserted,
                records_unchanged, records_tombstoned, input_hash,
                error_code, error_detail, metadata, started_at, finished_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                run_id,
                source_id,
                idempotency_key,
                status,
                Json(dict(cursor_before)),
                Json(dict(cursor_after)),
                seen,
                inserted,
                unchanged,
                tombstoned,
                input_hash,
                error_code,
                error_detail,
                Json({"contract_version": 1, "father_ids": list(father_ids)}),
                started_at,
                finished_at,
            ),
        )


def preflight_collector(conn: Any, lane: str, provider: CollectorProvider) -> str:
    """Persist configured/unconfigured truth without calling the provider."""

    validate_provider_identity(provider)
    spec = lane_spec(lane)
    source_id = _source_id(lane, provider)
    status = "configured" if provider.configured else "unconfigured"
    try:
        _lock(conn, source_id)
        _upsert_source(conn, spec, provider, source_id, status)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return status


def _latest_child(conn: Any, spec: LaneSpec, source_record_id: str) -> Mapping[str, Any] | None:
    sql, _, RealDictCursor = _db_helpers()
    query = sql.SQL(
        """
        SELECT {id_column} AS child_id, palimpsest_id, source_version,
               content_hash::text AS content_hash, is_tombstone
        FROM {table}
        WHERE source_lane_registry_id = %s
          AND source_system = %s
          AND source_record_id = %s
        ORDER BY source_version DESC
        LIMIT 1
        """
    ).format(table=sql.Identifier(spec.table), id_column=sql.Identifier(spec.id_column))
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            query,
            (spec.source_lane_registry_id, spec.source_system, source_record_id),
        )
        row = cursor.fetchone()
    return dict(row) if row else None


def _insert_child(
    conn: Any,
    spec: LaneSpec,
    *,
    child_id: uuid.UUID,
    father_id: uuid.UUID,
    source_version: int,
    record: Any,
    source_cursor: str,
    content_hash: str,
    lineage: Mapping[str, Any],
) -> None:
    sql, Json, _ = _db_helpers()
    common_columns = (
        spec.id_column,
        "row_type_registry_id",
        "source_lane_registry_id",
        "palimpsest_id",
        "row_type",
        "source_lane_id",
        "type_stable_id",
        "source_system",
        "source_record_id",
        "source_version",
        "privacy_level",
        "state",
        "is_tombstone",
        "event_at",
        "observed_at",
        "captured_at",
        "tombstoned_at",
        "source_cursor",
        "content_hash",
        "lineage",
        "original_payload",
    )
    state = "deleted" if record.is_tombstone else "active"
    common_values: list[Any] = [
        child_id,
        spec.row_type_registry_id,
        spec.source_lane_registry_id,
        father_id,
        spec.row_type,
        spec.source_lane_id,
        record.source_record_id,
        spec.source_system,
        record.source_record_id,
        source_version,
        record.privacy_level,
        state,
        record.is_tombstone,
        record.event_at,
        record.observed_at,
        record.observed_at,
        record.observed_at if record.is_tombstone else None,
        source_cursor,
        content_hash,
        Json(dict(lineage)),
        Json(dict(record.original_payload)),
    ]
    typed_values: list[Any] = []
    for column in spec.typed_columns:
        if column not in record.typed:
            raise CollectorContractError(f"adapter omitted typed column {spec.table}.{column}")
        value = record.typed[column]
        if column in spec.json_columns or column in spec.array_columns:
            value = Json(value)
        typed_values.append(value)
    columns = (*common_columns, *spec.typed_columns)
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(spec.table),
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )
    with conn.cursor() as cursor:
        cursor.execute(query, (*common_values, *typed_values))


def _ensure_aichat_father(conn: Any, spec: LaneSpec, record: Any) -> uuid.UUID:
    _, Json, _ = _db_helpers()
    session_id = str(record.typed["session_id"])
    stable_id = f"{spec.source_lane_id}:{session_id}"
    father_id = palimpsest_id(
        CONVERSATION_ROW_REGISTRY_ID, spec.source_lane_registry_id, stable_id
    )
    seed = {
        "source_lane": spec.source_lane_id,
        "session_id": session_id,
        "message_count": 0,
        "models": [],
        "projection": "normalized_message_text_only",
        "raw_export_fallback_used": False,
    }
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO palimpsest(
                palimpsest_id, row_type_registry_id, source_lane_registry_id,
                type_stable_id, kind, title, summary, body_text, state,
                source_system, source_record_id, event_at, captured_at,
                privacy_level, content_hash, tags, links, metadata
            ) VALUES (
                %s, %s, %s, %s, 'aichat.conversation', %s, '', '', 'active',
                'aichats', %s, %s, %s, 'private', %s, %s, '[]'::jsonb, %s
            )
            ON CONFLICT (palimpsest_id) DO NOTHING
            """,
            (
                father_id, CONVERSATION_ROW_REGISTRY_ID, spec.source_lane_registry_id,
                stable_id, f"{spec.source_lane_id} conversation", session_id,
                record.event_at, record.observed_at,
                sha256_json(seed), ["aichat", spec.source_lane_id], Json(seed),
            ),
        )
    return father_id


def _refresh_aichat_father(conn: Any, spec: LaneSpec, father_id: uuid.UUID) -> None:
    _, Json, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (type_stable_id)
                   session_id, message_id, role, model, content_text,
                   input_tokens, output_tokens, total_tokens,
                   event_at, captured_at, is_tombstone
            FROM aichats
            WHERE palimpsest_id = %s
            ORDER BY type_stable_id, source_version DESC
            """,
            (father_id,),
        )
        current = [dict(row) for row in cursor.fetchall()]
    active = [row for row in current if not row["is_tombstone"]]
    body, compression = build_conversation_projection(active)
    session_id = str((active or current)[0]["session_id"])
    first_at = min((row["event_at"] for row in active), default=current[0]["event_at"])
    last_at = max((row["event_at"] for row in active), default=current[-1]["event_at"])
    captured_at = max(row["captured_at"] for row in current)
    models = sorted({str(row["model"]) for row in active if str(row["model"] or "")})
    metadata = {
        "source_lane": spec.source_lane_id,
        "session_id": session_id,
        "message_count": len(active),
        "models": models,
        "first_message_at": first_at.isoformat(),
        "last_message_at": last_at.isoformat(),
        "input_tokens": sum(int(row["input_tokens"]) for row in active),
        "output_tokens": sum(int(row["output_tokens"]) for row in active),
        "total_tokens": sum(int(row["total_tokens"]) for row in active),
        "projection": "normalized_message_text_only",
        "raw_export_fallback_used": False,
        "compression": compression,
        "full_text_location": "postgresql.aichats Child messages",
    }
    title = f"{spec.source_lane_id} conversation"
    summary = next((line.split(": ", 1)[-1] for line in body.splitlines() if line.strip()), "")[:500]
    content_hash = sha256_json({
        "title": title, "summary": summary, "body_text": body,
        "event_at": first_at.isoformat(), "metadata": metadata,
    })
    with conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE palimpsest
            SET title = %s, summary = %s, body_text = %s, state = %s,
                event_at = %s, captured_at = %s, content_hash = %s,
                metadata = %s, updated_at = clock_timestamp()
            WHERE palimpsest_id = %s
            """,
            (
                title, summary, body, "active" if active else "deleted",
                first_at, max(captured_at, first_at), content_hash,
                Json(metadata), father_id,
            ),
        )


def _process_record(
    conn: Any,
    spec: LaneSpec,
    record: Any,
    *,
    source_id: uuid.UUID,
    run_id: uuid.UUID,
    provider: CollectorProvider,
    cursor_before: Mapping[str, Any],
    cursor_after: Mapping[str, Any],
    index: int,
) -> tuple[str, uuid.UUID, bool]:
    payload_hash = sha256_json(
        {
            "contract_version": 1,
            "original_payload": record.original_payload,
            "typed": record.typed,
            "is_tombstone": record.is_tombstone,
        }
    )
    latest = _latest_child(conn, spec, record.source_record_id)
    if latest is None:
        if record.requested_version not in (None, 1):
            raise CollectorContractError("the first source version must be 1")
        version = 1
    else:
        latest_version = int(latest["source_version"])
        if record.requested_version is None:
            if (
                latest["content_hash"] == payload_hash
                and bool(latest["is_tombstone"]) == record.is_tombstone
            ):
                father = read_father(conn, latest["palimpsest_id"])
                if father is None:
                    raise CollectorContractError("existing Child has no Father projection")
                return "unchanged", latest["palimpsest_id"], False
            version = latest_version + 1
        else:
            if record.requested_version < latest_version:
                raise CollectorContractError("source version is stale")
            if record.requested_version == latest_version:
                if (
                    latest["content_hash"] == payload_hash
                    and bool(latest["is_tombstone"]) == record.is_tombstone
                ):
                    return "unchanged", latest["palimpsest_id"], False
                raise CollectorContractError("same source version produced different content")
            if record.requested_version != latest_version + 1:
                raise CollectorContractError("source versions must advance exactly by one")
            version = record.requested_version

    child_id = stable_uuid(
        "collector.child",
        spec.lane,
        spec.row_type_registry_id,
        spec.source_lane_registry_id,
        record.source_record_id,
        version,
    )
    father_id = (
        _ensure_aichat_father(conn, spec, record)
        if spec.lane == "aichats"
        else palimpsest_id(
            spec.row_type_registry_id,
            spec.source_lane_registry_id,
            record.source_record_id,
        )
    )
    lineage = {
        "collector_source_id": str(source_id),
        "collector_run_id": str(run_id),
        "provider": provider.provider_name,
        "configuration_key": provider.configuration_key,
        "record_index": index,
        "cursor_before": dict(cursor_before),
        "cursor_after": dict(cursor_after),
    }
    source_cursor = canonical_json(
        {"before": cursor_before, "after": cursor_after, "record_index": index}
    )
    _insert_child(
        conn,
        spec,
        child_id=child_id,
        father_id=father_id,
        source_version=version,
        record=record,
        source_cursor=source_cursor,
        content_hash=payload_hash,
        lineage=lineage,
    )
    if spec.lane == "aichats":
        _refresh_aichat_father(conn, spec, father_id)
        return "inserted", father_id, record.is_tombstone
    child_identity = ChildIdentity(
        child_table=spec.table,
        child_id=child_id,
        row_type_registry_id=spec.row_type_registry_id,
        source_lane_registry_id=spec.source_lane_registry_id,
        palimpsest_id=father_id,
        row_type=spec.row_type,
        source_lane_id=spec.source_lane_id,
        type_stable_id=record.source_record_id,
        source_system=spec.source_system,
        source_record_id=record.source_record_id,
        source_version=version,
        privacy_level=record.privacy_level,
        event_at=record.event_at,
        captured_at=record.observed_at,
        content_hash=payload_hash,
        lineage=lineage,
    )
    projection = FatherProjection(
        kind=f"collector.{spec.lane}",
        title=record.title,
        summary=record.summary,
        body_text=record.body_text,
        privacy_level=record.privacy_level,
        state="deleted" if record.is_tombstone else "active",
        tags=("collector", spec.lane, spec.row_type),
        metadata={
            "collector_source_id": str(source_id),
            "provider": provider.provider_name,
            "source_version": version,
            "is_tombstone": record.is_tombstone,
            "source_event_at": record.event_at.isoformat(),
            "event_time_basis": "source_event",
            "event_time_precision": (
                "date_only"
                if str(record.original_payload.get("event_at") or "").strip().count("T") == 0
                else "timestamp"
            ),
            "observed_at": record.observed_at.isoformat(),
        },
    )
    project_child(conn, child_identity, projection)
    return "inserted", father_id, record.is_tombstone


def _failure_result(
    conn: Any,
    *,
    spec: LaneSpec,
    provider: CollectorProvider,
    source_id: uuid.UUID,
    run_id: uuid.UUID,
    idempotency_key: str,
    started_at: datetime,
    error: Exception,
) -> CollectorResult:
    conn.rollback()
    finished_at = _now()
    error_code = type(error).__name__
    error_detail = _safe_error(error)
    try:
        _lock(conn, source_id)
        existing = _existing_run(conn, source_id, idempotency_key)
        if existing is not None:
            conn.rollback()
            return _result_from_run(existing, spec.lane, replayed=True)
        _upsert_source(
            conn,
            spec,
            provider,
            source_id,
            "failure",
            started_at=started_at,
            finished_at=finished_at,
            error_code=error_code,
            error_detail=error_detail,
        )
        checkpoint = _checkpoint(conn, source_id)
        cursor = dict(checkpoint["cursor"])
        _insert_run(
            conn,
            run_id=run_id,
            source_id=source_id,
            idempotency_key=idempotency_key,
            status="failure",
            cursor_before=cursor,
            cursor_after=cursor,
            seen=0,
            inserted=0,
            unchanged=0,
            tombstoned=0,
            input_hash=sha256_json(
                {"error_code": error_code, "error_detail": error_detail, "cursor": cursor}
            ),
            started_at=started_at,
            finished_at=finished_at,
            error_code=error_code,
            error_detail=error_detail,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    row = _existing_run(conn, source_id, idempotency_key)
    conn.rollback()
    if row is None:  # pragma: no cover - committed invariant
        raise RuntimeError("collector failure receipt disappeared")
    return _result_from_run(row, spec.lane, replayed=False)


def run_collector(
    conn: Any,
    lane: str,
    provider: CollectorProvider,
    *,
    idempotency_key: str,
    limit: int = 100,
    observed_at: datetime | None = None,
) -> CollectorResult:
    """Run one bounded, atomic collection and advance its PostgreSQL checkpoint."""

    validate_provider_identity(provider)
    _validate_idempotency(idempotency_key)
    bounded_limit(limit)
    spec = lane_spec(lane)
    source_id = _source_id(lane, provider)
    run_id = _run_id(source_id, idempotency_key)
    started_at = _now()
    observation_time = observed_at or started_at
    if observation_time.tzinfo is None or observation_time.utcoffset() is None:
        raise CollectorContractError("observed_at must be timezone-aware")
    observation_time = observation_time.astimezone(UTC)

    try:
        _lock(conn, source_id)
        existing = _existing_run(conn, source_id, idempotency_key)
        if existing is not None:
            conn.rollback()
            return _result_from_run(existing, lane, replayed=True)
        if not provider.configured:
            _upsert_source(
                conn,
                spec,
                provider,
                source_id,
                "unconfigured",
                finished_at=started_at,
            )
            _insert_run(
                conn,
                run_id=run_id,
                source_id=source_id,
                idempotency_key=idempotency_key,
                status="unconfigured",
                cursor_before={},
                cursor_after={},
                seen=0,
                inserted=0,
                unchanged=0,
                tombstoned=0,
                input_hash=sha256_json({"configured": False}),
                started_at=started_at,
                finished_at=started_at,
            )
            conn.commit()
            row = _existing_run(conn, source_id, idempotency_key)
            conn.rollback()
            assert row is not None
            return _result_from_run(row, lane, replayed=False)

        _upsert_source(conn, spec, provider, source_id, "running", started_at=started_at)
        checkpoint = _checkpoint(conn, source_id)
        cursor_before = dict(checkpoint["cursor"])
        batch = provider.collect(cursor_before, limit)
        cursor_after = dict(batch.next_cursor)
        normalized = tuple(adapt_record(spec, raw, observation_time) for raw in batch.records)
        input_hash = sha256_json(
            {
                "lane": lane,
                "cursor_before": cursor_before,
                "cursor_after": cursor_after,
                "records": [record.original_payload for record in normalized],
            }
        )
        inserted = 0
        unchanged = 0
        tombstoned = 0
        fathers: list[str] = []
        for index, record in enumerate(normalized):
            state, father_id, was_tombstone = _process_record(
                conn,
                spec,
                record,
                source_id=source_id,
                run_id=run_id,
                provider=provider,
                cursor_before=cursor_before,
                cursor_after=cursor_after,
                index=index,
            )
            if state == "inserted":
                inserted += 1
                tombstoned += int(was_tombstone)
            else:
                unchanged += 1
            fathers.append(str(father_id))
        finished_at = _now()
        status = "success" if normalized else "empty"
        unique_fathers = tuple(dict.fromkeys(fathers))
        _insert_run(
            conn,
            run_id=run_id,
            source_id=source_id,
            idempotency_key=idempotency_key,
            status=status,
            cursor_before=cursor_before,
            cursor_after=cursor_after,
            seen=len(normalized),
            inserted=inserted,
            unchanged=unchanged,
            tombstoned=tombstoned,
            input_hash=input_hash,
            started_at=started_at,
            finished_at=finished_at,
            father_ids=unique_fathers,
        )
        _, Json, _ = _db_helpers()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO collector_checkpoints(
                    collector_source_id, cursor, generation, last_successful_run_id, updated_at
                ) VALUES (%s, %s, 1, %s, %s)
                ON CONFLICT (collector_source_id) DO UPDATE SET
                    cursor = EXCLUDED.cursor,
                    generation = collector_checkpoints.generation + 1,
                    last_successful_run_id = EXCLUDED.last_successful_run_id,
                    updated_at = EXCLUDED.updated_at
                """,
                (source_id, Json(cursor_after), run_id, finished_at),
            )
        _upsert_source(
            conn,
            spec,
            provider,
            source_id,
            status,
            started_at=started_at,
            finished_at=finished_at,
        )
        conn.commit()
    except Exception as exc:
        return _failure_result(
            conn,
            spec=spec,
            provider=provider,
            source_id=source_id,
            run_id=run_id,
            idempotency_key=idempotency_key,
            started_at=started_at,
            error=exc,
        )

    row = _existing_run(conn, source_id, idempotency_key)
    conn.rollback()
    if row is None:  # pragma: no cover - committed invariant
        raise RuntimeError("collector run receipt disappeared")
    return _result_from_run(row, lane, replayed=False)
