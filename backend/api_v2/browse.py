"""Cursor-paged Father product browsing and real database facets."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Iterable, Mapping

from psycopg2.extras import RealDictCursor

from .pagination import decode_cursor, encode_cursor


_FILTER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,119}$")
_PRIVACY = frozenset({"private", "internal", "public_safe"})
_ALLOWED_QUERY = frozenset(
    {"limit", "cursor", "privacy", "source", "kind", "tag", "event_from", "event_to"}
)


class FatherBrowseError(ValueError):
    pass


def _limit(value: Any) -> int:
    try:
        parsed = 25 if value in (None, "") else int(value)
    except (TypeError, ValueError) as exc:
        raise FatherBrowseError("limit must be an integer") from exc
    if not 1 <= parsed <= 100:
        raise FatherBrowseError("limit must be between 1 and 100")
    return parsed


def _values(values: Iterable[Any], *, name: str) -> tuple[str, ...]:
    normalized = tuple(sorted({str(value).strip() for value in values if str(value).strip()}))
    if len(normalized) > 50 or any(not _FILTER_RE.fullmatch(value) for value in normalized):
        raise FatherBrowseError(f"invalid {name} filter")
    return normalized


def _timestamp(value: Any, *, name: str) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise FatherBrowseError(f"{name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise FatherBrowseError(f"{name} must include a timezone")
    return parsed.astimezone(UTC)


def _facet(cursor: Any, query: str, parameters: list[Any]) -> list[dict[str, Any]]:
    cursor.execute(query, parameters)
    result = []
    for row in cursor.fetchall():
        values = list(row.values()) if isinstance(row, Mapping) else list(row)
        result.append({"value": str(values[0]), "count": int(values[1])})
    return result


def browse_father(
    connection: Any,
    query: Any,
    *,
    signal_only: bool = False,
) -> dict[str, Any]:
    unknown = set(query.keys()) - _ALLOWED_QUERY
    if unknown:
        raise FatherBrowseError(f"unsupported query parameter: {sorted(unknown)[0]}")
    row_limit = _limit(query.get("limit"))
    privacy = _values(query.getlist("privacy"), name="privacy") or tuple(sorted(_PRIVACY))
    if set(privacy) - _PRIVACY:
        raise FatherBrowseError("invalid privacy filter")
    sources = _values(query.getlist("source"), name="source")
    kinds = _values(query.getlist("kind"), name="kind")
    tags = _values(query.getlist("tag"), name="tag")
    event_from = _timestamp(query.get("event_from"), name="event_from")
    event_to = _timestamp(query.get("event_to"), name="event_to")
    if event_from and event_to and event_to < event_from:
        raise FatherBrowseError("event_to cannot be earlier than event_from")

    clauses = ["state = 'active'", "privacy_level::text = ANY(%s)"]
    parameters: list[Any] = [list(privacy)]
    if sources:
        clauses.append("source_system = ANY(%s)")
        parameters.append(list(sources))
    if kinds:
        clauses.append("kind = ANY(%s)")
        parameters.append(list(kinds))
    if tags:
        clauses.append("tags && %s::text[]")
        parameters.append(list(tags))
    if event_from:
        clauses.append("event_at >= %s")
        parameters.append(event_from)
    if event_to:
        clauses.append("event_at <= %s")
        parameters.append(event_to)
    if signal_only:
        clauses.append(
            """
            (
                kind ~* '(^|[_.-])signals?($|[_.-])'
                OR tags && ARRAY['signal', 'signals']::text[]
                OR annotation ? 'signal'
                OR annotation ? 'signal_strength'
                OR metadata ? 'signal'
                OR metadata ? 'signal_strength'
            )
            """
        )
    where_sql = " AND ".join(f"({clause})" for clause in clauses)
    page_clauses = list(clauses)
    page_parameters = list(parameters)
    cursor_value = str(query.get("cursor") or "").strip()
    if cursor_value:
        try:
            cursor_time, cursor_id = decode_cursor(
                cursor_value,
                namespace="father-signals" if signal_only else "father-browse",
            )
        except ValueError as exc:
            raise FatherBrowseError("cursor is invalid") from exc
        page_clauses.append("(event_at, palimpsest_id) < (%s, %s)")
        page_parameters.extend((cursor_time, cursor_id))
    page_where_sql = " AND ".join(f"({clause})" for clause in page_clauses)

    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(f"SELECT count(*) AS total FROM palimpsest WHERE {where_sql}", parameters)
            total = int(cursor.fetchone()["total"])
            source_facets = _facet(
                cursor,
                f"""
                SELECT source_system, count(*) FROM palimpsest
                WHERE {where_sql}
                GROUP BY source_system ORDER BY count(*) DESC, source_system LIMIT 100
                """,
                parameters,
            )
            kind_facets = _facet(
                cursor,
                f"""
                SELECT kind, count(*) FROM palimpsest
                WHERE {where_sql}
                GROUP BY kind ORDER BY count(*) DESC, kind LIMIT 100
                """,
                parameters,
            )
            privacy_facets = _facet(
                cursor,
                f"""
                SELECT privacy_level::text, count(*) FROM palimpsest
                WHERE {where_sql}
                GROUP BY privacy_level ORDER BY count(*) DESC, privacy_level
                """,
                parameters,
            )
            tag_facets = _facet(
                cursor,
                f"""
                SELECT tag, count(*)
                FROM palimpsest CROSS JOIN LATERAL unnest(tags) AS tag
                WHERE {where_sql}
                GROUP BY tag ORDER BY count(*) DESC, tag LIMIT 100
                """,
                parameters,
            )
            cursor.execute(
                f"""
                SELECT palimpsest_id, kind, title, summary,
                       left(COALESCE(NULLIF(summary, ''), body_text), 500) AS snippet,
                       source_system, source_record_id, source_uri,
                       event_at, captured_at, privacy_level::text AS privacy_level,
                       tags, links,
                       COALESCE(NULLIF(annotation ->> 'signal', ''),
                                NULLIF(metadata ->> 'signal', ''), '') AS signal,
                       COALESCE(NULLIF(annotation ->> 'signal_strength', ''),
                                NULLIF(metadata ->> 'signal_strength', ''), '') AS signal_strength,
                       COALESCE(NULLIF(annotation ->> 'trust_state', ''),
                                NULLIF(metadata ->> 'trust_state', ''), '') AS trust_state,
                       jsonb_array_length(links) AS evidence_count
                FROM palimpsest
                WHERE {page_where_sql}
                ORDER BY event_at DESC, palimpsest_id DESC
                LIMIT %s
                """,
                [*page_parameters, row_limit + 1],
            )
            raw_rows = [dict(row) for row in cursor.fetchall()]
        connection.rollback()
    except Exception:
        connection.rollback()
        raise

    has_more = len(raw_rows) > row_limit
    rows = raw_rows[:row_limit]
    next_cursor = ""
    if has_more and rows:
        last = rows[-1]
        next_cursor = encode_cursor(
            "father-signals" if signal_only else "father-browse",
            last["event_at"],
            last["palimpsest_id"],
        )
    return {
        "schema_version": "suite-father-browse-v1",
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "signal_only": signal_only,
        "total": total,
        "limit": row_limit,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "filters": {
            "privacy": list(privacy),
            "source": list(sources),
            "kind": list(kinds),
            "tag": list(tags),
            "event_from": event_from.isoformat() if event_from else "",
            "event_to": event_to.isoformat() if event_to else "",
        },
        "facets": {
            "sources": source_facets,
            "kinds": kind_facets,
            "privacy": privacy_facets,
            "tags": tag_facets,
        },
        "rows": rows,
    }
