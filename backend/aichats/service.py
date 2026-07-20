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
    clauses = [
        "kind = 'aichat.conversation'",
        "state = 'active'",
        "coalesce(metadata ->> 'product_chat', 'true') = 'true'",
    ]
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


def conversation_summary(connection: Any) -> dict[str, Any]:
    """Return small, exact Father/Child totals for the product header."""
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT count(*)::bigint AS conversations,
                   coalesce(sum((metadata ->> 'message_count')::bigint), 0)::bigint AS messages,
                   coalesce(sum((metadata ->> 'input_tokens')::bigint), 0)::bigint AS input_tokens,
                   coalesce(sum((metadata ->> 'output_tokens')::bigint), 0)::bigint AS output_tokens,
                   coalesce(sum((metadata ->> 'total_tokens')::bigint), 0)::bigint AS total_tokens
            FROM palimpsest
            WHERE kind = 'aichat.conversation' AND state = 'active'
            """
        )
        totals = dict(cursor.fetchone())
        cursor.execute(
            """
            SELECT metadata ->> 'source_lane' AS source_lane, count(*)::bigint AS conversations
            FROM palimpsest
            WHERE kind = 'aichat.conversation' AND state = 'active'
            GROUP BY metadata ->> 'source_lane' ORDER BY conversations DESC, source_lane
            """
        )
        lanes = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    return {
        "schema_version": "suite-aichat-summary-v1",
        "source_label": "source: palimpsest father",
        "totals": totals,
        "source_lanes": lanes,
    }


def conversation_detail(
    connection: Any,
    father_id: str,
    *,
    limit: int = 100,
    offset: int = 0,
    view: str = "chat",
) -> dict[str, Any] | None:
    if not 1 <= limit <= 200:
        raise AIChatQueryError("limit must be between 1 and 200")
    if not 0 <= offset <= 1_000_000:
        raise AIChatQueryError("offset must be between 0 and 1000000")
    if view not in {"chat", "data"}:
        raise AIChatQueryError("view must be chat or data")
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
        product_filter = "" if view == "data" else """
            WHERE source_lane_id <> 'codex_local' OR (
                (role = 'assistant' AND message_id LIKE 'msg\\_%%' ESCAPE '\\')
                OR (
                    role = 'user'
                    AND content_text NOT LIKE '# AGENTS.md instructions for %%'
                    AND content_text NOT LIKE 'The following is the Codex agent history%%'
                    AND content_text NOT LIKE '<permissions instructions>%%'
                )
            )
        """
        cursor.execute(
            f"""
            WITH current_messages AS (
                SELECT DISTINCT ON (type_stable_id)
                       aichat_id, session_id, message_id, parent_message_id,
                       role, model, content_text, input_tokens, output_tokens,
                       total_tokens, event_at, source_lane_id, source_version
                FROM aichats
                WHERE palimpsest_id = %s AND NOT is_tombstone
                ORDER BY type_stable_id, source_version DESC
            ), visible_messages AS (
                SELECT * FROM current_messages
                {product_filter}
            )
            SELECT *, count(*) OVER()::bigint AS total_available
            FROM visible_messages
            ORDER BY event_at, message_id, aichat_id
            LIMIT %s OFFSET %s
            """,
            (father_id, limit, offset),
        )
        messages = [dict(row) for row in cursor.fetchall()]
        total_messages = int(messages[0].pop("total_available")) if messages else 0
        if not messages and offset:
            cursor.execute(
                f"""WITH current_messages AS (
                       SELECT DISTINCT ON (type_stable_id) * FROM aichats
                       WHERE palimpsest_id = %s AND NOT is_tombstone
                       ORDER BY type_stable_id, source_version DESC
                   ), visible_messages AS (
                       SELECT * FROM current_messages {product_filter}
                   ) SELECT count(*)::bigint AS count FROM visible_messages""",
                (father_id,),
            )
            total_messages = int(cursor.fetchone()["count"])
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
        "message_count": total_messages,
        "returned_messages": len(messages),
        "offset": offset,
        "limit": limit,
        "view": view,
        "has_more": offset + len(messages) < total_messages,
        "next_offset": offset + len(messages) if offset + len(messages) < total_messages else None,
        "messages": messages,
        "admin_evidence_counts": evidence_counts,
    }
