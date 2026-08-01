from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.ids import palimpsest_id, registry_id, stable_uuid
from backend.db.migrate import MIGRATIONS_DIR, apply_migrations, verify_database
from backend.db.scratch import temporary_scratch_database
from backend.projection import (
    AdminReadContext,
    ChildIdentity,
    DeterminismError,
    FatherProjection,
    PrivacyBoundaryError,
    ProjectionContractError,
    RelationshipCandidate,
    StaleVersionError,
    insert_relationship,
    project_child,
    read_child_admin,
    read_father,
    read_relationships,
)


RELATIONSHIP_LANE_ID = uuid.UUID("8b38da4c-d5eb-5a0a-bc27-bcad64a61859")


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _child(
    *,
    row_registry_id: uuid.UUID,
    source_registry_id: uuid.UUID,
    logical_id: str,
    version: int,
    text: str,
    when: datetime,
) -> ChildIdentity:
    father_id = palimpsest_id(row_registry_id, source_registry_id, logical_id)
    return ChildIdentity(
        child_table="task6_notes",
        child_id=stable_uuid("test.task6.child", logical_id, version),
        row_type_registry_id=row_registry_id,
        source_lane_registry_id=source_registry_id,
        palimpsest_id=father_id,
        row_type="note",
        source_lane_id="task6_direct",
        type_stable_id=logical_id,
        source_system="task6",
        source_record_id=logical_id,
        source_version=version,
        privacy_level="internal",
        event_at=when,
        captured_at=when + timedelta(minutes=version),
        content_hash=_sha(text),
        lineage={"ingest_run_id": f"scratch-run-{logical_id}-{version}"},
    )


def _insert_child(conn, child: ChildIdentity, title: str, text: str) -> None:
    from psycopg2.extras import Json

    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO task6_notes(
                task6_note_id, row_type_registry_id, source_lane_registry_id,
                palimpsest_id, row_type, source_lane_id, type_stable_id,
                source_system, source_record_id, source_version, privacy_level,
                event_at, captured_at, content_hash, lineage,
                document_title, verbatim_text
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                child.child_id,
                child.row_type_registry_id,
                child.source_lane_registry_id,
                child.palimpsest_id,
                child.row_type,
                child.source_lane_id,
                child.type_stable_id,
                child.source_system,
                child.source_record_id,
                child.source_version,
                child.privacy_level,
                child.event_at,
                child.captured_at,
                child.content_hash,
                Json(dict(child.lineage)),
                title,
                text,
            ),
        )


def _projection(title: str, text: str, *, privacy: str = "internal") -> FatherProjection:
    return FatherProjection(
        kind="task6.note",
        title=title,
        summary=text[:80],
        body_text=text,
        privacy_level=privacy,  # type: ignore[arg-type]
        tags=("task6", "scratch"),
        links=({"kind": "source", "url": "https://example.invalid/task6"},),
        metadata={"projection": "scratch-example"},
        annotation={"reviewed": False},
    )


def _install_scratch_child_contract(
    conn,
    row_registry_id: uuid.UUID,
    source_registry_id: uuid.UUID,
) -> None:
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO suite_data_registry(
                registry_id, registry_level, child_table, row_type,
                data_id_column, identity_namespace, privacy_default, description
            ) VALUES (%s, 'row_type', 'task6_notes', 'note', 'task6_note_id', %s,
                      'internal', 'Scratch-only typed note row')
            """,
            (
                row_registry_id,
                stable_uuid("namespace", "task6_notes", "note"),
            ),
        )
        cursor.execute(
            """
            INSERT INTO suite_data_registry(
                registry_id, registry_level, child_table, source_lane_id,
                data_id_column, identity_namespace, privacy_default, description
            ) VALUES (%s, 'source_lane', 'task6_notes', 'task6_direct',
                      'task6_note_id', %s, 'internal', 'Scratch-only direct source')
            """,
            (
                source_registry_id,
                stable_uuid("namespace", "task6_notes", "task6_direct"),
            ),
        )
        cursor.execute(
            """
            CREATE TABLE task6_notes (
                task6_note_id UUID PRIMARY KEY,
                row_type_registry_id UUID NOT NULL
                    REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
                source_lane_registry_id UUID NOT NULL
                    REFERENCES suite_data_registry(registry_id) ON DELETE RESTRICT,
                palimpsest_id UUID NOT NULL
                    REFERENCES palimpsest(palimpsest_id) ON DELETE RESTRICT
                    DEFERRABLE INITIALLY DEFERRED,
                row_type TEXT NOT NULL,
                source_lane_id TEXT NOT NULL,
                type_stable_id TEXT NOT NULL,
                source_system TEXT NOT NULL,
                source_record_id TEXT NOT NULL,
                source_version INTEGER NOT NULL CHECK (source_version > 0),
                privacy_level suite_privacy_level NOT NULL,
                event_at TIMESTAMPTZ NOT NULL,
                captured_at TIMESTAMPTZ NOT NULL,
                content_hash suite_sha256 NOT NULL,
                lineage suite_json_object NOT NULL,
                document_title TEXT NOT NULL,
                verbatim_text TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
                UNIQUE (source_system, source_record_id, source_version)
            )
            """
        )
        cursor.execute(
            """
            CREATE TRIGGER trg_task6_note_identity
            BEFORE INSERT ON task6_notes
            FOR EACH ROW EXECUTE FUNCTION suite_validate_typed_child_identity()
            """
        )
        cursor.execute(
            """
            CREATE TRIGGER trg_task6_note_immutable
            BEFORE UPDATE OR DELETE ON task6_notes
            FOR EACH ROW EXECUTE FUNCTION suite_reject_typed_child_mutation()
            """
        )
    conn.commit()


@pytest.mark.skipif(
    not os.environ.get("SUITE_TEST_ADMIN_DSN"),
    reason="SUITE_TEST_ADMIN_DSN is required for the PostgreSQL scratch test",
)
def test_typed_child_projection_and_shared_relationship_e2e(tmp_path: Path) -> None:
    from psycopg2 import DatabaseError

    migrations = tmp_path / "task6_migrations"
    migrations.mkdir()
    for filename in (
        "0001_core.sql",
        "0002_agentops.sql",
        "0003_projection_relationships.sql",
    ):
        shutil.copy2(MIGRATIONS_DIR / filename, migrations / filename)

    row_registry_id = registry_id("row_type", "task6_notes", "note")
    source_registry_id = registry_id("source_lane", "task6_notes", "task6_direct")
    when = datetime(2026, 7, 9, 10, 0, tzinfo=UTC)
    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]

    with temporary_scratch_database(admin_dsn) as (_, dsn):
        applied = apply_migrations(dsn, migrations)
        assert applied["applied_now"] == [
            "0001_core.sql",
            "0002_agentops.sql",
            "0003_projection_relationships.sql",
        ]
        assert verify_database(dsn, migrations)["status"] == "ok"
        conn = connect(dsn)
        try:
            _install_scratch_child_contract(conn, row_registry_id, source_registry_id)

            v1_text = "Verbatim source version one."
            first = _child(
                row_registry_id=row_registry_id,
                source_registry_id=source_registry_id,
                logical_id="note-one",
                version=1,
                text=v1_text,
                when=when,
            )
            _insert_child(conn, first, "First note", v1_text)
            inserted = project_child(conn, first, _projection("First note", v1_text))
            assert inserted.status == "inserted"
            assert project_child(conn, first, _projection("First note", v1_text)).status == "unchanged"
            conn.commit()

            father = read_father(conn, first.palimpsest_id)
            assert father is not None
            assert father["source_label"] == "source: palimpsest father"
            assert father["body_text"] == v1_text
            with conn.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM palimpsest")
                assert cursor.fetchone()[0] == 1

            with pytest.raises(ProjectionContractError, match="AdminReadContext"):
                read_child_admin(conn, "task6_notes", None)  # type: ignore[arg-type]
            admin_rows = read_child_admin(
                conn,
                "task6_notes",
                AdminReadContext(actor="task6-test", reason="prove immutable source detail"),
            )
            assert admin_rows.source_label == "source: child table/internal"
            assert admin_rows.rows[0]["verbatim_text"] == v1_text

            v2_text = "Verbatim source version two, with a corrected fact."
            second = _child(
                row_registry_id=row_registry_id,
                source_registry_id=source_registry_id,
                logical_id="note-one",
                version=2,
                text=v2_text,
                when=when,
            )
            _insert_child(conn, second, "First note corrected", v2_text)
            updated = project_child(
                conn, second, _projection("First note corrected", v2_text)
            )
            assert updated.status == "updated"
            assert project_child(
                conn, second, _projection("First note corrected", v2_text)
            ).status == "unchanged"
            conn.commit()

            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT source_version, verbatim_text FROM task6_notes ORDER BY source_version"
                )
                assert cursor.fetchall() == [(1, v1_text), (2, v2_text)]
                cursor.execute("SELECT count(*) FROM palimpsest")
                assert cursor.fetchone()[0] == 1

            with pytest.raises(DatabaseError) as immutable_error:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "UPDATE task6_notes SET verbatim_text = 'rewritten' WHERE task6_note_id = %s",
                        (first.child_id,),
                    )
            assert immutable_error.value.pgcode == "55000"
            conn.rollback()

            with pytest.raises(StaleVersionError):
                project_child(conn, first, _projection("First note", v1_text))
            with pytest.raises(DeterminismError):
                project_child(conn, second, _projection("Different output", v2_text))
            with pytest.raises(PrivacyBoundaryError):
                project_child(
                    conn,
                    second,
                    _projection("Unsafe public output", v2_text, privacy="public_safe"),
                )

            unsafe_child = replace(
                second,
                child_id=stable_uuid("test.task6.child", "note-one", 3),
                source_version=3,
                privacy_level="public_safe",
                captured_at=second.captured_at + timedelta(minutes=1),
                content_hash=_sha("unsafe raw source"),
                lineage={"ingest_run_id": "scratch-run-unsafe"},
            )
            with pytest.raises(DatabaseError) as child_privacy_error:
                _insert_child(conn, unsafe_child, "Unsafe source", "unsafe raw source")
            assert child_privacy_error.value.pgcode == "23514"
            conn.rollback()

            other_text = "A second immutable source entity."
            other = _child(
                row_registry_id=row_registry_id,
                source_registry_id=source_registry_id,
                logical_id="note-two",
                version=1,
                text=other_text,
                when=when + timedelta(hours=1),
            )
            _insert_child(conn, other, "Second note", other_text)
            assert project_child(
                conn, other, _projection("Second note", other_text)
            ).status == "inserted"
            conn.commit()

            edge = RelationshipCandidate(
                relationship_lane_registry_id=RELATIONSHIP_LANE_ID,
                relationship_type="supports",
                direction="directed",
                from_palimpsest_id=first.palimpsest_id,
                to_palimpsest_id=other.palimpsest_id,
                version=1,
                evidence_palimpsest_id=first.palimpsest_id,
                evidence_row_type_registry_id=first.row_type_registry_id,
                evidence_source_lane_registry_id=first.source_lane_registry_id,
                evidence_child_id=second.child_id,
                evidence_child_table=second.child_table,
                evidence_type_stable_id=second.type_stable_id,
                evidence_source_system=second.source_system,
                evidence_source_record_id=second.source_record_id,
                evidence_source_version=second.source_version,
                evidence_privacy_level=second.privacy_level,
                evidence_event_at=second.event_at,
                evidence_captured_at=second.captured_at,
                evidence_content_hash=second.content_hash,
                evidence_lineage=second.lineage,
                evidence={"quote": "corrected fact", "location": "body"},
                trust_state="verified",
                privacy_level="internal",
                valid_from=when,
                asserted_at=when + timedelta(hours=2),
                captured_at=when + timedelta(hours=2, minutes=1),
                lineage={"projector": "task6-scratch", "contract_version": 1},
                metadata={"reason": "scratch E2E"},
            )
            edge_insert = insert_relationship(conn, edge)
            assert edge_insert.status == "inserted"
            assert insert_relationship(conn, edge).status == "unchanged"
            conn.commit()

            edge_v2 = replace(
                edge,
                version=2,
                evidence={"quote": "corrected fact", "location": "body", "review": "confirmed"},
                metadata={"reason": "scratch E2E", "reviewed": True},
            )
            assert insert_relationship(conn, edge_v2).status == "inserted"
            assert insert_relationship(conn, edge_v2).status == "unchanged"
            conn.commit()

            with pytest.raises(DatabaseError) as edge_immutable_error:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE suite_relationship_edges
                        SET metadata = '{"rewritten":true}'
                        WHERE relationship_edge_id = %s
                        """,
                        (edge_insert.relationship_edge_id,),
                    )
            assert edge_immutable_error.value.pgcode == "55000"
            conn.rollback()

            relationships = read_relationships(conn, first.palimpsest_id)
            assert len(relationships) == 1
            assert relationships[0]["relationship_type"] == "supports"
            assert relationships[0]["version"] == 2
            assert relationships[0]["source_label"] == "source: palimpsest father relationship"
            assert "evidence_child_id" not in relationships[0]
            assert "evidence" not in relationships[0]

            missing_father = stable_uuid("test.task6.missing", "father")
            with pytest.raises(ProjectionContractError, match="does not exist"):
                insert_relationship(
                    conn,
                    replace(edge, from_palimpsest_id=missing_father),
                )
            with pytest.raises(PrivacyBoundaryError):
                insert_relationship(conn, replace(edge, privacy_level="public_safe"))

            with conn.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM suite_relationship_edges")
                assert cursor.fetchone()[0] == 2
                cursor.execute("SELECT count(*) FROM suite_current_relationship_edges")
                assert cursor.fetchone()[0] == 1
                cursor.execute(
                    """
                    SELECT version, supersedes_relationship_edge_id
                    FROM suite_relationship_edges
                    ORDER BY version
                    """
                )
                versions = cursor.fetchall()
                assert versions[0] == (1, None)
                assert versions[1][0] == 2 and versions[1][1] == edge_insert.relationship_edge_id
                cursor.execute(
                    """
                    SELECT count(*)
                    FROM pg_constraint
                    WHERE conrelid = 'suite_relationship_edges'::regclass
                      AND contype = 'f'
                    """
                )
                assert cursor.fetchone()[0] >= 7
        finally:
            conn.rollback()
            conn.close()
