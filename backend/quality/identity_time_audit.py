"""Child/Father identity, folding-ratio, source-lane, and timestamp audit.

This is a repeatable cleanliness gate. It never repairs data and never invents
timestamps; unknowns are attributed to the Child source lane that supplied them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg2 import sql


@dataclass(frozen=True)
class ChildSpec:
    table: str
    id_column: str
    registry_column: str = "row_type_registry_id"
    event_column: str = "event_at"
    metadata_column: str = "lineage"
    many_to_one: bool = False
    versioned_projection: bool = True


SPECS = (
    ChildSpec(
        "agentops", "agentops_id", "registry_id", "effective_at", "metadata_json",
        versioned_projection=False,
    ),
    ChildSpec("aichats", "aichat_id", many_to_one=True),
    ChildSpec("x", "x_id"),
    ChildSpec("meetings", "meeting_id"),
    ChildSpec("media", "media_id"),
    ChildSpec("finances", "finance_id"),
    ChildSpec("gmail", "gmail_id"),
    ChildSpec("communications", "communication_id"),
    ChildSpec("switchboard", "switchboard_id"),
    ChildSpec("notes", "note_id"),
    ChildSpec("articles", "article_id"),
    ChildSpec("maps", "map_id"),
    ChildSpec("charts", "chart_id"),
    ChildSpec("youtube", "youtube_id"),
    ChildSpec("website_events", "website_event_id"),
)


class CleanlinessAuditError(RuntimeError):
    pass


def _table_exists(connection: Any, table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{table}",))
        return bool(cursor.fetchone()[0])


def _time_expressions(spec: ChildSpec) -> tuple[sql.Composed, sql.Composed, sql.Composed]:
    event = sql.Identifier(spec.event_column)
    metadata = sql.Identifier(spec.metadata_column)
    unknown = sql.SQL(
        "(extract(year from child.{event}) = 1970 "
        "OR lower(coalesce(child.{metadata}->>'date_confidence','')) = 'unknown')"
    ).format(event=event, metadata=metadata)
    date_only = sql.SQL(
        "(NOT {unknown} AND child.{event}::time = time '00:00:00' "
        "AND lower(coalesce(child.{metadata}->>'event_time_precision', "
        "child.{metadata}->>'time_precision', 'date_only')) "
        "IN ('date','day','date_only','unknown_time'))"
    ).format(unknown=unknown, event=event, metadata=metadata)
    full = sql.SQL("(NOT {unknown} AND NOT {date_only})").format(
        unknown=unknown, date_only=date_only
    )
    return unknown, date_only, full


def _audit_spec(connection: Any, spec: ChildSpec) -> list[dict[str, Any]]:
    if not _table_exists(connection, spec.table):
        return []
    unknown, date_only, full = _time_expressions(spec)
    if spec.many_to_one:
        father_identity_test = sql.SQL(
            "father.source_lane_registry_id <> child.source_lane_registry_id "
            "OR father.type_stable_id <> child.source_lane_id || ':' || child.session_id "
            "OR father.kind <> 'aichat.conversation'"
        )
        time_mismatch = sql.SQL("false")
    else:
        father_identity_test = sql.SQL(
            "father.row_type_registry_id <> child.{registry} "
            "OR father.source_lane_registry_id <> child.source_lane_registry_id"
        ).format(registry=sql.Identifier(spec.registry_column))
        time_mismatch = sql.SQL("father.event_at <> child.{event}").format(
            event=sql.Identifier(spec.event_column)
        )
        if spec.versioned_projection:
            # Typed Child tables retain append-only source versions while
            # Father is the current projection. Compare Father only with the
            # newest Child version, never with superseded history.
            time_mismatch = sql.SQL(
                "({mismatch}) AND NOT EXISTS ("
                "SELECT 1 FROM {table} newer "
                "WHERE newer.palimpsest_id = child.palimpsest_id "
                "AND (newer.source_version, newer.created_at, newer.{id_column}) "
                "> (child.source_version, child.created_at, child.{id_column})"
                ")"
            ).format(
                mismatch=time_mismatch,
                table=sql.Identifier(spec.table),
                id_column=sql.Identifier(spec.id_column),
            )
    query = sql.SQL(
        """
        SELECT lane.source_lane_id,
               count(*)::bigint AS child_rows,
               count(DISTINCT child.palimpsest_id)::bigint AS linked_father_rows,
               count(*) FILTER (WHERE father.palimpsest_id IS NULL)::bigint AS missing_father,
               count(*) FILTER (WHERE father.palimpsest_id IS NOT NULL AND ({identity_test}))::bigint
                   AS identity_or_lane_mismatch,
               count(*) FILTER (WHERE father.palimpsest_id IS NOT NULL AND ({time_mismatch}))::bigint
                   AS event_time_mismatch,
               count(*) FILTER (WHERE {unknown})::bigint AS unknown_date,
               count(*) FILTER (WHERE {date_only})::bigint AS date_only,
               count(*) FILTER (WHERE {full})::bigint AS full_timestamp
        FROM {table} child
        JOIN suite_data_registry lane
          ON lane.registry_id = child.source_lane_registry_id
         AND lane.registry_level = 'source_lane'
        LEFT JOIN palimpsest father ON father.palimpsest_id = child.palimpsest_id
        GROUP BY lane.source_lane_id
        ORDER BY lane.source_lane_id
        """
    ).format(
        table=sql.Identifier(spec.table),
        identity_test=father_identity_test,
        time_mismatch=time_mismatch,
        unknown=unknown,
        date_only=date_only,
        full=full,
    )
    with connection.cursor() as cursor:
        cursor.execute(query)
        names = [column.name for column in cursor.description]
        rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    for row in rows:
        child_count = int(row["child_rows"])
        father_count = int(row["linked_father_rows"])
        row["child_table"] = spec.table
        if spec.many_to_one:
            row["folding_rule"] = "many_messages_to_one_conversation"
        elif child_count > father_count:
            row["folding_rule"] = "version_history_to_current_father"
        else:
            row["folding_rule"] = "one_to_one"
        row["child_to_father_ratio"] = (
            f"{child_count / father_count:.2f}:1" if father_count else "unlinked"
        )
        for key in (
            "child_rows", "linked_father_rows", "missing_father",
            "identity_or_lane_mismatch", "event_time_mismatch",
            "unknown_date", "date_only", "full_timestamp",
        ):
            row[key] = int(row[key])
    return rows


def _reverse_orphans(connection: Any) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for spec in SPECS:
        if not _table_exists(connection, spec.table):
            continue
        if spec.many_to_one:
            query = sql.SQL(
                """
                SELECT lane.source_lane_id, count(*)::bigint
                FROM palimpsest father
                JOIN suite_data_registry row_type ON row_type.registry_id = father.row_type_registry_id
                JOIN suite_data_registry lane ON lane.registry_id = father.source_lane_registry_id
                WHERE father.state = 'active'
                  AND row_type.child_table = 'aichats' AND row_type.row_type = 'conversation'
                  AND NOT EXISTS (
                      SELECT 1 FROM aichats child
                      WHERE child.palimpsest_id = father.palimpsest_id
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM aichat_import_evidence evidence
                      WHERE evidence.session_id = father.source_record_id
                        AND evidence.source_lane_id = lane.source_lane_id
                  )
                GROUP BY lane.source_lane_id
                """
            )
        else:
            query = sql.SQL(
                """
                SELECT lane.source_lane_id, count(*)::bigint
                FROM palimpsest father
                JOIN suite_data_registry row_type ON row_type.registry_id = father.row_type_registry_id
                JOIN suite_data_registry lane ON lane.registry_id = father.source_lane_registry_id
                WHERE father.state = 'active' AND row_type.child_table = {table_name}
                  AND NOT EXISTS (
                      SELECT 1 FROM {table} child
                      WHERE child.palimpsest_id = father.palimpsest_id
                  )
                GROUP BY lane.source_lane_id
                """
            ).format(table=sql.Identifier(spec.table), table_name=sql.Literal(spec.table))
        with connection.cursor() as cursor:
            cursor.execute(query)
            for lane, count in cursor.fetchall():
                if int(count):
                    issues.append({
                        "code": "father_without_child_or_evidence",
                        "child_table": spec.table,
                        "source_lane_id": str(lane),
                        "count": int(count),
                    })
    return issues


def _repository_evidence(connection: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for table, father_column in (
        ("repos", "palimpsest_id"),
        ("repo_checkouts", "palimpsest_id"),
        ("repo_mentions", "source_palimpsest_id"),
    ):
        if not _table_exists(connection, table):
            continue
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    "SELECT count(*)::bigint, count(*) FILTER (WHERE father.palimpsest_id IS NULL)::bigint "
                    "FROM {table} child LEFT JOIN palimpsest father ON father.palimpsest_id = child.{father}"
                ).format(table=sql.Identifier(table), father=sql.Identifier(father_column))
            )
            total, missing = cursor.fetchone()
        result[table] = {
            "rows": int(total),
            "missing_father": int(missing),
            "classification": "repository_admin_evidence_not_calendar_activity",
        }
    return result


def run_cleanliness_audit(connection: Any) -> dict[str, Any]:
    """Return a deterministic report; issue counts fail the gate, unknown times do not."""

    source_lanes: list[dict[str, Any]] = []
    for spec in SPECS:
        source_lanes.extend(_audit_spec(connection, spec))
    issues = _reverse_orphans(connection)
    for row in source_lanes:
        for code in ("missing_father", "identity_or_lane_mismatch", "event_time_mismatch"):
            if row[code]:
                issues.append({
                    "code": code,
                    "child_table": row["child_table"],
                    "source_lane_id": row["source_lane_id"],
                    "count": row[code],
                })
    repositories = _repository_evidence(connection)
    for table, row in repositories.items():
        if row["missing_father"]:
            issues.append({"code": "missing_father", "child_table": table, "count": row["missing_father"]})
    connection.rollback()
    return {
        "schema_version": "suite-cleanliness-v1",
        "status": "clean" if not issues else "failed",
        "source_lane_ratios_and_time": source_lanes,
        "repository_admin_evidence": repositories,
        "issues": issues,
        "unknown_policy": "diagnose_at_child_source_lane; never invent a timestamp",
    }


def assert_clean(connection: Any) -> dict[str, Any]:
    result = run_cleanliness_audit(connection)
    if result["issues"]:
        raise CleanlinessAuditError(f"Suite cleanliness gate found {len(result['issues'])} issue groups")
    return result
