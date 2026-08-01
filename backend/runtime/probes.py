"""Small readiness probes and atomic heartbeat helpers."""

from __future__ import annotations

import json
import os
import socket
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping
from urllib.error import URLError
from urllib.request import Request, urlopen


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(dict(payload), handle, sort_keys=True, separators=(",", ":"), default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return dict(value) if isinstance(value, dict) else None


def tcp_probe(host: str, port: int, timeout: float = 0.5) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True, "connected"
    except OSError as exc:
        return False, str(exc)


def http_probe(url: str, timeout: float = 1.0) -> tuple[bool, str]:
    try:
        request = Request(url, headers={"User-Agent": "suite-runtime-health/1"})
        with urlopen(request, timeout=timeout) as response:
            body = response.read(4096)
            if response.status != 200:
                return False, f"HTTP {response.status}"
            return True, body.decode("utf-8", "replace")[:500]
    except (OSError, URLError) as exc:
        return False, str(exc)


def postgres_probe(dsn: str) -> tuple[bool, str]:
    connection = None
    try:
        from backend.db.connection import connect

        connection = connect(dsn, connect_timeout=2)
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), 1")
            database, value = cursor.fetchone()
        connection.rollback()
        return value == 1, str(database)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        if connection is not None:
            connection.close()


def redis_probe(host: str, port: int) -> tuple[bool, str]:
    try:
        from backend.search.cache import RedisClient

        ready = RedisClient(host=host, port=port, timeout_seconds=0.5).ping()
        return ready, "PONG" if ready else "unexpected response"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def broker_probe(bootstrap: str) -> tuple[bool, str]:
    try:
        from confluent_kafka.admin import AdminClient

        metadata = AdminClient({"bootstrap.servers": bootstrap}).list_topics(timeout=2)
        if metadata.brokers:
            return True, f"brokers={len(metadata.brokers)}"
        return False, "no brokers returned"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
