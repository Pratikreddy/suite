"""Transactional PostgreSQL writes for the singular Agent Ops table."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Mapping

from backend.db.ids import agentops_id, palimpsest_id, registry_id

from .models import AgentOpsCreateRequest, AgentOpsEntry
from .postgres import AGENTOPS_COLUMNS, AgentOpsDatabaseError
from .switchboard import sync_agentops_task


SOURCE_LANE_ID = "agentops_direct"
PRIVACY_RANK = {"private": 0, "internal": 1, "public_safe": 2}


class AgentOpsConflictError(RuntimeError):
    """The caller's idempotency or optimistic-version contract was violated."""


def _father_body(request: AgentOpsCreateRequest) -> str:
    sections = [request.content_markdown]
    for heading, value in (
        ("Instructions", request.instructions_markdown),
        ("Decision", request.decision_markdown),
        ("Decision rationale", request.decision_rationale_markdown),
    ):
        if value:
            sections.append(f"## {heading}\n\n{value}")
    return "\n\n".join(sections).strip()


def _father_summary(request: AgentOpsCreateRequest) -> str:
    plain = re.sub(r"[`*_>#\[\]()]", " ", request.content_markdown)
    return re.sub(r"\s+", " ", plain).strip()[:1000]


def _father_links(request: AgentOpsCreateRequest) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    for proof in request.proofs:
        links.append(
            {
                "kind": "proof",
                "proof_id": proof["proof_id"],
                "proof_type": proof["proof_type"],
                "reference": proof["reference"],
                "label": proof.get("label") or "",
                "sha256": proof.get("sha256") or "",
            }
        )
    for relationship in request.relationships:
        links.append(
            {
                "kind": "relationship",
                "relation_type": relationship["relation_type"],
                "target_type": relationship["target_type"],
                "target_id": relationship["target_id"],
                "label": relationship.get("label") or "",
            }
        )
    return links


def _entry_from_cursor(cursor: Any, row: Any) -> AgentOpsEntry:
    if isinstance(row, Mapping):
        mapping = dict(row)
    else:
        names = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
        mapping = dict(zip(names, row, strict=True))
    return AgentOpsEntry.from_mapping(mapping)


def _ensure_idle(connection: Any) -> None:
    try:
        from psycopg2.extensions import TRANSACTION_STATUS_IDLE
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise AgentOpsDatabaseError("psycopg2 is required for Agent Ops") from exc
    if connection.get_transaction_status() != TRANSACTION_STATUS_IDLE:
        raise AgentOpsDatabaseError("Agent Ops write requires an idle PostgreSQL connection")


def write_agentops_entry(
    connection: Any,
    body: Mapping[str, Any],
    *,
    statement_timeout_ms: int = 30_000,
) -> tuple[AgentOpsEntry, bool]:
    """Append one version, or return the prior result for an exact retry.

    A caller must provide an idempotency key. Updating an existing logical key
    also requires the exact latest ``expected_previous_agentops_id``. These two
    guards prevent duplicate rows and silent lost updates.
    """

    request = AgentOpsCreateRequest.from_mapping(body)
    request_hash = request.request_hash()
    timeout = max(1_000, min(int(statement_timeout_ms), 300_000))
    _ensure_idle(connection)

    try:
        from psycopg2.extras import Json, RealDictCursor
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise AgentOpsDatabaseError("psycopg2 is required for Agent Ops") from exc

    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SET LOCAL statement_timeout = %s", (timeout,))
            lock_names = sorted(
                (
                    f"agentops:idempotency:{request.idempotency_key}",
                    f"agentops:logical:{request.logical_key}",
                )
            )
            for lock_name in lock_names:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (lock_name,),
                )

            cursor.execute(
                f"SELECT {', '.join(AGENTOPS_COLUMNS)} FROM agentops WHERE idempotency_key = %s",
                (request.idempotency_key,),
            )
            prior_idempotent = cursor.fetchone()
            if prior_idempotent is not None:
                entry = _entry_from_cursor(cursor, prior_idempotent)
                if entry.request_hash != request_hash:
                    raise AgentOpsConflictError(
                        "idempotency_key was already used for a different Agent Ops request"
                    )
                connection.commit()
                return entry, False

            row_registry_id = registry_id("row_type", "agentops", request.entry_type)
            source_registry_id = registry_id("source_lane", "agentops", SOURCE_LANE_ID)
            cursor.execute(
                """
                SELECT registry_id, registry_level::text, child_table,
                       row_type, source_lane_id, privacy_default::text, is_active
                FROM suite_data_registry
                WHERE registry_id = ANY(%s::uuid[])
                """,
                ([str(row_registry_id), str(source_registry_id)],),
            )
            registries = {str(row["registry_id"]): row for row in cursor.fetchall()}
            row_registry = registries.get(str(row_registry_id))
            source_registry = registries.get(str(source_registry_id))
            if (
                row_registry is None
                or row_registry["registry_level"] != "row_type"
                or row_registry["child_table"] != "agentops"
                or row_registry["row_type"] != request.entry_type
                or not row_registry["is_active"]
            ):
                raise AgentOpsDatabaseError(
                    f"active Mother row type is missing for Agent Ops {request.entry_type}"
                )
            if (
                source_registry is None
                or source_registry["registry_level"] != "source_lane"
                or source_registry["child_table"] != "agentops"
                or source_registry["source_lane_id"] != SOURCE_LANE_ID
                or not source_registry["is_active"]
            ):
                raise AgentOpsDatabaseError("active Mother source lane is missing for Agent Ops")
            allowed_privacy = min(
                PRIVACY_RANK[str(row_registry["privacy_default"])],
                PRIVACY_RANK[str(source_registry["privacy_default"])],
            )
            if PRIVACY_RANK[request.privacy_level] > allowed_privacy:
                raise AgentOpsConflictError(
                    f"privacy_level {request.privacy_level} is broader than Mother registry defaults"
                )

            cursor.execute(
                f"""
                SELECT {', '.join(AGENTOPS_COLUMNS)}
                FROM agentops
                WHERE logical_key = %s
                ORDER BY version DESC, agentops_id DESC
                LIMIT 1
                FOR UPDATE
                """,
                (request.logical_key,),
            )
            latest_row = cursor.fetchone()
            latest = _entry_from_cursor(cursor, latest_row) if latest_row is not None else None
            expected = request.expected_previous_agentops_id
            if latest is None and expected:
                raise AgentOpsConflictError(
                    "expected_previous_agentops_id was supplied but the logical key does not exist"
                )
            if latest is not None and not expected:
                raise AgentOpsConflictError(
                    "expected_previous_agentops_id is required when appending a new version"
                )
            if latest is not None and expected != latest.agentops_id:
                raise AgentOpsConflictError(
                    f"stale expected_previous_agentops_id; current row is {latest.agentops_id}"
                )

            version = 1 if latest is None else latest.version + 1
            child_id = agentops_id(request.logical_key, version)
            stable_type_id = f"{request.logical_key}:v{version}"
            father_id = palimpsest_id(row_registry_id, source_registry_id, stable_type_id)
            draft = AgentOpsEntry(
                agentops_id=str(child_id),
                logical_key=request.logical_key,
                idempotency_key=request.idempotency_key,
                request_hash=request_hash,
                version=version,
                registry_id=str(row_registry_id),
                source_lane_registry_id=str(source_registry_id),
                palimpsest_id=str(father_id),
                entry_type=request.entry_type,
                title=request.title,
                content_markdown=request.content_markdown,
                instructions_markdown=request.instructions_markdown,
                decision_markdown=request.decision_markdown,
                decision_rationale_markdown=request.decision_rationale_markdown,
                status=request.status,
                owner_id=request.owner_id,
                privacy_level=request.privacy_level,
                source_lane_id=SOURCE_LANE_ID,
                content_hash="0" * 64,
                effective_at=request.effective_at,
                proofs=request.proofs,
                relationships=request.relationships,
                tags=request.tags,
                metadata=request.metadata,
                supersedes_agentops_id=latest.agentops_id if latest else "",
            )
            entry = replace(draft, content_hash=draft.compute_content_hash())

            if latest is not None:
                cursor.execute(
                    "UPDATE palimpsest SET state = 'superseded' WHERE palimpsest_id = %s",
                    (latest.palimpsest_id,),
                )
                if cursor.rowcount != 1:
                    raise AgentOpsDatabaseError("previous Agent Ops father row is missing")

            father_metadata = {
                "agentops_id": entry.agentops_id,
                "logical_key": entry.logical_key,
                "version": entry.version,
                "entry_type": entry.entry_type,
                "status": entry.status,
                "owner_id": entry.owner_id,
                "request_hash": entry.request_hash,
                "durable_source": "postgresql.agentops",
                "child_detail_available": True,
            }
            cursor.execute(
                """
                INSERT INTO palimpsest(
                    palimpsest_id, row_type_registry_id, source_lane_registry_id,
                    type_stable_id, kind, title, summary, body_text, state,
                    source_system, source_record_id, event_at, captured_at,
                    privacy_level, content_hash, tags, links, metadata,
                    supersedes_palimpsest_id
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, 'active',
                    'agentops', %s, %s, GREATEST(clock_timestamp(), %s::timestamptz),
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    entry.palimpsest_id,
                    entry.registry_id,
                    entry.source_lane_registry_id,
                    stable_type_id,
                    f"agentops.{entry.entry_type}",
                    entry.title,
                    _father_summary(request),
                    _father_body(request),
                    stable_type_id,
                    entry.effective_at,
                    entry.effective_at,
                    entry.privacy_level,
                    entry.content_hash,
                    list(request.tags),
                    Json(_father_links(request)),
                    Json(father_metadata),
                    latest.palimpsest_id if latest else None,
                ),
            )
            cursor.execute(
                """
                INSERT INTO agentops(
                    agentops_id, registry_id, source_lane_registry_id, palimpsest_id,
                    logical_key, idempotency_key, request_hash, version, entry_type,
                    title, content_markdown, instructions_markdown, decision_markdown,
                    decision_rationale_markdown, status, owner_id, privacy_level,
                    source_lane_id, effective_at, proofs_json, relationships_json,
                    tags, metadata_json, content_hash, supersedes_agentops_id
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING *
                """,
                (
                    entry.agentops_id,
                    entry.registry_id,
                    entry.source_lane_registry_id,
                    entry.palimpsest_id,
                    entry.logical_key,
                    entry.idempotency_key,
                    entry.request_hash,
                    entry.version,
                    entry.entry_type,
                    entry.title,
                    entry.content_markdown,
                    entry.instructions_markdown,
                    entry.decision_markdown,
                    entry.decision_rationale_markdown,
                    entry.status,
                    entry.owner_id,
                    entry.privacy_level,
                    entry.source_lane_id,
                    entry.effective_at,
                    Json(list(entry.proofs)),
                    Json(list(entry.relationships)),
                    list(request.tags),
                    Json(entry.metadata),
                    entry.content_hash,
                    entry.supersedes_agentops_id or None,
                ),
            )
            created = _entry_from_cursor(cursor, cursor.fetchone())
        sync_agentops_task(connection, created)
        connection.commit()
        return created, True
    except (AgentOpsConflictError, AgentOpsDatabaseError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise AgentOpsDatabaseError(
            "Agent Ops write failed safely and the transaction was rolled back"
        ) from exc


def entry_api_payload(entry: AgentOpsEntry, *, created: bool) -> dict[str, Any]:
    return {
        "ok": True,
        "created": created,
        "idempotent_replay": not created,
        "entry": entry.export_payload(),
        "durable_source": "postgresql.agentops",
        "generated_files_are_source": False,
    }
