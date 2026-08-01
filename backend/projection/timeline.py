"""Exact PostgreSQL Father timeline summaries, independent of page limits or caches."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class TimelineSummaryError(ValueError):
    pass


def timeline_stream(kind: str) -> str:
    """Map a Father kind to the existing visible Suite stream."""

    value = str(kind or "")
    if value == "aichat.conversation":
        return "ai_chat"
    if value.startswith("agentops."):
        return "agentops"
    if value == "collector.media":
        return "media"
    if value.startswith("collector."):
        lane = value.removeprefix("collector.")
        if lane == "meetings":
            return "meeting"
        if lane == "finances":
            return "finance"
        return "webs" if lane == "website_events" else lane
    return "other"


def _time_precision(event_at: datetime, metadata: dict[str, Any]) -> str:
    declared = str(
        metadata.get("event_time_precision")
        or metadata.get("time_precision")
        or metadata.get("timestamp_precision")
        or ""
    ).strip().lower()
    if str(metadata.get("date_confidence") or "").lower() == "unknown":
        return "unknown_date"
    if declared in {"unknown", "unknown_date"}:
        return "unknown_date"
    if declared in {"date", "day", "date_only", "unknown_time"}:
        return "date_only"
    if declared in {"second", "millisecond", "microsecond", "minute", "hour", "timestamp"}:
        return "timestamp"
    # Old imports frequently encoded a date-only value as midnight. Without an
    # explicit precision claim, displaying that as a real midnight is misleading.
    return "date_only" if event_at.timetz().replace(tzinfo=None) == time.min else "timestamp"


def _uses_pull_date_fallback(kind: str, metadata: dict[str, Any]) -> bool:
    basis = str(metadata.get("event_time_basis") or "").strip().lower()
    if basis in {"captured", "capture", "imported", "import", "observed", "pulled"}:
        return True
    return False


def calendar_day(
    connection: Any,
    *,
    day: str,
    timezone_name: str = "Asia/Kolkata",
    stream: str = "",
) -> dict[str, Any]:
    """Return one complete Calendar Day directly from active Father rows."""

    selected = _parse_date(day, "date")
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise TimelineSummaryError("timezone is not recognized") from exc
    wanted_stream = str(stream or "").strip()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH calendar_contract AS (
                SELECT array_agg(item.value::uuid) AS allowed_row_type_ids
                FROM suite_data_registry lane
                CROSS JOIN LATERAL jsonb_array_elements_text(
                    lane.rules -> 'allowed_row_type_registry_ids'
                ) item
                WHERE lane.registry_level = 'consumption_lane'
                  AND lane.child_table = 'palimpsest'
                  AND lane.consumption_lane_id = 'on_this_day'
                  AND lane.is_active
            )
            SELECT father.palimpsest_id, father.row_type_registry_id,
                   father.source_lane_registry_id, father.kind, father.title,
                   father.summary,
                   CASE WHEN father.kind = 'aichat.conversation' THEN ''
                        ELSE left(father.body_text, 4000) END AS body_excerpt,
                   father.source_system, father.source_record_id,
                   father.source_uri, father.event_at, father.tags, father.links,
                   father.metadata, source_lane.source_lane_id
            FROM palimpsest father
            CROSS JOIN calendar_contract contract
            JOIN suite_data_registry source_lane
              ON source_lane.registry_id = father.source_lane_registry_id
            WHERE father.state = 'active'
              AND father.row_type_registry_id = ANY(contract.allowed_row_type_ids)
              AND source_lane.is_active
              AND (father.event_at AT TIME ZONE %s)::date = %s
            ORDER BY father.event_at, father.palimpsest_id
            """,
            (timezone_name, selected),
        )
        columns = [description.name for description in cursor.description]
        raw_rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    connection.rollback()

    rows: list[dict[str, Any]] = []
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    pull_date_fallback_count = 0
    for raw in raw_rows:
        row_stream = timeline_stream(str(raw["kind"]))
        if wanted_stream and row_stream != wanted_stream:
            continue
        event_at = raw["event_at"]
        metadata = dict(raw.get("metadata") or {})
        pull_date_fallback = _uses_pull_date_fallback(str(raw["kind"]), metadata)
        precision = "pull_date_fallback" if pull_date_fallback else _time_precision(event_at, metadata)
        local_event = event_at.astimezone(zone)
        if precision == "unknown_date":
            time_key, time_label = "unknown_date", "Unknown date"
        elif precision == "pull_date_fallback":
            time_key, time_label = "00:00", "Pull date; source time unknown"
            pull_date_fallback_count += 1
        elif precision == "date_only":
            time_key, time_label = "date_only", "Time unknown"
        else:
            time_key, time_label = local_event.strftime("%H:00"), local_event.strftime("%H:%M")
        links = raw.get("links") if isinstance(raw.get("links"), list) else []
        open_url = str(raw.get("source_uri") or "")
        if not open_url.startswith(("http://", "https://")):
            open_url = next(
                (
                    str(link.get("url"))
                    for link in links
                    if isinstance(link, dict)
                    and str(link.get("url") or "").startswith(("http://", "https://"))
                ),
                "",
            )
        item = {
            "palimpsest_id": str(raw["palimpsest_id"]),
            "row_type_registry_id": str(raw["row_type_registry_id"]),
            "source_lane_registry_id": str(raw["source_lane_registry_id"]),
            "kind": str(raw["kind"]),
            "stream": row_stream,
            "title": str(raw["title"]),
            "summary": str(raw.get("summary") or "")[:500],
            "body_excerpt": str(raw.get("body_excerpt") or ""),
            "source_system": str(raw["source_system"]),
            "source_lane_id": str(raw.get("source_lane_id") or ""),
            "source_record_id": str(raw["source_record_id"]),
            "event_at": event_at.isoformat(),
            "time_precision": precision,
            "time_label": time_label,
            "time_bucket": time_key,
            "open_url": open_url,
            "tags": list(raw.get("tags") or []),
        }
        rows.append(item)
        group = groups.setdefault(
            (time_key, row_stream),
            {
                "time_bucket": time_key,
                "time_label": time_key if precision in {"timestamp", "pull_date_fallback"} else time_label,
                "stream": row_stream,
                "count": 0,
            },
        )
        group["count"] += 1

    ordered_groups = sorted(
        groups.values(),
        key=lambda item: (
            item["time_bucket"] in {"date_only", "unknown_date"},
            item["time_bucket"],
            item["stream"],
        ),
    )
    return {
        "schema_version": "father-calendar-day-v1",
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "date": selected.isoformat(),
        "timezone": timezone_name,
        "stream": wanted_stream,
        "total": len(rows),
        "pull_date_fallback_count": pull_date_fallback_count,
        "groups": ordered_groups,
        "rows": rows,
    }


def timeline_items(
    connection: Any,
    *,
    timezone_name: str = "Asia/Kolkata",
    stream: str = "",
    date_from: str = "",
    date_to: str = "",
    month_day: str = "",
    month: str = "",
    limit: int = 1200,
) -> dict[str, Any]:
    """Return exact approved Father identities for one Calendar/Wiki drill scope."""

    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise TimelineSummaryError("timezone is not recognized") from exc
    wanted_stream = str(stream or "").strip()
    if not 1 <= int(limit) <= 5000:
        raise TimelineSummaryError("limit must be between 1 and 5000")
    start = _parse_date(date_from, "date_from") if date_from else None
    end = _parse_date(date_to, "date_to") if date_to else None
    if start and end and end < start:
        raise TimelineSummaryError("date_to cannot precede date_from")
    if month_day:
        try:
            datetime.strptime(f"2000-{month_day}", "%Y-%m-%d")
        except ValueError as exc:
            raise TimelineSummaryError("month_day must be MM-DD") from exc
    month_number = 0
    if month:
        try:
            month_number = int(month)
        except ValueError as exc:
            raise TimelineSummaryError("month must be 1-12") from exc
        if not 1 <= month_number <= 12:
            raise TimelineSummaryError("month must be 1-12")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH calendar_contract AS (
                SELECT array_agg(item.value::uuid) AS allowed_row_type_ids
                FROM suite_data_registry lane
                CROSS JOIN LATERAL jsonb_array_elements_text(
                    lane.rules -> 'allowed_row_type_registry_ids'
                ) item
                WHERE lane.registry_level = 'consumption_lane'
                  AND lane.child_table = 'palimpsest'
                  AND lane.consumption_lane_id = 'on_this_day'
                  AND lane.is_active
            )
            SELECT father.palimpsest_id, father.row_type_registry_id,
                   father.source_lane_registry_id, father.kind, father.title,
                   father.summary,
                   CASE WHEN father.kind = 'aichat.conversation' THEN ''
                        ELSE left(father.body_text, 4000) END AS body_excerpt,
                   father.source_system, father.source_record_id,
                   father.source_uri, father.event_at, father.tags, father.links,
                   father.metadata, source_lane.source_lane_id
            FROM palimpsest father
            CROSS JOIN calendar_contract contract
            JOIN suite_data_registry source_lane
              ON source_lane.registry_id = father.source_lane_registry_id
            WHERE father.state = 'active'
              AND father.row_type_registry_id = ANY(contract.allowed_row_type_ids)
              AND source_lane.is_active
              AND (%s::date IS NULL OR (father.event_at AT TIME ZONE %s)::date >= %s::date)
              AND (%s::date IS NULL OR (father.event_at AT TIME ZONE %s)::date <= %s::date)
              AND (%s = '' OR to_char(father.event_at AT TIME ZONE %s, 'MM-DD') = %s)
              AND (%s = 0 OR extract(month FROM father.event_at AT TIME ZONE %s) = %s)
            ORDER BY father.event_at DESC, father.palimpsest_id DESC
            LIMIT %s
            """,
            (
                start, timezone_name, start,
                end, timezone_name, end,
                month_day, timezone_name, month_day,
                month_number, timezone_name, month_number,
                50_001 if wanted_stream else int(limit) + 1,
            ),
        )
        columns = [description.name for description in cursor.description]
        raw_rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    connection.rollback()
    if not wanted_stream and len(raw_rows) > int(limit):
        raw_rows = raw_rows[: int(limit)]
    rows = []
    for raw in raw_rows:
        row_stream = timeline_stream(str(raw["kind"]))
        if wanted_stream and row_stream != wanted_stream:
            continue
        event_at = raw["event_at"]
        metadata = dict(raw.get("metadata") or {})
        precision = _time_precision(event_at, metadata)
        local_event = event_at.astimezone(zone)
        links = raw.get("links") if isinstance(raw.get("links"), list) else []
        open_url = str(raw.get("source_uri") or "")
        if not open_url.startswith(("http://", "https://")):
            open_url = next((str(link.get("url")) for link in links if isinstance(link, dict) and str(link.get("url") or "").startswith(("http://", "https://"))), "")
        rows.append({
            "palimpsest_id": str(raw["palimpsest_id"]),
            "row_type_registry_id": str(raw["row_type_registry_id"]),
            "source_lane_registry_id": str(raw["source_lane_registry_id"]),
            "kind": str(raw["kind"]),
            "stream": row_stream,
            "title": str(raw["title"]),
            "summary": str(raw.get("summary") or "")[:500],
            "body_excerpt": str(raw.get("body_excerpt") or ""),
            "source_system": str(raw["source_system"]),
            "source_lane_id": str(raw.get("source_lane_id") or ""),
            "source_record_id": str(raw["source_record_id"]),
            "event_at": event_at.isoformat(),
            "time_precision": precision,
            "time_label": "Unknown date" if precision == "unknown_date" else "Time unknown" if precision == "date_only" else local_event.strftime("%H:%M"),
            "time_bucket": "unknown_date" if precision == "unknown_date" else "date_only" if precision == "date_only" else local_event.strftime("%H:00"),
            "open_url": open_url,
            "tags": list(raw.get("tags") or []),
        })
        if len(rows) >= int(limit):
            break
    return {
        "schema_version": "father-timeline-items-v1",
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "stream": wanted_stream,
        "limit": int(limit),
        "total": len(rows),
        "rows": rows,
    }


def _parse_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise TimelineSummaryError(f"{name} must be an ISO date") from exc


def timeline_summary(
    connection: Any,
    *,
    grain: str,
    date_from: str,
    date_to: str,
    timezone_name: str = "Asia/Kolkata",
    kinds: Sequence[str] = (),
) -> dict[str, Any]:
    if grain not in {"day", "month", "year"}:
        raise TimelineSummaryError("grain must be day, month, or year")
    start = _parse_date(date_from, "date_from")
    end = _parse_date(date_to, "date_to")
    if end < start:
        raise TimelineSummaryError("date_to cannot precede date_from")
    if (end - start).days > 40_000:
        raise TimelineSummaryError("timeline range is too large")
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise TimelineSummaryError("timezone is not recognized") from exc
    normalized_kinds = tuple(sorted({str(kind).strip() for kind in kinds if str(kind).strip()}))
    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH calendar_contract AS (
                SELECT array_agg(item.value::uuid) AS allowed_row_type_ids
                FROM suite_data_registry lane
                CROSS JOIN LATERAL jsonb_array_elements_text(
                    lane.rules -> 'allowed_row_type_registry_ids'
                ) item
                WHERE lane.registry_level = 'consumption_lane'
                  AND lane.child_table = 'palimpsest'
                  AND lane.consumption_lane_id = 'on_this_day'
                  AND lane.is_active
            )
            SELECT date_trunc(%s, father.event_at AT TIME ZONE %s)::date AS bucket,
                   father.kind,
                   count(*)::bigint AS row_count
            FROM palimpsest father
            CROSS JOIN calendar_contract contract
            WHERE father.state = 'active'
              AND father.row_type_registry_id = ANY(contract.allowed_row_type_ids)
              AND (father.event_at AT TIME ZONE %s)::date BETWEEN %s AND %s
              AND (%s::text[] = '{}'::text[] OR father.kind = ANY(%s::text[]))
            GROUP BY bucket, father.kind
            ORDER BY bucket, father.kind
            """,
            (
                grain,
                timezone_name,
                timezone_name,
                start,
                end,
                list(normalized_kinds),
                list(normalized_kinds),
            ),
        )
        raw = cursor.fetchall()
    connection.rollback()
    grouped: dict[date, dict[str, int]] = {}
    for bucket, kind, row_count in raw:
        grouped.setdefault(bucket, {})[str(kind)] = int(row_count)
    buckets = [
        {
            "bucket": bucket.isoformat(),
            "label": "Unknown date" if bucket.year == 1970 else bucket.isoformat(),
            "unknown_date": bucket.year == 1970,
            "total": sum(by_kind.values()),
            "by_kind": by_kind,
        }
        for bucket, by_kind in grouped.items()
    ]
    return {
        "schema_version": "father-timeline-summary-v1",
        "source": "palimpsest father",
        "count_basis": "exact PostgreSQL grouped Father rows",
        "grain": grain,
        "timezone": timezone_name,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "filters": {"kinds": list(normalized_kinds)},
        "total": sum(bucket["total"] for bucket in buckets),
        "buckets": buckets,
    }
