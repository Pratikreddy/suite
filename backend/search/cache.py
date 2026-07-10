"""Redis-derived Father search cache with mandatory PostgreSQL fallback."""

from __future__ import annotations

import json
import socket
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable, Mapping

from backend.jobs.models import canonical_json, sha256_payload

from .father import father_search_generation, normalize_search_filters, search_father


CACHE_SCHEMA_VERSION = "suite-father-search-cache-v1"
CACHE_SOURCE = "postgresql.palimpsest"


class RedisUnavailable(RuntimeError):
    pass


class RedisClient:
    """Tiny RESP client so cache correctness does not require a Python package."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 6379,
        database: int = 0,
        password: str = "",
        timeout_seconds: float = 0.5,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.database = int(database)
        self.password = password
        self.timeout_seconds = max(0.05, min(float(timeout_seconds), 5.0))

    @staticmethod
    def _command(*parts: Any) -> bytes:
        encoded = [str(part).encode("utf-8") if not isinstance(part, bytes) else part for part in parts]
        body = [f"*{len(encoded)}\r\n".encode()]
        for part in encoded:
            body.extend((f"${len(part)}\r\n".encode(), part, b"\r\n"))
        return b"".join(body)

    @staticmethod
    def _line(handle: Any) -> bytes:
        line = handle.readline()
        if not line.endswith(b"\r\n"):
            raise RedisUnavailable("Redis returned a truncated response")
        return line[:-2]

    @classmethod
    def _response(cls, handle: Any) -> Any:
        prefix = handle.read(1)
        if prefix == b"+":
            return cls._line(handle).decode("utf-8", "replace")
        if prefix == b"-":
            raise RedisUnavailable(cls._line(handle).decode("utf-8", "replace"))
        if prefix == b":":
            return int(cls._line(handle))
        if prefix == b"$":
            length = int(cls._line(handle))
            if length == -1:
                return None
            value = handle.read(length)
            if handle.read(2) != b"\r\n":
                raise RedisUnavailable("Redis bulk response was truncated")
            return value
        if prefix == b"*":
            count = int(cls._line(handle))
            return [cls._response(handle) for _ in range(count)] if count >= 0 else None
        raise RedisUnavailable("Redis returned an unknown RESP prefix")

    def execute(self, *parts: Any) -> Any:
        try:
            with socket.create_connection(
                (self.host, self.port), timeout=self.timeout_seconds
            ) as connection:
                connection.settimeout(self.timeout_seconds)
                handle = connection.makefile("rb")
                if self.password:
                    connection.sendall(self._command("AUTH", self.password))
                    self._response(handle)
                if self.database:
                    connection.sendall(self._command("SELECT", self.database))
                    self._response(handle)
                connection.sendall(self._command(*parts))
                return self._response(handle)
        except (OSError, TimeoutError, ValueError) as exc:
            raise RedisUnavailable(f"Redis unavailable: {exc}") from exc

    def get(self, key: str) -> bytes | None:
        value = self.execute("GET", key)
        if value is None or isinstance(value, bytes):
            return value
        raise RedisUnavailable("Redis GET returned a non-bulk response")

    def setex(self, key: str, ttl_seconds: int, value: bytes) -> None:
        response = self.execute("SET", key, value, "EX", max(1, int(ttl_seconds)))
        if response != "OK":
            raise RedisUnavailable("Redis SET did not return OK")

    def delete(self, key: str) -> int:
        return int(self.execute("DEL", key))

    def ping(self) -> bool:
        return self.execute("PING") == "PONG"


def _cache_identity(
    query: str,
    limit: int,
    filters: Mapping[str, Any],
    generation: int,
    source_instance: str,
) -> tuple[str, str]:
    normalized = {
        "query": str(query).strip(),
        "limit": int(limit),
        "privacy_levels": list(filters["privacy_levels"]),
        "source_systems": list(filters["source_systems"]),
        "kinds": list(filters["kinds"]),
        "event_from": filters["event_from"].isoformat() if filters["event_from"] else "",
        "event_to": filters["event_to"].isoformat() if filters["event_to"] else "",
        "source_instance": source_instance,
    }
    identity_hash = sha256_payload(normalized)
    key = (
        f"suite:cache:{CACHE_SCHEMA_VERSION}:{CACHE_SOURCE}:"
        f"{source_instance}:generation-{generation}:{identity_hash}"
    )
    return key, identity_hash


def _valid_cached_payload(
    envelope: Any,
    *,
    generation: int,
    identity_hash: str,
    filters: Mapping[str, Any],
    source_instance: str,
) -> bool:
    if not isinstance(envelope, Mapping):
        return False
    try:
        source_version = int(envelope.get("source_version") or -1)
    except (TypeError, ValueError):
        return False
    if (
        envelope.get("schema_version") != CACHE_SCHEMA_VERSION
        or envelope.get("source") != CACHE_SOURCE
        or source_version != generation
        or envelope.get("source_instance") != source_instance
        or envelope.get("identity_hash") != identity_hash
    ):
        return False
    try:
        fresh_until = datetime.fromisoformat(str(envelope["fresh_until"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return False
    if fresh_until.tzinfo is None or fresh_until.astimezone(UTC) <= datetime.now(UTC):
        return False
    payload = envelope.get("payload")
    if not isinstance(payload, Mapping) or payload.get("source") != CACHE_SOURCE:
        return False
    allowed_privacy = set(filters["privacy_levels"])
    allowed_sources = set(filters["source_systems"])
    allowed_kinds = set(filters["kinds"])
    for row in payload.get("results") or []:
        if not isinstance(row, Mapping) or row.get("state") != "active":
            return False
        if row.get("privacy_level") not in allowed_privacy:
            return False
        if allowed_sources and row.get("source_system") not in allowed_sources:
            return False
        if allowed_kinds and row.get("kind") not in allowed_kinds:
            return False
    return True


def search_with_cache(
    connection: Any,
    query: str,
    *,
    redis_client: RedisClient | None,
    ttl_seconds: int = 30,
    limit: int = 25,
    privacy_levels: Iterable[str] | None = None,
    source_systems: Iterable[str] | None = None,
    kinds: Iterable[str] | None = None,
    event_from: datetime | str | None = None,
    event_to: datetime | str | None = None,
) -> dict[str, Any]:
    filters = normalize_search_filters(
        privacy_levels=privacy_levels,
        source_systems=source_systems,
        kinds=kinds,
        event_from=event_from,
        event_to=event_to,
    )
    generation = father_search_generation(connection)
    source_instance = str(connection.get_dsn_parameters().get("dbname") or "unknown")
    row_limit = max(1, min(int(limit), 100))
    key, identity_hash = _cache_identity(
        query, row_limit, filters, generation, source_instance
    )
    cache_status = "disabled"
    if redis_client is not None:
        try:
            raw = redis_client.get(key)
            if raw is None:
                cache_status = "miss"
            else:
                try:
                    envelope = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    envelope = None
                    cache_status = "invalid"
                if _valid_cached_payload(
                    envelope,
                    generation=generation,
                    identity_hash=identity_hash,
                    filters=filters,
                    source_instance=source_instance,
                ):
                    payload = dict(envelope["payload"])
                    payload["cache"] = {
                        "status": "hit",
                        "key": key,
                        "schema_version": CACHE_SCHEMA_VERSION,
                        "source": CACHE_SOURCE,
                        "source_version": generation,
                        "source_instance": source_instance,
                        "fresh_until": envelope["fresh_until"],
                    }
                    return payload
                if raw is not None and cache_status == "disabled":
                    cache_status = "stale"
        except RedisUnavailable:
            cache_status = "unavailable"
    payload = search_father(
        connection,
        query,
        limit=row_limit,
        privacy_levels=filters["privacy_levels"],
        source_systems=filters["source_systems"],
        kinds=filters["kinds"],
        event_from=filters["event_from"],
        event_to=filters["event_to"],
    )
    now = datetime.now(UTC)
    ttl = max(1, min(int(ttl_seconds), 3600))
    fresh_until = now + timedelta(seconds=ttl)
    payload["cache"] = {
        "status": f"postgres_fallback_{cache_status}",
        "key": key,
        "schema_version": CACHE_SCHEMA_VERSION,
        "source": CACHE_SOURCE,
        "source_version": generation,
        "source_instance": source_instance,
        "fresh_until": fresh_until.isoformat(),
    }
    if redis_client is not None:
        envelope = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "source": CACHE_SOURCE,
            "source_version": generation,
            "source_instance": source_instance,
            "identity_hash": identity_hash,
            "generated_at": now.isoformat(),
            "fresh_until": fresh_until.isoformat(),
            "payload": payload,
        }
        try:
            redis_client.setex(key, ttl, canonical_json(envelope).encode("utf-8"))
        except RedisUnavailable:
            payload["cache"]["write_status"] = "unavailable"
    return payload


def rebuild_search_cache(connection: Any, **kwargs: Any) -> dict[str, Any]:
    """Rebuild by rerunning PostgreSQL truth; Redis has no independent recovery data."""

    return search_with_cache(connection, **kwargs)
