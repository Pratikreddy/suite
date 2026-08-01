"""Accepted Palimpsest Father projections searched with PostgreSQL FTS."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Iterable, Mapping


SEARCH_SCHEMA_VERSION = "suite-father-search-v1"
PRIVACY_LEVELS = frozenset({"private", "internal", "public_safe"})
_FILTER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")


class FatherSearchError(ValueError):
    pass


def _ensure_idle(connection: Any) -> None:
    try:
        from psycopg2.extensions import TRANSACTION_STATUS_IDLE
    except ImportError as exc:  # pragma: no cover
        raise FatherSearchError("psycopg2 is required for Father search") from exc
    if connection.get_transaction_status() != TRANSACTION_STATUS_IDLE:
        raise FatherSearchError("Father search requires an idle PostgreSQL connection")


def _filters(values: Iterable[str] | None, *, name: str) -> tuple[str, ...]:
    normalized = tuple(sorted({str(value).strip() for value in (values or ()) if str(value).strip()}))
    for value in normalized:
        if not _FILTER_RE.fullmatch(value):
            raise FatherSearchError(f"invalid {name}: {value!r}")
    return normalized


def _privacy(values: Iterable[str] | None) -> tuple[str, ...]:
    normalized = tuple(sorted({str(value).strip().lower() for value in (values or PRIVACY_LEVELS)}))
    if not normalized or set(normalized) - PRIVACY_LEVELS:
        raise FatherSearchError("privacy_levels must contain supported explicit values")
    return normalized


def _timestamp(value: datetime | str | None, name: str) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise FatherSearchError(f"{name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise FatherSearchError(f"{name} must include a timezone")
    return parsed.astimezone(UTC)


def normalize_search_filters(
    *,
    privacy_levels: Iterable[str] | None = None,
    source_systems: Iterable[str] | None = None,
    kinds: Iterable[str] | None = None,
    event_from: datetime | str | None = None,
    event_to: datetime | str | None = None,
) -> dict[str, Any]:
    start = _timestamp(event_from, "event_from")
    end = _timestamp(event_to, "event_to")
    if start and end and end < start:
        raise FatherSearchError("event_to cannot be earlier than event_from")
    return {
        "privacy_levels": _privacy(privacy_levels),
        "source_systems": _filters(source_systems, name="source_system"),
        "kinds": _filters(kinds, name="kind"),
        "event_from": start,
        "event_to": end,
    }


def father_search_generation(connection: Any) -> int:
    _ensure_idle(connection)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT generation FROM suite_father_search_state WHERE singleton = TRUE"
            )
            raw = cursor.fetchone()
        connection.rollback()
    except Exception:
        connection.rollback()
        raise
    if raw is None:
        raise FatherSearchError("Father search generation row is missing")
    return int(raw[0])


def _mapping(cursor: Any, raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    names = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
    return dict(zip(names, raw, strict=True))


def _snippet(row: Mapping[str, Any], query: str, length: int = 360) -> str:
    text = re.sub(
        r"\s+",
        " ",
        " ".join(
            str(row.get(name) or "") for name in ("title", "summary", "body_text")
        ),
    ).strip()
    if len(text) <= length:
        return text
    lowered = text.lower()
    terms = re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
    position = min((lowered.find(term) for term in terms if lowered.find(term) >= 0), default=0)
    start = max(0, position - length // 4)
    value = text[start : start + length].strip()
    return ("..." if start else "") + value + ("..." if start + length < len(text) else "")


def search_father(
    connection: Any,
    query: str,
    *,
    limit: int = 25,
    privacy_levels: Iterable[str] | None = None,
    source_systems: Iterable[str] | None = None,
    kinds: Iterable[str] | None = None,
    event_from: datetime | str | None = None,
    event_to: datetime | str | None = None,
) -> dict[str, Any]:
    """Search only active Father rows; model Fathers are accepted by 0005's gate."""

    q = str(query or "").strip()
    if not q or len(q) > 500:
        raise FatherSearchError("query must contain 1 to 500 characters")
    row_limit = max(1, min(int(limit), 100))
    filters = normalize_search_filters(
        privacy_levels=privacy_levels,
        source_systems=source_systems,
        kinds=kinds,
        event_from=event_from,
        event_to=event_to,
    )
    clauses = [
        "state = 'active'",
        "privacy_level::text = ANY(%s)",
        "search_document @@ websearch_to_tsquery('simple', %s)",
    ]
    where_parameters: list[Any] = [list(filters["privacy_levels"]), q]
    if filters["source_systems"]:
        clauses.append("source_system = ANY(%s)")
        where_parameters.append(list(filters["source_systems"]))
    if filters["kinds"]:
        clauses.append("kind = ANY(%s)")
        where_parameters.append(list(filters["kinds"]))
    if filters["event_from"]:
        clauses.append("event_at >= %s")
        where_parameters.append(filters["event_from"])
    if filters["event_to"]:
        clauses.append("event_at <= %s")
        where_parameters.append(filters["event_to"])
    parameters = [q, *where_parameters, row_limit]
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                f"""
                SELECT
                    palimpsest_id, row_type_registry_id, source_lane_registry_id,
                    type_stable_id, kind, title, summary, body_text, state::text,
                    source_system, source_record_id, source_uri, event_at, captured_at,
                    privacy_level::text, content_hash, tags, links, metadata, annotation,
                    ts_rank_cd(search_document, websearch_to_tsquery('simple', %s)) AS fts_rank
                FROM palimpsest
                WHERE {' AND '.join(clauses)}
                ORDER BY fts_rank DESC, event_at DESC, palimpsest_id
                LIMIT %s
                """,
                parameters,
            )
            rows = [_mapping(cursor, row) for row in cursor.fetchall()]
            cursor.execute(
                "SELECT generation FROM suite_father_search_state WHERE singleton = TRUE"
            )
            generation = int(cursor.fetchone()["generation"])
        connection.rollback()
    except Exception:
        connection.rollback()
        raise
    results = []
    for row in rows:
        row["snippet"] = _snippet(row, q)
        row["palimpsest_id"] = str(row["palimpsest_id"])
        row["row_type_registry_id"] = str(row["row_type_registry_id"])
        row["source_lane_registry_id"] = str(row["source_lane_registry_id"])
        row["fts_rank"] = float(row["fts_rank"] or 0.0)
        results.append(row)
    return {
        "schema_version": SEARCH_SCHEMA_VERSION,
        "status": "ok" if results else "empty",
        "query": q,
        "limit": row_limit,
        "filters": {
            "privacy_levels": list(filters["privacy_levels"]),
            "source_systems": list(filters["source_systems"]),
            "kinds": list(filters["kinds"]),
            "event_from": filters["event_from"].isoformat() if filters["event_from"] else "",
            "event_to": filters["event_to"].isoformat() if filters["event_to"] else "",
        },
        "father_generation": generation,
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "accepted_only": True,
        "results": results,
    }
