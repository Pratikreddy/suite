"""Redis-first product reads with mandatory PostgreSQL fallback.

Redis stores only short-lived serialized responses. The loader is the durable
PostgreSQL/Father read and is invoked only for a miss, stale value, or Redis
failure.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from backend.search.cache import RedisClient, RedisUnavailable


def cache_key(namespace: str, identity: Mapping[str, Any]) -> str:
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), default=str).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    return f"suite:read:v1:{namespace}:{digest}"


def calendar_day_cache_key(day: str, timezone_name: str, stream: str = "") -> str:
    return cache_key(
        "father.calendar_day",
        {
            "contract": "source-time-v2",
            "date": str(day),
            "timezone": str(timezone_name),
            "stream": str(stream),
        },
    )


def invalidate_calendar_days(
    redis_client: RedisClient | None,
    connection: Any,
    father_ids: Iterable[str],
    *,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Delete only Calendar Day keys affected by completed Father writes."""

    normalized = tuple(dict.fromkeys(str(value) for value in father_ids if str(value)))
    if not normalized:
        return {"status": "no_fathers", "keys": 0}
    from backend.projection.timeline import timeline_stream

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT (event_at AT TIME ZONE %s)::date::text, kind
            FROM palimpsest
            WHERE palimpsest_id = ANY(%s::uuid[])
            """,
            (timezone_name, list(normalized)),
        )
        affected = {(str(day), timeline_stream(str(kind))) for day, kind in cursor.fetchall()}
    connection.rollback()
    keys = {
        calendar_day_cache_key(day, timezone_name, stream)
        for day, stream in affected
    } | {
        calendar_day_cache_key(day, timezone_name, "")
        for day, _stream in affected
    }
    if redis_client is None:
        return {"status": "redis_disabled", "keys": len(keys)}
    deleted = 0
    try:
        for key in sorted(keys):
            deleted += redis_client.delete(key)
    except RedisUnavailable:
        return {"status": "redis_unavailable", "keys": len(keys), "deleted": deleted}
    return {"status": "invalidated", "keys": len(keys), "deleted": deleted}


def redis_first_read(
    redis_client: RedisClient | None,
    *,
    key: str,
    loader: Callable[[], dict[str, Any]],
    ttl_seconds: int = 30,
) -> dict[str, Any]:
    miss = "disabled"
    if redis_client is not None:
        try:
            raw = redis_client.get(key)
            if raw is not None:
                value = json.loads(raw.decode("utf-8"))
                if isinstance(value, dict) and isinstance(value.get("payload"), dict):
                    payload = dict(value["payload"])
                    payload["cache"] = {"status": "redis_hit", "key": key}
                    return payload
                miss = "invalid"
            else:
                miss = "miss"
        except (RedisUnavailable, UnicodeDecodeError, json.JSONDecodeError):
            miss = "unavailable"
    payload = loader()
    payload["cache"] = {"status": f"postgres_fallback_{miss}", "key": key}
    if redis_client is not None:
        try:
            redis_client.setex(
                key,
                max(1, min(int(ttl_seconds), 300)),
                json.dumps({"payload": payload}, sort_keys=True, separators=(",", ":"), default=str).encode(),
            )
            payload["cache"]["refill"] = "written"
        except RedisUnavailable:
            payload["cache"]["refill"] = "redis_unavailable"
    return payload
