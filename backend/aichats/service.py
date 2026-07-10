"""Product reads for compact AI Chat conversation Fathers and message Children."""

from __future__ import annotations

from typing import Any

from psycopg2.extras import RealDictCursor


class AIChatQueryError(ValueError):
    pass


def list_conversations(
    connection: Any,
    *,
    limit: int = 50,
    lane: str = "",
    query: str = "",
) -> dict[str, Any]:
    if not 1 <= limit <= 100:
        raise AIChatQueryError("limit must be between 1 and 100")
    if lane and lane not in {"chatgpt_web", "claude_web", "claude_local", "codex_local"}:
        raise AIChatQueryError("invalid source lane")
    clauses = ["kind = 'aichat.conversation'", "state = 'active'"]
    params: list[Any] = []
    if lane:
        clauses.append("metadata ->> 'source_lane' = %s")
        params.append(lane)
    if query.strip():
        clauses.append("search_document @@ websearch_to_tsquery('simple', %s)")
        params.append(query.strip())
    where = " AND ".join(clauses)
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(f"SELECT count(*)::bigint AS total FROM palimpsest WHERE {where}", params)
        total = int(cursor.fetchone()["total"])
        cursor.execute(
            f"""
            SELECT palimpsest_id, title, summary, event_at, captured_at,
                   metadata ->> 'source_lane' AS source_lane,
                   (metadata ->> 'message_count')::bigint AS message_count,
                   metadata -> 'models' AS models,
                   (metadata ->> 'input_tokens')::bigint AS input_tokens,
                   (metadata ->> 'output_tokens')::bigint AS output_tokens,
                   (metadata ->> 'total_tokens')::bigint AS total_tokens,
                   metadata -> 'compression' AS compression
            FROM palimpsest
            WHERE {where}
            ORDER BY event_at DESC, palimpsest_id DESC
            LIMIT %s
            """,
            [*params, limit],
        )
        rows = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    return {
        "schema_version": "suite-aichat-conversations-v1",
        "source_label": "source: palimpsest father",
        "count_unit": "conversations",
        "total_conversations": total,
        "rows": rows,
    }


def conversation_detail(connection: Any, father_id: str) -> dict[str, Any] | None:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT palimpsest_id, title, summary, event_at, captured_at, metadata
            FROM palimpsest
            WHERE palimpsest_id = %s AND kind = 'aichat.conversation' AND state = 'active'
            """,
            (father_id,),
        )
        father = cursor.fetchone()
        if father is None:
            connection.rollback()
            return None
        cursor.execute(
            """
            SELECT DISTINCT ON (type_stable_id)
                   aichat_id, session_id, message_id, parent_message_id,
                   role, model, content_text, input_tokens, output_tokens,
                   total_tokens, event_at, source_lane_id, source_version
            FROM aichats
            WHERE palimpsest_id = %s AND NOT is_tombstone
            ORDER BY type_stable_id, source_version DESC
            """,
            (father_id,),
        )
        messages = [dict(row) for row in cursor.fetchall()]
        messages.sort(key=lambda row: (row["event_at"], row["message_id"], row["aichat_id"]))
        cursor.execute(
            """
            SELECT evidence_kind::text AS row_type, count(*)::bigint AS count,
                   coalesce(sum(input_tokens), 0)::bigint AS input_tokens,
                   coalesce(sum(output_tokens), 0)::bigint AS output_tokens,
                   coalesce(sum(total_tokens), 0)::bigint AS total_tokens
            FROM (
                SELECT DISTINCT ON (source_lane_id, source_record_id, evidence_kind)
                       evidence_kind, input_tokens, output_tokens, total_tokens
                FROM aichat_import_evidence
                WHERE source_lane_id = %s AND session_id = %s
                ORDER BY source_lane_id, source_record_id, evidence_kind, version DESC
            ) current_evidence
            GROUP BY evidence_kind ORDER BY evidence_kind
            """,
            (father["metadata"]["source_lane"], father["metadata"]["session_id"]),
        )
        evidence_counts = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    return {
        "schema_version": "suite-aichat-conversation-detail-v1",
        "source_label": "conversation: palimpsest father; messages: child table/internal",
        "conversation": dict(father),
        "message_count": len(messages),
        "messages": messages,
        "admin_evidence_counts": evidence_counts,
    }
