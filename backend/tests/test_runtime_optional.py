"""Smoke tests for optional Redis cache and disabled-by-default telemetry helpers.

Run:  python3 backend/tests/test_runtime_optional.py
"""
from __future__ import annotations

import contextlib
import os
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.api import runtime_optional  # noqa: E402

PASS, FAIL = 0, 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {label}")
    else:
        FAIL += 1
        print(f"FAIL  {label}  {detail}")


@contextlib.contextmanager
def patched_env(values: dict[str, str | None]):
    old = {key: os.environ.get(key) for key in values}
    try:
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _read_resp_command(handle) -> list[bytes] | None:
    marker = handle.read(1)
    if not marker:
        return None
    if marker != b"*":
        raise ValueError(f"unexpected marker {marker!r}")
    count = int(handle.readline().strip() or 0)
    parts = []
    for _ in range(count):
        if handle.read(1) != b"$":
            raise ValueError("expected bulk string")
        length = int(handle.readline().strip() or 0)
        parts.append(handle.read(length))
        handle.read(2)
    return parts


class FakeRedisHandler(socketserver.BaseRequestHandler):
    store: dict[bytes, bytes] = {}

    def handle(self) -> None:
        handle = self.request.makefile("rwb")
        while True:
            command = _read_resp_command(handle)
            if command is None:
                return
            name = command[0].upper()
            if name == b"PING":
                handle.write(b"+PONG\r\n")
            elif name == b"SELECT":
                handle.write(b"+OK\r\n")
            elif name == b"GET":
                value = self.store.get(command[1])
                if value is None:
                    handle.write(b"$-1\r\n")
                else:
                    handle.write(f"${len(value)}\r\n".encode("ascii") + value + b"\r\n")
            elif name == b"SETEX":
                self.store[command[1]] = command[3]
                handle.write(b"+OK\r\n")
            else:
                handle.write(b"-ERR unsupported\r\n")
            handle.flush()


@contextlib.contextmanager
def fake_redis():
    FakeRedisHandler.store = {}
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeRedisHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


class FakeClickHouseHandler(BaseHTTPRequestHandler):
    rows: list[str] = []
    queries: list[str] = []

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"1\n")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8")
        self.__class__.queries.append(self.path)
        self.__class__.rows.extend([line for line in body.splitlines() if line.strip()])
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        return


@contextlib.contextmanager
def fake_clickhouse():
    FakeClickHouseHandler.rows = []
    FakeClickHouseHandler.queries = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeClickHouseHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], FakeClickHouseHandler
    finally:
        server.shutdown()
        server.server_close()


def test_cache_key_redacts_secret_params() -> None:
    first = runtime_optional.cache_key(
        "demo",
        {"q": ["hello"], "api_key": ["one"], "password": ["alpha"]},
        version="v1",
    )
    second = runtime_optional.cache_key(
        "demo",
        {"q": ["hello"], "api_key": ["two"], "password": ["beta"]},
        version="v1",
    )
    third = runtime_optional.cache_key("demo", {"q": ["different"]}, version="v1")
    check("cache key redacts secret params", first == second)
    check("cache key still varies by safe params", first != third)


def test_redis_json_round_trip() -> None:
    with fake_redis() as port, patched_env(
        {
            "SUITE_REDIS_HOST": "127.0.0.1",
            "SUITE_REDIS_PORT": str(port),
            "SUITE_REDIS_TIMEOUT_SECONDS": "1",
        }
    ):
        runtime_optional._REDIS_BACKOFF_UNTIL = 0.0
        key = runtime_optional.cache_key("test", {"limit": ["1"]}, version="v1")
        before, before_status = runtime_optional.redis_get_json(key)
        set_status = runtime_optional.redis_set_json(key, {"ok": True, "count": 2}, ttl_seconds=3)
        after, after_status = runtime_optional.redis_get_json(key)
        check("redis miss returns no payload", before is None and before_status["cache_status"] == "miss", str(before_status))
        check("redis set stores json", set_status["cache_status"] == "stored", str(set_status))
        check("redis hit returns json object", after == {"ok": True, "count": 2} and after_status["cache_status"] == "hit", str(after_status))


def test_read_through_ignores_volatile_params_and_can_bypass() -> None:
    calls = {"live": 0}

    def live_builder(params):
        calls["live"] += 1
        return {
            "schema_version": "test-v1",
            "items": [{"title": f"live-{calls['live']}"}],
            "latency": {"source": "live-test"},
        }

    with fake_redis() as port, patched_env(
        {
            "SUITE_REDIS_HOST": "127.0.0.1",
            "SUITE_REDIS_PORT": str(port),
            "SUITE_REDIS_TIMEOUT_SECONDS": "1",
        }
    ):
        runtime_optional._REDIS_BACKOFF_UNTIL = 0.0
        first = runtime_optional.redis_read_through_json(
            route="/api/search/newspaper",
            namespace="read_api.search.newspaper",
            version="suite-private-newspaper-v1",
            params={"limit": ["2"], "t": ["100"]},
            ttl_seconds=15,
            source="palimpsest father projection",
            live_builder=live_builder,
        )
        second = runtime_optional.redis_read_through_json(
            route="/api/search/newspaper",
            namespace="read_api.search.newspaper",
            version="suite-private-newspaper-v1",
            params={"limit": ["2"], "t": ["200"]},
            ttl_seconds=15,
            source="palimpsest father projection",
            live_builder=live_builder,
        )
        bypass = runtime_optional.redis_read_through_json(
            route="/api/search/newspaper",
            namespace="read_api.search.newspaper",
            version="suite-private-newspaper-v1",
            params={"limit": ["2"], "cache": ["0"]},
            ttl_seconds=15,
            source="palimpsest father projection",
            live_builder=live_builder,
        )

    check("read-through first call stores live fallback", first["cache"]["decision"] == "fallback" and first["cache"]["status"] == "miss", str(first.get("cache")))
    check("read-through ignores volatile t param", second["cache"]["status"] == "hit" and calls["live"] == 2, str(second.get("cache")))
    check("read-through exposes stable key params", second["cache"]["key_params"] == {"limit": ["2"]} and "t" in second["cache"]["ignored_params"], str(second.get("cache")))
    check("read-through exposes cache envelope freshness", bool(second["cache"].get("generated_at")) and bool(second["cache"].get("expires_at")) and second["cache"].get("truth_source") == "postgres_palimpsest", str(second.get("cache")))
    check("read-through cache=0 bypasses Redis", bypass["cache"]["status"] == "bypass" and bypass["items"][0]["title"] == "live-2", str(bypass))


def test_read_through_stale_freshness_token_falls_back() -> None:
    calls = {"live": 0}
    token = {"value": "first"}

    def live_builder(params):
        calls["live"] += 1
        return {
            "schema_version": "test-v1",
            "items": [{"title": f"live-{calls['live']}"}],
            "latency": {"source": "live-test"},
        }

    with fake_redis() as port, patched_env(
        {
            "SUITE_REDIS_HOST": "127.0.0.1",
            "SUITE_REDIS_PORT": str(port),
            "SUITE_REDIS_TIMEOUT_SECONDS": "1",
        }
    ):
        runtime_optional._REDIS_BACKOFF_UNTIL = 0.0
        first = runtime_optional.redis_read_through_json(
            route="/api/test",
            namespace="read_api.test",
            version="test-v1",
            params={"limit": ["2"]},
            ttl_seconds=15,
            source="palimpsest father projection",
            freshness_token=lambda _params: token["value"],
            live_builder=live_builder,
        )
        second = runtime_optional.redis_read_through_json(
            route="/api/test",
            namespace="read_api.test",
            version="test-v1",
            params={"limit": ["2"]},
            ttl_seconds=15,
            source="palimpsest father projection",
            freshness_token=lambda _params: token["value"],
            live_builder=live_builder,
        )
        token["value"] = "second"
        third = runtime_optional.redis_read_through_json(
            route="/api/test",
            namespace="read_api.test",
            version="test-v1",
            params={"limit": ["2"]},
            ttl_seconds=15,
            source="palimpsest father projection",
            freshness_token=lambda _params: token["value"],
            live_builder=live_builder,
        )

    check("freshness-token stable entry hits Redis", first["cache"]["status"] == "miss" and second["cache"]["status"] == "hit" and calls["live"] == 2, str(second.get("cache")))
    check("freshness-token change falls back live", third["cache"]["status"] == "stale" and third["cache"]["get"].get("stale_reason") == "freshness_token_changed", str(third.get("cache")))
    check("stale fallback returns refreshed payload", third["items"][0]["title"] == "live-2", str(third))


def test_activity_index_wrapper_uses_read_through() -> None:
    from backend.api import read_api

    old_live = read_api.activity_index_payload
    calls = {"live": 0}

    def fake_live(params: dict[str, list[str]] | None = None):
        calls["live"] += 1
        return {
            "schema_version": "suite-palimpsest-activity-index-v1",
            "count": calls["live"],
            "source_label": read_api.PRODUCT_SOURCE_LABEL,
            "latency": {"source": "live-test"},
        }

    try:
        read_api.activity_index_payload = fake_live  # type: ignore[assignment]
        with fake_redis() as port, patched_env(
            {
                "SUITE_REDIS_HOST": "127.0.0.1",
                "SUITE_REDIS_PORT": str(port),
                "SUITE_REDIS_TIMEOUT_SECONDS": "1",
            }
        ):
            runtime_optional._REDIS_BACKOFF_UNTIL = 0.0
            first = read_api.cached_activity_index_payload({})
            second = read_api.cached_activity_index_payload({"_": ["volatile"]})
            bypass = read_api.cached_activity_index_payload({"cache": ["0"]})
    finally:
        read_api.activity_index_payload = old_live  # type: ignore[assignment]

    check("activity-index wrapper stores first live response", first["cache"]["status"] == "miss" and first["count"] == 1, str(first.get("cache")))
    check("activity-index wrapper reuses Redis on compact hit", second["cache"]["status"] == "hit" and second["count"] == 1, str(second.get("cache")))
    check("activity-index wrapper honors cache bypass", bypass["cache"]["status"] == "bypass" and bypass["count"] == 2, str(bypass.get("cache")))


def test_clickhouse_status_and_insert() -> None:
    with fake_clickhouse() as (port, handler), patched_env(
        {
            "SUITE_CLICKHOUSE_URL": f"http://127.0.0.1:{port}",
            "SUITE_CLICKHOUSE_TELEMETRY_ENABLED": "1",
            "SUITE_CLICKHOUSE_API_TABLE": "suite_api_request_events",
            "SUITE_CLICKHOUSE_TIMEOUT_SECONDS": "1",
        }
    ):
        runtime_optional._CLICKHOUSE_BACKOFF_UNTIL = 0.0
        status = runtime_optional.clickhouse_status()
        insert = runtime_optional.record_api_request("GET", "/api/search/newspaper?limit=1", duration_ms=12, engine="sqlite")
        check("clickhouse status probe reachable", status["reachable"] is True, str(status))
        check("clickhouse insert returns ok", insert["status"] == "ok", str(insert))
        check("clickhouse insert sent one row", len(handler.rows) == 1 and "suite-api-request-telemetry-v1" in handler.rows[0])


def test_clickhouse_disabled_without_probe() -> None:
    with patched_env(
        {
            "SUITE_CLICKHOUSE_URL": None,
            "CLICKHOUSE_URL": None,
            "SUITE_CLICKHOUSE_HOST": None,
            "CLICKHOUSE_HOST": None,
            "SUITE_CLICKHOUSE_PORT": None,
            "CLICKHOUSE_PORT": None,
            "SUITE_CLICKHOUSE_TELEMETRY_ENABLED": None,
        }
        ):
        status = runtime_optional.clickhouse_status(probe_default=False)
        insert = runtime_optional.record_api_request("GET", "/api/health", duration_ms=1, engine="postgres")
        check("clickhouse can report disabled without probing", status["status"] == "disabled", str(status))
        check("clickhouse request telemetry is disabled by default", insert["status"] == "disabled", str(insert))


def test_newspaper_cache_unavailable_falls_back_to_live_payload() -> None:
    from backend.api import read_api

    old_get = runtime_optional.redis_get_json
    old_set = runtime_optional.redis_set_json
    old_live = read_api._newspaper_payload_live
    calls = {"live": 0, "set": 0}

    def fake_get(key: str):
        return None, {"component": "redis", "status": "unavailable", "cache_status": "unavailable", "key": key}

    def fake_set(key: str, payload: dict, *, ttl_seconds: int):
        calls["set"] += 1
        return {"component": "redis", "status": "unavailable", "cache_status": "not_stored", "key": key, "ttl_seconds": ttl_seconds}

    def fake_live(params: dict[str, list[str]]):
        calls["live"] += 1
        return {
            "schema_version": "suite-private-newspaper-v1",
            "source": "palimpsest father",
            "items": [{"title": "from SQL"}],
            "latency": {"source": "live-test"},
        }

    try:
        runtime_optional.redis_get_json = fake_get  # type: ignore[assignment]
        runtime_optional.redis_set_json = fake_set  # type: ignore[assignment]
        read_api._newspaper_payload_live = fake_live  # type: ignore[assignment]
        payload = read_api.newspaper_payload({"limit": ["1"]})
    finally:
        runtime_optional.redis_get_json = old_get  # type: ignore[assignment]
        runtime_optional.redis_set_json = old_set  # type: ignore[assignment]
        read_api._newspaper_payload_live = old_live  # type: ignore[assignment]

    check("redis unavailable falls back to live newspaper payload", calls["live"] == 1 and payload["items"][0]["title"] == "from SQL", str(payload))
    check("redis unavailable cache status is exposed", payload["cache"]["get"]["cache_status"] == "unavailable", str(payload.get("cache")))
    check("redis unavailable is top-level cache status", payload["cache"]["status"] == "unavailable", str(payload.get("cache")))
    check("redis unavailable does not prevent response", payload["latency"]["cache_hit"] is False and calls["set"] == 1, str(payload))


def test_signals_alias_renames_surface_without_breaking_newspaper_payload() -> None:
    from backend.api import read_api

    old_payload = read_api.newspaper_payload

    def fake_payload(params: dict[str, list[str]]):
        return {
            "schema_version": "suite-private-newspaper-v1",
            "edition_title": "Old Name",
            "detail_endpoint": "/api/search/newspaper?detail=1",
            "sections": [],
            "latency": {"source": "test"},
        }

    try:
        read_api.newspaper_payload = fake_payload  # type: ignore[assignment]
        payload = read_api.signals_payload({"limit": ["1"]})
    finally:
        read_api.newspaper_payload = old_payload  # type: ignore[assignment]

    check("signals alias keeps legacy route pointer", payload["legacy_route"] == "/api/search/newspaper", str(payload))
    check("signals alias renames edition title", payload["edition_title"] == "Signals", str(payload))
    check("signals alias exposes signals detail endpoint", payload["detail_endpoint"] == "/api/search/signals?detail=1", str(payload))
    check("signals alias preserves payload schema compatibility", payload["schema_version"] == "suite-private-newspaper-v1", str(payload))


if __name__ == "__main__":
    test_cache_key_redacts_secret_params()
    test_redis_json_round_trip()
    test_read_through_ignores_volatile_params_and_can_bypass()
    test_read_through_stale_freshness_token_falls_back()
    test_activity_index_wrapper_uses_read_through()
    test_clickhouse_status_and_insert()
    test_clickhouse_disabled_without_probe()
    test_newspaper_cache_unavailable_falls_back_to_live_payload()
    test_signals_alias_renames_surface_without_breaking_newspaper_payload()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
