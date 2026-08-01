"""Redis-first product reads with mandatory PostgreSQL fallback.

Redis stores only short-lived serialized responses. The loader is the durable
PostgreSQL/Father read and is invoked only for a miss, stale value, or Redis
failure.
"""

from __future__ import annotations

import hashlib
import json
import time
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


def invalidate_aichat_reads(redis_client: RedisClient | None) -> dict[str, Any]:
    """Delete only Redis-first AI Chat list/detail responses after an import."""

    if redis_client is None:
        return {"status": "redis_disabled", "keys": 0}
    cursor = 0
    deleted = 0
    matched = 0
    try:
        while True:
            response = redis_client.execute(
                "SCAN", cursor, "MATCH", "suite:read:v1:aichats.*", "COUNT", 200
            )
            if not isinstance(response, list) or len(response) != 2:
                raise RedisUnavailable("Redis SCAN returned an invalid response")
            cursor = int(response[0])
            keys = response[1] if isinstance(response[1], list) else []
            for key in keys:
                matched += 1
                deleted += redis_client.delete(key.decode() if isinstance(key, bytes) else str(key))
            if cursor == 0:
                break
    except RedisUnavailable:
        return {"status": "redis_unavailable", "keys": matched, "deleted": deleted}
    return {"status": "invalidated", "keys": matched, "deleted": deleted}


def invalidate_meeting_reads(redis_client: RedisClient | None) -> dict[str, Any]:
    """Delete only Meeting list/detail response keys after extraction finishes."""
    if redis_client is None:
        return {"status": "redis_disabled", "keys": 0}
    cursor = 0
    deleted = matched = 0
    try:
        while True:
            response = redis_client.execute("SCAN", cursor, "MATCH", "suite:read:v1:meetings.*", "COUNT", 200)
            if not isinstance(response, list) or len(response) != 2:
                raise RedisUnavailable("Redis SCAN returned an invalid response")
            cursor = int(response[0])
            keys = response[1] if isinstance(response[1], list) else []
            for key in keys:
                matched += 1
                deleted += redis_client.delete(key.decode() if isinstance(key, bytes) else str(key))
            if cursor == 0:
                break
    except RedisUnavailable:
        return {"status": "redis_unavailable", "keys": matched, "deleted": deleted}
    return {"status": "invalidated", "keys": matched, "deleted": deleted}


def invalidate_father_browse_reads(redis_client: RedisClient | None) -> dict[str, Any]:
    """Delete Father browse pages after a collector changes product rows."""
    if redis_client is None:
        return {"status": "redis_disabled", "keys": 0}
    cursor = 0
    deleted = matched = 0
    try:
        while True:
            response = redis_client.execute("SCAN", cursor, "MATCH", "suite:read:v1:father.browse:*", "COUNT", 200)
            if not isinstance(response, list) or len(response) != 2:
                raise RedisUnavailable("Redis SCAN returned an invalid response")
            cursor = int(response[0])
            keys = response[1] if isinstance(response[1], list) else []
            for key in keys:
                matched += 1
                deleted += redis_client.delete(key.decode() if isinstance(key, bytes) else str(key))
            if cursor == 0:
                break
    except RedisUnavailable:
        return {"status": "redis_unavailable", "keys": matched, "deleted": deleted}
    return {"status": "invalidated", "keys": matched, "deleted": deleted}


def invalidate_x_reads(redis_client: RedisClient | None) -> dict[str, Any]:
    """Delete only X list responses after a completed pull."""
    if redis_client is None:
        return {"status": "redis_disabled", "keys": 0}
    cursor = 0
    deleted = matched = 0
    try:
        while True:
            response = redis_client.execute("SCAN", cursor, "MATCH", "suite:read:v1:x.posts:*", "COUNT", 200)
            if not isinstance(response, list) or len(response) != 2:
                raise RedisUnavailable("Redis SCAN returned an invalid response")
            cursor = int(response[0])
            keys = response[1] if isinstance(response[1], list) else []
            for key in keys:
                matched += 1
                deleted += redis_client.delete(key.decode() if isinstance(key, bytes) else str(key))
            if cursor == 0:
                break
    except RedisUnavailable:
        return {"status": "redis_unavailable", "keys": matched, "deleted": deleted}
    return {"status": "invalidated", "keys": matched, "deleted": deleted}


def invalidate_read_namespace(redis_client: RedisClient | None, namespace: str) -> dict[str, Any]:
    if redis_client is None:
        return {"status":"redis_disabled","keys":0}
    cursor = deleted = matched = 0
    try:
        while True:
            response = redis_client.execute("SCAN",cursor,"MATCH",f"suite:read:v1:{namespace}:*","COUNT",200)
            cursor = int(response[0])
            for key in response[1] if isinstance(response[1],list) else []:
                matched += 1
                deleted += redis_client.delete(key.decode() if isinstance(key,bytes) else str(key))
            if cursor == 0:
                break
    except RedisUnavailable:
        return {"status":"redis_unavailable","keys":matched,"deleted":deleted}
    return {"status":"invalidated","keys":matched,"deleted":deleted}


def redis_first_read(
    redis_client: RedisClient | None,
    *,
    key: str,
    loader: Callable[[], dict[str, Any]],
    ttl_seconds: int = 30,
) -> dict[str, Any]:
    started = time.monotonic()
    miss = "disabled"
    if redis_client is not None:
        try:
            raw = redis_client.get(key)
            if raw is not None:
                value = json.loads(raw.decode("utf-8"))
                if isinstance(value, dict) and isinstance(value.get("payload"), dict):
                    payload = dict(value["payload"])
                    payload["cache"] = {
                        "status": "redis_hit", "key": key,
                        "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
                    }
                    return payload
                miss = "invalid"
            else:
                miss = "miss"
        except (RedisUnavailable, UnicodeDecodeError, json.JSONDecodeError):
            miss = "unavailable"
    postgres_started = time.monotonic()
    payload = loader()
    payload["cache"] = {
        "status": f"postgres_fallback_{miss}", "key": key,
        "postgres_ms": round((time.monotonic() - postgres_started) * 1000, 2),
        "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
    }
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
