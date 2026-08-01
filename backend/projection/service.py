"""Deterministic typed-Child projection and shared relationship services.

Callers own the database transaction.  The functions never open a second
connection and never commit partial truth.  This lets a deferred Child ->
Father foreign key be satisfied atomically in one transaction.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from typing import Any

from backend.db.ids import palimpsest_id, stable_uuid

from .contracts import (
    AdminChildRead,
    AdminReadContext,
    ChildIdentity,
    DeterminismError,
    FatherProjection,
    PrivacyBoundaryError,
    ProjectResult,
    ProjectionContractError,
    RelationshipCandidate,
    RelationshipResult,
    StaleVersionError,
    ensure_not_broader,
    sha256_json,
)


_TABLE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PROJECTION_META_KEY = "_suite_projection"


def _db_helpers():
    try:
        from psycopg2 import sql
        from psycopg2.extras import Json, RealDictCursor
    except ImportError as exc:  # pragma: no cover - environment error
        raise RuntimeError("psycopg2 is required for projection services") from exc
    return sql, Json, RealDictCursor


def _lock_durable_identity(conn: Any, durable_id: uuid.UUID) -> None:
    """Serialize concurrent retries for one deterministic identity until commit."""

    lock_key = int.from_bytes(durable_id.bytes[:8], byteorder="big", signed=True)
    with conn.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (lock_key,))


def _fetch_registry(conn: Any, registry_id: uuid.UUID, expected_level: str) -> dict[str, Any]:
    _, _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT registry_id, registry_level, child_table, row_type,
                   source_lane_id, relationship_lane_id, data_id_column,
                   privacy_default, is_active
            FROM suite_data_registry
            WHERE registry_id = %s
            """,
            (registry_id,),
        )
        row = cursor.fetchone()
    if row is None or row["registry_level"] != expected_level or not row["is_active"]:
        raise ProjectionContractError(
            f"registry {registry_id} is not an active {expected_level} registry"
        )
    return dict(row)


def _validate_mother_identity(conn: Any, child: ChildIdentity) -> tuple[dict[str, Any], dict[str, Any]]:
    row_registry = _fetch_registry(conn, child.row_type_registry_id, "row_type")
    source_registry = _fetch_registry(conn, child.source_lane_registry_id, "source_lane")
    if row_registry["child_table"] != child.child_table:
        raise ProjectionContractError("Child table does not match its Mother row-type registry")
    if source_registry["child_table"] != child.child_table:
        raise ProjectionContractError("Child table does not match its Mother source-lane registry")
    if row_registry["row_type"] != child.row_type:
        raise ProjectionContractError("Child row_type does not match its Mother registry")
    if source_registry["source_lane_id"] != child.source_lane_id:
        raise ProjectionContractError("Child source_lane_id does not match its Mother registry")
    if row_registry["data_id_column"] != source_registry["data_id_column"]:
        raise ProjectionContractError("Mother row/source registries disagree on the Child ID column")
    ensure_not_broader(child.privacy_level, row_registry["privacy_default"], "Child")
    ensure_not_broader(child.privacy_level, source_registry["privacy_default"], "Child")
    expected_father_id = palimpsest_id(
        child.row_type_registry_id,
        child.source_lane_registry_id,
        child.type_stable_id,
    )
    if child.palimpsest_id != expected_father_id:
        raise ProjectionContractError(
            "Child palimpsest_id is not deterministic from Mother row/source identity"
        )
    return row_registry, source_registry


def _load_typed_child(
    conn: Any,
    child: ChildIdentity,
    row_registry: Mapping[str, Any],
) -> dict[str, Any]:
    sql, _, RealDictCursor = _db_helpers()
    if not _TABLE_RE.fullmatch(child.child_table):
        raise ProjectionContractError("unsafe Child table name")
    id_column = str(row_registry["data_id_column"])
    if not _TABLE_RE.fullmatch(id_column):
        raise ProjectionContractError("unsafe Mother data_id_column")
    query = sql.SQL(
        """
        SELECT {id_column} AS child_id, row_type_registry_id,
               source_lane_registry_id, palimpsest_id, row_type, source_lane_id,
               type_stable_id, source_system, source_record_id, source_version,
               privacy_level::text AS privacy_level, event_at, captured_at,
               content_hash::text AS content_hash, lineage
        FROM {child_table}
        WHERE {id_column} = %s
        """
    ).format(
        child_table=sql.Identifier(child.child_table),
        id_column=sql.Identifier(id_column),
    )
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(query, (child.child_id,))
        row = cursor.fetchone()
    if row is None:
        raise ProjectionContractError(
            f"typed Child {child.child_table}.{id_column}={child.child_id} does not exist"
        )
    actual = dict(row)
    expected = {
        "child_id": child.child_id,
        "row_type_registry_id": child.row_type_registry_id,
        "source_lane_registry_id": child.source_lane_registry_id,
        "palimpsest_id": child.palimpsest_id,
        "row_type": child.row_type,
        "source_lane_id": child.source_lane_id,
        "type_stable_id": child.type_stable_id,
        "source_system": child.source_system,
        "source_record_id": child.source_record_id,
        "source_version": child.source_version,
        "privacy_level": child.privacy_level,
        "event_at": child.event_at,
        "captured_at": child.captured_at,
        "content_hash": child.content_hash,
        "lineage": dict(child.lineage),
    }
    mismatches = [name for name, value in expected.items() if actual.get(name) != value]
    if mismatches:
        raise ProjectionContractError(
            "ChildIdentity does not match the stored immutable Child fields: "
            + ", ".join(sorted(mismatches))
        )
    return actual


def _projection_metadata(
    child: ChildIdentity,
    projection: FatherProjection,
    projection_hash: str,
) -> dict[str, Any]:
    metadata = dict(projection.metadata)
    metadata[_PROJECTION_META_KEY] = {
        "contract_version": 1,
        "child_table": child.child_table,
        "child_id": str(child.child_id),
        "source_version": child.source_version,
        "child_content_hash": child.content_hash,
        "projection_hash": projection_hash,
        "row_type": child.row_type,
        "source_lane_id": child.source_lane_id,
        "lineage": dict(child.lineage),
    }
    return metadata


def _existing_projection_hash(row: Mapping[str, Any]) -> str:
    metadata = dict(row["metadata"])
    contract = metadata.pop(_PROJECTION_META_KEY, None)
    if not isinstance(contract, Mapping):
        raise ProjectionContractError("existing Father row has no Suite projection lineage")
    payload = {
        "contract_version": 1,
        "row_type_registry_id": row["row_type_registry_id"],
        "source_lane_registry_id": row["source_lane_registry_id"],
        "row_type": contract.get("row_type"),
        "source_lane_id": contract.get("source_lane_id"),
        "type_stable_id": row["type_stable_id"],
        "source_system": row["source_system"],
        "source_record_id": row["source_record_id"],
        "kind": row["kind"],
        "title": row["title"],
        "summary": row["summary"],
        "body_text": row["body_text"],
        "state": row["state"],
        "source_uri": row["source_uri"],
        "event_at": row["event_at"],
        "captured_at": row["captured_at"],
        "privacy_level": row["privacy_level"],
        "tags": tuple(row["tags"]),
        "links": tuple(row["links"]),
        "metadata": metadata,
        "annotation": row["annotation"],
    }
    return sha256_json(payload)


def project_child(conn: Any, child: ChildIdentity, projection: FatherProjection) -> ProjectResult:
    """Insert or advance one deterministic Father projection from an exact Child version."""

    _, Json, RealDictCursor = _db_helpers()
    row_registry, _ = _validate_mother_identity(conn, child)
    _load_typed_child(conn, child, row_registry)
    ensure_not_broader(projection.privacy_level, child.privacy_level, "Father")
    projection_hash = sha256_json(projection.durable_payload(child))
    metadata = _projection_metadata(child, projection, projection_hash)
    _lock_durable_identity(conn, child.palimpsest_id)

    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, row_type_registry_id, source_lane_registry_id,
                   type_stable_id, kind, title, summary, body_text, state::text AS state,
                   source_system, source_record_id, source_uri, event_at, captured_at,
                   privacy_level::text AS privacy_level, content_hash::text AS content_hash,
                   tags, links, metadata, annotation
            FROM palimpsest
            WHERE palimpsest_id = %s
            FOR UPDATE
            """,
            (child.palimpsest_id,),
        )
        existing_row = cursor.fetchone()

        if existing_row is None:
            cursor.execute(
                """
                SELECT palimpsest_id
                FROM palimpsest
                WHERE (row_type_registry_id = %s AND type_stable_id = %s)
                   OR (
                       source_lane_registry_id = %s
                       AND source_system = %s
                       AND source_record_id = %s
                   )
                """,
                (
                    child.row_type_registry_id,
                    child.type_stable_id,
                    child.source_lane_registry_id,
                    child.source_system,
                    child.source_record_id,
                ),
            )
            conflict = cursor.fetchone()
            if conflict is not None:
                raise ProjectionContractError(
                    f"Father identity collision with non-deterministic id {conflict['palimpsest_id']}"
                )
            cursor.execute(
                """
                INSERT INTO palimpsest(
                    palimpsest_id, row_type_registry_id, source_lane_registry_id,
                    type_stable_id, kind, title, summary, body_text, state,
                    source_system, source_record_id, source_uri, event_at, captured_at,
                    privacy_level, content_hash, tags, links, metadata, annotation
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    child.palimpsest_id,
                    child.row_type_registry_id,
                    child.source_lane_registry_id,
                    child.type_stable_id,
                    projection.kind,
                    projection.title,
                    projection.summary,
                    projection.body_text,
                    projection.state,
                    child.source_system,
                    child.source_record_id,
                    projection.source_uri,
                    child.event_at,
                    child.captured_at,
                    projection.privacy_level,
                    projection_hash,
                    list(projection.tags),
                    Json(list(projection.links)),
                    Json(metadata),
                    Json(dict(projection.annotation)),
                ),
            )
            return ProjectResult(
                child.palimpsest_id, "inserted", child.source_version, projection_hash
            )

        existing = dict(existing_row)
        contract = existing["metadata"].get(_PROJECTION_META_KEY)
        if not isinstance(contract, Mapping):
            raise ProjectionContractError("existing Father row is not owned by this projection contract")
        existing_version = contract.get("source_version")
        if not isinstance(existing_version, int):
            raise ProjectionContractError("existing Father projection has invalid source_version")
        identity_fields = {
            "row_type_registry_id": child.row_type_registry_id,
            "source_lane_registry_id": child.source_lane_registry_id,
            "type_stable_id": child.type_stable_id,
            "source_system": child.source_system,
            "source_record_id": child.source_record_id,
        }
        mismatches = [name for name, value in identity_fields.items() if existing[name] != value]
        if mismatches:
            raise ProjectionContractError(
                "existing Father identity differs from Child: " + ", ".join(sorted(mismatches))
            )
        if child.source_version < existing_version:
            raise StaleVersionError(
                f"source version {child.source_version} is older than Father version {existing_version}"
            )

        stored_hash = contract.get("projection_hash")
        actual_hash = _existing_projection_hash(existing)
        if stored_hash != actual_hash or existing["content_hash"] != actual_hash:
            raise DeterminismError("existing Father content does not match its stored projection hash")
        if child.source_version == existing_version:
            if projection_hash != stored_hash:
                raise DeterminismError(
                    f"source version {child.source_version} produced different Father output"
                )
            return ProjectResult(
                child.palimpsest_id, "unchanged", child.source_version, projection_hash
            )

        cursor.execute(
            """
            UPDATE palimpsest
            SET kind = %s, title = %s, summary = %s, body_text = %s, state = %s,
                source_uri = %s, event_at = %s, captured_at = %s, privacy_level = %s,
                content_hash = %s, tags = %s, links = %s, metadata = %s, annotation = %s
            WHERE palimpsest_id = %s
            """,
            (
                projection.kind,
                projection.title,
                projection.summary,
                projection.body_text,
                projection.state,
                projection.source_uri,
                child.event_at,
                child.captured_at,
                projection.privacy_level,
                projection_hash,
                list(projection.tags),
                Json(list(projection.links)),
                Json(metadata),
                Json(dict(projection.annotation)),
                child.palimpsest_id,
            ),
        )
    return ProjectResult(child.palimpsest_id, "updated", child.source_version, projection_hash)


def read_father(conn: Any, father_id: uuid.UUID) -> Mapping[str, Any] | None:
    """Normal product read: Father only, never the typed source-detail table."""

    _, _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, kind, title, summary, body_text, state::text AS state,
                   source_system, source_record_id, source_uri, event_at, captured_at,
                   privacy_level::text AS privacy_level, content_hash::text AS content_hash,
                   tags, links, metadata, annotation
            FROM palimpsest
            WHERE palimpsest_id = %s
            """,
            (father_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    result = dict(row)
    result["source_label"] = "source: palimpsest father"
    return result


def read_child_admin(
    conn: Any,
    child_table: str,
    context: AdminReadContext,
    *,
    child_id: uuid.UUID | None = None,
    limit: int = 100,
) -> AdminChildRead:
    """Explicit source-detail exception; never use this as a normal product read."""

    sql, _, RealDictCursor = _db_helpers()
    if not isinstance(context, AdminReadContext):
        raise ProjectionContractError("an explicit AdminReadContext is required for Child reads")
    if not _TABLE_RE.fullmatch(child_table):
        raise ProjectionContractError("unsafe Child table name")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT data_id_column
            FROM suite_data_registry
            WHERE child_table = %s AND registry_level = 'row_type' AND is_active
            ORDER BY registry_id
            LIMIT 1
            """,
            (child_table,),
        )
        registry = cursor.fetchone()
        if registry is None:
            raise ProjectionContractError("Child table has no active Mother row-type registry")
        id_column = registry["data_id_column"]
        if not _TABLE_RE.fullmatch(id_column):
            raise ProjectionContractError("unsafe Mother data_id_column")
        where = sql.SQL("")
        params: list[Any] = []
        if child_id is not None:
            where = sql.SQL(" WHERE {} = %s").format(sql.Identifier(id_column))
            params.append(child_id)
        query = sql.SQL("SELECT * FROM {}{} ORDER BY {} LIMIT %s").format(
            sql.Identifier(child_table),
            where,
            sql.Identifier(id_column),
        )
        params.append(limit)
        cursor.execute(query, params)
        rows = tuple(dict(row) for row in cursor.fetchall())
    return AdminChildRead(
        source_label="source: child table/internal",
        child_table=child_table,
        context=context,
        rows=rows,
    )


def _canonical_endpoints(candidate: RelationshipCandidate) -> tuple[uuid.UUID, uuid.UUID]:
    if candidate.direction == "directed":
        return candidate.from_palimpsest_id, candidate.to_palimpsest_id
    ordered = sorted(
        (candidate.from_palimpsest_id, candidate.to_palimpsest_id),
        key=lambda value: value.bytes,
    )
    return ordered[0], ordered[1]


def _relationship_payload(
    candidate: RelationshipCandidate,
    stable_id: uuid.UUID,
    from_id: uuid.UUID,
    to_id: uuid.UUID,
) -> dict[str, Any]:
    return {
        "contract_version": 1,
        "relationship_stable_id": stable_id,
        "version": candidate.version,
        "relationship_lane_registry_id": candidate.relationship_lane_registry_id,
        "relationship_type": candidate.relationship_type,
        "direction": candidate.direction,
        "from_palimpsest_id": from_id,
        "to_palimpsest_id": to_id,
        "evidence_palimpsest_id": candidate.evidence_palimpsest_id,
        "evidence_row_type_registry_id": candidate.evidence_row_type_registry_id,
        "evidence_source_lane_registry_id": candidate.evidence_source_lane_registry_id,
        "evidence_child_id": candidate.evidence_child_id,
        "evidence_child_table": candidate.evidence_child_table,
        "evidence_type_stable_id": candidate.evidence_type_stable_id,
        "evidence_source_system": candidate.evidence_source_system,
        "evidence_source_record_id": candidate.evidence_source_record_id,
        "evidence_source_version": candidate.evidence_source_version,
        "evidence_privacy_level": candidate.evidence_privacy_level,
        "evidence_event_at": candidate.evidence_event_at,
        "evidence_captured_at": candidate.evidence_captured_at,
        "evidence_content_hash": candidate.evidence_content_hash,
        "evidence_lineage": candidate.evidence_lineage,
        "evidence": candidate.evidence,
        "trust_state": candidate.trust_state,
        "privacy_level": candidate.privacy_level,
        "state": candidate.state,
        "valid_from": candidate.valid_from,
        "valid_to": candidate.valid_to,
        "asserted_at": candidate.asserted_at,
        "captured_at": candidate.captured_at,
        "lineage": candidate.lineage,
        "metadata": candidate.metadata,
    }


def _validate_relationship_evidence(
    conn: Any,
    candidate: RelationshipCandidate,
    evidence_row: Mapping[str, Any],
    evidence_source: Mapping[str, Any],
) -> None:
    """Prove the edge's exact source evidence exists in its typed Child table."""

    ensure_not_broader(
        candidate.evidence_privacy_level,
        evidence_row["privacy_default"],
        "relationship evidence Child",
    )
    ensure_not_broader(
        candidate.evidence_privacy_level,
        evidence_source["privacy_default"],
        "relationship evidence Child",
    )
    if candidate.evidence_child_table != "agentops":
        evidence_identity = ChildIdentity(
            child_table=candidate.evidence_child_table,
            child_id=candidate.evidence_child_id,
            row_type_registry_id=candidate.evidence_row_type_registry_id,
            source_lane_registry_id=candidate.evidence_source_lane_registry_id,
            palimpsest_id=candidate.evidence_palimpsest_id,
            row_type=evidence_row["row_type"],
            source_lane_id=evidence_source["source_lane_id"],
            type_stable_id=candidate.evidence_type_stable_id,
            source_system=candidate.evidence_source_system,
            source_record_id=candidate.evidence_source_record_id,
            source_version=candidate.evidence_source_version,
            privacy_level=candidate.evidence_privacy_level,
            event_at=candidate.evidence_event_at,
            captured_at=candidate.evidence_captured_at,
            content_hash=candidate.evidence_content_hash,
            lineage=candidate.evidence_lineage,
        )
        _load_typed_child(conn, evidence_identity, evidence_row)
        return

    _, _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT agentops_id, registry_id, source_lane_registry_id, palimpsest_id,
                   logical_key, version, privacy_level::text AS privacy_level,
                   effective_at, created_at, content_hash::text AS content_hash
            FROM agentops
            WHERE agentops_id = %s
            """,
            (candidate.evidence_child_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise ProjectionContractError("relationship evidence Agent Ops Child row does not exist")
    expected_stable_id = f"{row['logical_key']}:v{row['version']}"
    expected = {
        "registry_id": candidate.evidence_row_type_registry_id,
        "source_lane_registry_id": candidate.evidence_source_lane_registry_id,
        "palimpsest_id": candidate.evidence_palimpsest_id,
        "version": candidate.evidence_source_version,
        "privacy_level": candidate.evidence_privacy_level,
        "effective_at": candidate.evidence_event_at,
        "created_at": candidate.evidence_captured_at,
        "content_hash": candidate.evidence_content_hash,
    }
    mismatches = [name for name, value in expected.items() if row[name] != value]
    if candidate.evidence_source_system != "agentops":
        mismatches.append("evidence_source_system")
    if candidate.evidence_type_stable_id != expected_stable_id:
        mismatches.append("evidence_type_stable_id")
    if candidate.evidence_source_record_id != expected_stable_id:
        mismatches.append("evidence_source_record_id")
    if mismatches:
        raise ProjectionContractError(
            "relationship evidence does not match immutable Agent Ops Child: "
            + ", ".join(sorted(set(mismatches)))
        )


def insert_relationship(conn: Any, candidate: RelationshipCandidate) -> RelationshipResult:
    """Insert one immutable, idempotent version into the shared relationship layer."""

    _, Json, RealDictCursor = _db_helpers()
    lane = _fetch_registry(conn, candidate.relationship_lane_registry_id, "relationship_lane")
    if lane["child_table"] != "suite_relationship_edges":
        raise ProjectionContractError("relationship lane is not registered to the shared edge layer")
    ensure_not_broader(candidate.privacy_level, lane["privacy_default"], "relationship")

    evidence_row = _fetch_registry(conn, candidate.evidence_row_type_registry_id, "row_type")
    evidence_source = _fetch_registry(
        conn, candidate.evidence_source_lane_registry_id, "source_lane"
    )
    if (
        evidence_row["child_table"] != candidate.evidence_child_table
        or evidence_source["child_table"] != candidate.evidence_child_table
    ):
        raise ProjectionContractError("relationship evidence does not match its Child registries")

    from_id, to_id = _canonical_endpoints(candidate)
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, privacy_level::text AS privacy_level
            FROM palimpsest
            WHERE palimpsest_id IN (%s, %s, %s)
            """,
            (from_id, to_id, candidate.evidence_palimpsest_id),
        )
        fathers = {row["palimpsest_id"]: dict(row) for row in cursor.fetchall()}
    for label, father_id in (
        ("from", from_id),
        ("to", to_id),
        ("evidence", candidate.evidence_palimpsest_id),
    ):
        father = fathers.get(father_id)
        if father is None:
            raise ProjectionContractError(f"relationship {label} Father endpoint does not exist")
        ensure_not_broader(
            candidate.privacy_level,
            father["privacy_level"],
            f"relationship {label} endpoint",
        )

    _validate_relationship_evidence(conn, candidate, evidence_row, evidence_source)
    ensure_not_broader(
        candidate.privacy_level,
        candidate.evidence_privacy_level,
        "relationship evidence Child",
    )

    stable_id = stable_uuid(
        "relationship",
        candidate.relationship_lane_registry_id,
        candidate.relationship_type,
        candidate.direction,
        from_id,
        to_id,
    )
    edge_id = stable_uuid("relationship.version", stable_id, candidate.version)
    payload = _relationship_payload(candidate, stable_id, from_id, to_id)
    relationship_hash = sha256_json(payload)
    _lock_durable_identity(conn, stable_id)

    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT relationship_edge_id, version, relationship_hash::text AS relationship_hash
            FROM suite_relationship_edges
            WHERE relationship_stable_id = %s
            ORDER BY version DESC
            LIMIT 1
            FOR UPDATE
            """,
            (stable_id,),
        )
        current = cursor.fetchone()
        supersedes = None
        if current is None:
            if candidate.version != 1:
                raise StaleVersionError("the first relationship version must be 1")
        else:
            current_version = int(current["version"])
            if candidate.version < current_version:
                raise StaleVersionError(
                    f"relationship version {candidate.version} is older than {current_version}"
                )
            if candidate.version == current_version:
                if current["relationship_hash"] != relationship_hash:
                    raise DeterminismError(
                        f"relationship version {candidate.version} produced different output"
                    )
                return RelationshipResult(
                    edge_id, stable_id, "unchanged", candidate.version, relationship_hash
                )
            if candidate.version != current_version + 1:
                raise StaleVersionError(
                    f"relationship version must advance exactly from {current_version} to {current_version + 1}"
                )
            supersedes = current["relationship_edge_id"]

        cursor.execute(
            """
            INSERT INTO suite_relationship_edges(
                relationship_edge_id, relationship_stable_id, version,
                relationship_lane_registry_id, relationship_type, direction,
                from_palimpsest_id, to_palimpsest_id,
                evidence_palimpsest_id, evidence_row_type_registry_id,
                evidence_source_lane_registry_id, evidence_child_id,
                evidence_child_table, evidence_type_stable_id,
                evidence_source_system, evidence_source_record_id, evidence_source_version,
                evidence_privacy_level, evidence_event_at, evidence_captured_at,
                evidence_content_hash, evidence_lineage, evidence, trust_state, privacy_level,
                state, valid_from, valid_to, asserted_at, captured_at,
                supersedes_relationship_edge_id, relationship_hash, lineage, metadata
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s
            )
            """,
            (
                edge_id,
                stable_id,
                candidate.version,
                candidate.relationship_lane_registry_id,
                candidate.relationship_type,
                candidate.direction,
                from_id,
                to_id,
                candidate.evidence_palimpsest_id,
                candidate.evidence_row_type_registry_id,
                candidate.evidence_source_lane_registry_id,
                candidate.evidence_child_id,
                candidate.evidence_child_table,
                candidate.evidence_type_stable_id,
                candidate.evidence_source_system,
                candidate.evidence_source_record_id,
                candidate.evidence_source_version,
                candidate.evidence_privacy_level,
                candidate.evidence_event_at,
                candidate.evidence_captured_at,
                candidate.evidence_content_hash,
                Json(dict(candidate.evidence_lineage)),
                Json(dict(candidate.evidence)),
                candidate.trust_state,
                candidate.privacy_level,
                candidate.state,
                candidate.valid_from,
                candidate.valid_to,
                candidate.asserted_at,
                candidate.captured_at,
                supersedes,
                relationship_hash,
                Json(dict(candidate.lineage)),
                Json(dict(candidate.metadata)),
            ),
        )
    return RelationshipResult(edge_id, stable_id, "inserted", candidate.version, relationship_hash)


def read_relationships(conn: Any, father_id: uuid.UUID) -> tuple[Mapping[str, Any], ...]:
    """Read latest valid shared edges for one Father identity."""

    _, _, RealDictCursor = _db_helpers()
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT *, 'source: palimpsest father relationship' AS source_label
            FROM suite_current_relationship_edges
            WHERE from_palimpsest_id = %s OR to_palimpsest_id = %s
            ORDER BY relationship_type, relationship_stable_id
            """,
            (father_id, father_id),
        )
        return tuple(dict(row) for row in cursor.fetchall())
