"""Optional runtime cache and telemetry helpers.

Redis is a derived runtime accelerator. ClickHouse helpers remain dormant and
disabled by default; every helper returns status dictionaries instead of raising
into request handlers.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

SCHEMA_VERSION = "suite-runtime-optional-v1"
REDIS_CACHE_SCHEMA_VERSION = "suite-redis-cache-v1"
CLICKHOUSE_TELEMETRY_SCHEMA_VERSION = "suite-clickhouse-telemetry-v1"

_SECRET_PARAM_RE = re.compile(r"(api[_-]?key|auth|bearer|credential|key|password|secret|token)", re.IGNORECASE)
_REDIS_BACKOFF_UNTIL = 0.0
_CLICKHOUSE_BACKOFF_UNTIL = 0.0
DEFAULT_CACHE_IGNORED_PARAMS = frozenset({"_", "t", "cache", "cache_bust", "cacheBust", "nocache", "no_cache"})


class OptionalRuntimeError(RuntimeError):
    """Local exception used to normalize optional backend failures."""


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int, *, minimum: int = 1, maximum: int = 3600) -> int:
    try:
        return max(minimum, min(maximum, int(os.environ.get(name, default))))
    except (TypeError, ValueError):
        return default


def _float_env(name: str, default: float, *, minimum: float = 0.05, maximum: float = 5.0) -> float:
    try:
        return max(minimum, min(maximum, float(os.environ.get(name, default))))
    except (TypeError, ValueError):
        return default


def _safe_detail(exc: BaseException) -> str:
    return " ".join(str(exc).split())[:200]


def _split_host_port(value: str, default_port: int) -> tuple[str, int]:
    text = str(value or "").strip()
    if not text:
        return "127.0.0.1", default_port
    if "://" in text:
        parsed = urllib.parse.urlparse(text)
        return parsed.hostname or "127.0.0.1", parsed.port or default_port
    first = text.split(",", 1)[0].strip()
    if ":" in first:
        host, _, port_text = first.rpartition(":")
        try:
            return host.strip("[]") or "127.0.0.1", int(port_text)
        except ValueError:
            return host.strip("[]") or "127.0.0.1", default_port
    return first, default_port


def _redacted_url(value: str) -> str:
    if not value:
        return ""
    parsed = urllib.parse.urlparse(value)
    if not parsed.netloc:
        return value
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    return urllib.parse.urlunparse((parsed.scheme, f"{host}{port}", parsed.path, "", "", ""))


def _redis_config() -> dict[str, Any]:
    url = os.environ.get("SUITE_REDIS_URL") or os.environ.get("REDIS_URL") or ""
    host_env = os.environ.get("SUITE_REDIS_HOST") or os.environ.get("REDIS_HOST") or ""
    port_env = os.environ.get("SUITE_REDIS_PORT") or os.environ.get("REDIS_PORT") or ""
    password_env = os.environ.get("SUITE_REDIS_PASSWORD") or os.environ.get("REDIS_PASSWORD") or ""
    configured = bool(url or host_env or port_env or password_env)
    username = ""
    password = password_env
    database = _int_env("SUITE_REDIS_DB", 0, minimum=0, maximum=255)
    if url:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme and parsed.scheme not in {"redis", "tcp"}:
            return {
                "component": "redis",
                "configured": configured,
                "enabled": False,
                "status": "disabled",
                "detail": f"unsupported Redis URL scheme: {parsed.scheme}",
                "url": _redacted_url(url),
            }
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 6379
        username = urllib.parse.unquote(parsed.username or "")
        password = urllib.parse.unquote(parsed.password or password_env or "")
        path_db = (parsed.path or "").strip("/")
        if path_db.isdigit():
            database = int(path_db)
    else:
        host = host_env or "127.0.0.1"
        port = int(port_env) if str(port_env).isdigit() else 6379
    return {
        "component": "redis",
        "configured": configured,
        "enabled": True,
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "database": database,
        "timeout": _float_env("SUITE_REDIS_TIMEOUT_SECONDS", 0.25),
        "backoff_seconds": _int_env("SUITE_REDIS_CACHE_BACKOFF_SECONDS", 5, minimum=1, maximum=60),
        "config_source": "env" if configured else "suite-local-default",
    }


def _encode_resp(parts: list[str | bytes | int]) -> bytes:
    out = [f"*{len(parts)}\r\n".encode("ascii")]
    for part in parts:
        raw = part if isinstance(part, bytes) else str(part).encode("utf-8")
        out.append(f"${len(raw)}\r\n".encode("ascii"))
        out.append(raw)
        out.append(b"\r\n")
    return b"".join(out)


def _read_resp(handle: Any) -> Any:
    marker = handle.read(1)
    if not marker:
        raise OptionalRuntimeError("empty Redis response")
    line = handle.readline()
    if marker == b"+":
        return line.rstrip(b"\r\n").decode("utf-8", "replace")
    if marker == b"-":
        raise OptionalRuntimeError(line.rstrip(b"\r\n").decode("utf-8", "replace"))
    if marker == b":":
        return int(line.strip() or 0)
    if marker == b"$":
        length = int(line.strip() or -1)
        if length < 0:
            return None
        data = handle.read(length)
        handle.read(2)
        return data
    if marker == b"*":
        count = int(line.strip() or 0)
        return [_read_resp(handle) for _ in range(count)]
    raise OptionalRuntimeError(f"unknown Redis response marker: {marker!r}")


def _redis_command(command: str, *args: str | bytes | int, allow_default_probe: bool = True) -> tuple[Any, dict[str, Any]]:
    global _REDIS_BACKOFF_UNTIL
    cfg = _redis_config()
    started = time.perf_counter()
    base_status = {
        "schema_version": REDIS_CACHE_SCHEMA_VERSION,
        "component": "redis",
        "operation": command.lower(),
        "configured": bool(cfg.get("configured")),
        "config_source": cfg.get("config_source", "env"),
        "host": cfg.get("host", ""),
        "port": cfg.get("port"),
        "database": cfg.get("database", 0),
    }
    if not cfg.get("enabled"):
        return None, {**base_status, "status": cfg.get("status", "disabled"), "detail": cfg.get("detail", ""), "latency_ms": _elapsed_ms(started)}
    if not allow_default_probe and not cfg.get("configured"):
        return None, {**base_status, "status": "disabled", "detail": "Redis is not configured", "latency_ms": _elapsed_ms(started)}
    now = time.monotonic()
    if now < _REDIS_BACKOFF_UNTIL:
        return None, {**base_status, "status": "unavailable", "detail": "recent Redis failure backoff", "latency_ms": _elapsed_ms(started)}
    try:
        with socket.create_connection((str(cfg["host"]), int(cfg["port"])), timeout=float(cfg["timeout"])) as sock:
            sock.settimeout(float(cfg["timeout"]))
            handle = sock.makefile("rwb")
            if cfg.get("password"):
                auth = ["AUTH", str(cfg["username"]), str(cfg["password"])] if cfg.get("username") else ["AUTH", str(cfg["password"])]
                handle.write(_encode_resp(auth))
                handle.flush()
                _read_resp(handle)
            if int(cfg.get("database") or 0):
                handle.write(_encode_resp(["SELECT", int(cfg["database"])]))
                handle.flush()
                _read_resp(handle)
            handle.write(_encode_resp([command, *args]))
            handle.flush()
            value = _read_resp(handle)
        return value, {**base_status, "status": "ok", "detail": "Redis command ok", "latency_ms": _elapsed_ms(started)}
    except (OSError, ValueError, OptionalRuntimeError) as exc:
        if not cfg.get("configured"):
            _REDIS_BACKOFF_UNTIL = time.monotonic() + float(cfg.get("backoff_seconds") or 5)
        return None, {**base_status, "status": "unavailable", "detail": _safe_detail(exc), "latency_ms": _elapsed_ms(started)}


def redis_status() -> dict[str, Any]:
    value, status = _redis_command("PING")
    reachable = status.get("status") == "ok" and value in {"PONG", b"PONG"}
    return {
        **status,
        "configured": bool(status.get("configured")) or reachable,
        "reachable": reachable,
        "status": "reachable" if reachable else "unavailable",
        "role": "derived read-through cache only; Postgres/Palimpsest remains durable truth",
    }


def cache_key(namespace: str, params: dict[str, Any] | None = None, *, version: str) -> str:
    safe_params: dict[str, list[str]] = {}
    for key, value in sorted((params or {}).items()):
        if _SECRET_PARAM_RE.search(str(key)):
            continue
        values = value if isinstance(value, list) else [value]
        safe_params[str(key)] = [str(item)[:240] for item in values]
    raw = json.dumps({"namespace": namespace, "params": safe_params, "version": version}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"suite:{version}:{namespace}:{digest}"


def cache_key_params(params: dict[str, Any] | None = None, *, ignored_params: set[str] | frozenset[str] | None = None) -> dict[str, Any]:
    ignored = set(DEFAULT_CACHE_IGNORED_PARAMS)
    if ignored_params:
        ignored.update(str(item) for item in ignored_params)
    return {
        str(key): value
        for key, value in (params or {}).items()
        if str(key) not in ignored and not _SECRET_PARAM_RE.search(str(key))
    }


def _cache_bypass_requested(params: dict[str, Any] | None) -> bool:
    bypass_values = {"0", "false", "off", "bypass", "no"}
    truthy_values = {"1", "true", "yes", "on", "bypass"}
    cache_values = (params or {}).get("cache", [])
    for value in cache_values if isinstance(cache_values, list) else [cache_values]:
        if str(value or "").strip().lower() in bypass_values:
            return True
    for key in ("nocache", "no_cache"):
        values = (params or {}).get(key, [])
        for value in values if isinstance(values, list) else [values]:
            if str(value or "").strip().lower() in truthy_values:
                return True
    return False


def _cache_param_values(params: dict[str, Any] | None) -> dict[str, list[str]]:
    safe_params: dict[str, list[str]] = {}
    for key, value in sorted((params or {}).items()):
        if _SECRET_PARAM_RE.search(str(key)):
            continue
        values = value if isinstance(value, list) else [value]
        safe_params[str(key)] = [str(item)[:240] for item in values]
    return safe_params


def _iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _parse_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _resolve_freshness_token(
    freshness_token: str | Callable[[dict[str, Any]], str] | None,
    params: dict[str, Any],
) -> str:
    if freshness_token is None:
        return ""
    try:
        value = freshness_token(params) if callable(freshness_token) else freshness_token
    except Exception as exc:  # noqa: BLE001 - cache metadata must not break live fallback.
        value = f"freshness-token-error:{_safe_detail(exc)}"
    return str(value or "")[:500]


def _cache_store_payload(payload: dict[str, Any], cache_metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        "cache_envelope": {
            key: cache_metadata.get(key)
            for key in (
                "cache_schema",
                "route",
                "namespace",
                "route_version",
                "truth_source",
                "source_label",
                "generated_at",
                "expires_at",
                "ttl_seconds",
                "freshness_token",
                "key_params",
            )
        },
        "payload": payload,
    }


def _cached_payload_and_envelope(cached: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any], str]:
    envelope = cached.get("cache_envelope")
    payload = cached.get("payload")
    if isinstance(envelope, dict) and isinstance(payload, dict):
        return payload, envelope, ""
    return None, {}, "legacy cache envelope missing"


def _cache_stale_reason(envelope: dict[str, Any], *, freshness_token: str, now: datetime) -> str:
    if envelope.get("cache_schema") != REDIS_CACHE_SCHEMA_VERSION:
        return "cache schema mismatch"
    expires_at = _parse_utc(envelope.get("expires_at"))
    if expires_at is None:
        return "expires_at missing"
    if expires_at <= now:
        return "expired"
    stored_token = str(envelope.get("freshness_token") or "")
    if stored_token != str(freshness_token or ""):
        return "freshness_token_changed"
    return ""


def _cache_metadata(
    *,
    route: str,
    namespace: str,
    version: str,
    source: str,
    source_label: str | None,
    key: str,
    ttl_seconds: int,
    params: dict[str, Any] | None,
    key_params: dict[str, Any],
    generated_at: str,
    expires_at: str,
    freshness_token: str,
) -> dict[str, Any]:
    ignored = sorted(str(param) for param in set((params or {}).keys()) - set(key_params.keys()) if not _SECRET_PARAM_RE.search(str(param)))
    ttl = max(1, min(300, int(ttl_seconds)))
    return {
        "component": "redis",
        "cache_schema": REDIS_CACHE_SCHEMA_VERSION,
        "route": route,
        "namespace": namespace,
        "route_version": version,
        "version": version,
        "source": source,
        "source_label": source_label or source,
        "truth_source": "postgres_palimpsest",
        "derived_cache": True,
        "key": key,
        "key_params": _cache_param_values(key_params),
        "key_param_names": sorted(key_params.keys()),
        "ignored_params": ignored,
        "generated_at": generated_at,
        "expires_at": expires_at,
        "ttl_seconds": ttl,
        "freshness_token": freshness_token,
        "fallback": "postgres_palimpsest",
        "fallback_path": "postgres_palimpsest_direct",
        "fallback_status": "available",
    }


def redis_get_json(key: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    value, status = _redis_command("GET", key)
    if status.get("status") != "ok":
        return None, {**status, "cache_status": "unavailable"}
    if value is None:
        return None, {**status, "cache_status": "miss"}
    try:
        raw = value.decode("utf-8") if isinstance(value, bytes) else str(value)
        decoded = json.loads(raw)
        if not isinstance(decoded, dict):
            raise ValueError("cached value is not a JSON object")
        return decoded, {**status, "cache_status": "hit"}
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        return None, {**status, "cache_status": "invalid", "detail": _safe_detail(exc)}


def redis_set_json(key: str, payload: dict[str, Any], *, ttl_seconds: int) -> dict[str, Any]:
    ttl = max(1, min(300, int(ttl_seconds)))
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    value, status = _redis_command("SETEX", key, ttl, body)
    ok = status.get("status") == "ok" and value in {"OK", b"OK"}
    return {**status, "cache_status": "stored" if ok else "not_stored", "ttl_seconds": ttl, "bytes": len(body)}


def redis_read_through_json(
    *,
    route: str,
    namespace: str,
    version: str,
    params: dict[str, Any],
    ttl_seconds: int,
    source: str,
    live_builder: Callable[[dict[str, Any]], dict[str, Any]],
    ignored_params: set[str] | frozenset[str] | None = None,
    key_params: dict[str, Any] | None = None,
    source_label: str | None = None,
    freshness_token: str | Callable[[dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    effective_key_params = cache_key_params(key_params if key_params is not None else params, ignored_params=ignored_params)
    key = cache_key(namespace, effective_key_params, version=version)
    ttl = max(1, min(300, int(ttl_seconds)))
    now = datetime.now(UTC)
    generated_at = _iso_utc(now)
    expires_at = _iso_utc(now + timedelta(seconds=ttl))
    resolved_freshness_token = _resolve_freshness_token(freshness_token, params)
    base_cache = _cache_metadata(
        route=route,
        namespace=namespace,
        version=version,
        source=source,
        source_label=source_label,
        key=key,
        ttl_seconds=ttl,
        params=params,
        key_params=effective_key_params,
        generated_at=generated_at,
        expires_at=expires_at,
        freshness_token=resolved_freshness_token,
    )

    if _cache_bypass_requested(params):
        payload = live_builder(params)
        latency = dict(payload.get("latency") or {})
        latency.update({"cache_hit": False, "cache_status": "bypass", "cache_total_ms": _elapsed_ms(started), "fallback_used": True})
        payload["latency"] = latency
        payload["cache"] = {
            **base_cache,
            "status": "bypass",
            "decision": "bypass",
            "path": "postgres_palimpsest_direct",
            "fallback_used": True,
            "fallback_reason": "cache bypass requested",
            "fallback_status": "used",
        }
        return payload

    cached_payload, get_status = redis_get_json(key)
    if cached_payload is not None:
        payload, envelope, envelope_error = _cached_payload_and_envelope(cached_payload)
        stale_reason = envelope_error or _cache_stale_reason(envelope, freshness_token=resolved_freshness_token, now=now)
        if not stale_reason and payload is not None:
            hit_cache = {
                **base_cache,
                "generated_at": str(envelope.get("generated_at") or base_cache["generated_at"]),
                "expires_at": str(envelope.get("expires_at") or base_cache["expires_at"]),
                "freshness_token": str(envelope.get("freshness_token") or ""),
            }
            latency = dict(payload.get("latency") or {})
            latency.update({"cache_hit": True, "cache_status": "hit", "cache_total_ms": _elapsed_ms(started), "fallback_used": False})
            payload["latency"] = latency
            payload["cache"] = {
                **hit_cache,
                "status": "hit",
                "decision": "hit",
                "path": "redis_hit",
                "fallback_used": False,
                "fallback_status": "not_used",
                "get": get_status,
            }
            return payload
        get_status = {**get_status, "cache_status": "stale", "stale_reason": stale_reason}

    payload = live_builder(params)
    set_status = redis_set_json(key, _cache_store_payload(dict(payload), base_cache), ttl_seconds=ttl)
    cache_status = str(get_status.get("cache_status") or "miss")
    latency = dict(payload.get("latency") or {})
    latency.update({"cache_hit": False, "cache_status": cache_status, "cache_total_ms": _elapsed_ms(started), "fallback_used": True})
    payload["latency"] = latency
    payload["cache"] = {
        **base_cache,
        "status": cache_status,
        "decision": "fallback",
        "path": "postgres_palimpsest_fallback",
        "fallback_used": True,
        "fallback_reason": cache_status,
        "fallback_status": "used",
        "get": get_status,
        "set": set_status,
    }
    return payload


def _clickhouse_config() -> dict[str, Any]:
    url = os.environ.get("SUITE_CLICKHOUSE_URL") or os.environ.get("CLICKHOUSE_URL") or ""
    host_env = os.environ.get("SUITE_CLICKHOUSE_HOST") or os.environ.get("CLICKHOUSE_HOST") or ""
    port_env = os.environ.get("SUITE_CLICKHOUSE_PORT") or os.environ.get("CLICKHOUSE_PORT") or ""
    configured = bool(url or host_env or port_env)
    if not url:
        host = host_env or "127.0.0.1"
        port = int(port_env) if str(port_env).isdigit() else 8123
        url = f"http://{host}:{port}"
    parsed = urllib.parse.urlparse(url if "://" in url else f"http://{url}")
    url = urllib.parse.urlunparse((parsed.scheme or "http", parsed.netloc or parsed.path, "", "", "", "")).rstrip("/")
    telemetry_enabled = os.environ.get("SUITE_CLICKHOUSE_TELEMETRY_ENABLED")
    if telemetry_enabled is None:
        telemetry_enabled_bool = False
    else:
        telemetry_enabled_bool = _truthy(telemetry_enabled)
    return {
        "component": "clickhouse",
        "configured": configured,
        "enabled": telemetry_enabled_bool,
        "url": url,
        "url_redacted": _redacted_url(url),
        "database": os.environ.get("SUITE_CLICKHOUSE_DATABASE") or os.environ.get("CLICKHOUSE_DATABASE") or "suite",
        "user": os.environ.get("SUITE_CLICKHOUSE_USER") or os.environ.get("CLICKHOUSE_USER") or "suite",
        "password": os.environ.get("SUITE_CLICKHOUSE_PASSWORD") or os.environ.get("CLICKHOUSE_PASSWORD") or "",
        "table": os.environ.get("SUITE_CLICKHOUSE_API_TABLE", "suite_api_request_events"),
        "timeout": _float_env("SUITE_CLICKHOUSE_TIMEOUT_SECONDS", 0.35),
        "backoff_seconds": _int_env("SUITE_CLICKHOUSE_BACKOFF_SECONDS", 15, minimum=1, maximum=300),
        "config_source": "env" if configured else "suite-local-default",
    }


def _clickhouse_identifier(value: str) -> str:
    text = str(value or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        raise OptionalRuntimeError(f"invalid ClickHouse identifier: {text[:80]}")
    return text


def _clickhouse_headers(cfg: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/x-ndjson; charset=utf-8"}
    if cfg.get("user") or cfg.get("password"):
        token = base64.b64encode(f"{cfg.get('user') or 'default'}:{cfg.get('password') or ''}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    return headers


def _clickhouse_request(cfg: dict[str, Any], query: str, *, data: bytes | None = None) -> tuple[int, str]:
    req = urllib.request.Request(
        f"{cfg['url']}/?query={urllib.parse.quote(query)}",
        data=data,
        headers=_clickhouse_headers(cfg),
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=float(cfg["timeout"])) as response:
        status_code = int(getattr(response, "status", 0) or 0)
        body = response.read(240).decode("utf-8", "replace").strip()
    return status_code, body


def _clickhouse_datetime_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:23]


def clickhouse_status(*, probe_default: bool = True) -> dict[str, Any]:
    cfg = _clickhouse_config()
    started = time.perf_counter()
    if not cfg.get("configured") and not probe_default:
        return {
            "schema_version": CLICKHOUSE_TELEMETRY_SCHEMA_VERSION,
            "component": "clickhouse",
            "configured": False,
            "reachable": False,
            "status": "disabled",
            "url": cfg["url_redacted"],
            "detail": "ClickHouse is not configured",
            "latency_ms": _elapsed_ms(started),
            "telemetry_enabled": bool(cfg.get("enabled")),
        }
    try:
        status_code, body = _clickhouse_request(cfg, "SELECT 1")
        reachable = 200 <= status_code < 300 and body.startswith("1")
        return {
            "schema_version": CLICKHOUSE_TELEMETRY_SCHEMA_VERSION,
            "component": "clickhouse",
            "configured": bool(cfg.get("configured")) or reachable,
            "config_source": cfg.get("config_source"),
            "reachable": reachable,
            "status": "reachable" if reachable else "unavailable",
            "url": cfg["url_redacted"],
            "detail": "HTTP SELECT 1 ok" if reachable else "unexpected ClickHouse response",
            "latency_ms": _elapsed_ms(started),
            "telemetry_enabled": bool(cfg.get("enabled")),
            "table": cfg.get("table"),
        }
    except (OSError, urllib.error.URLError, TimeoutError) as exc:
        return {
            "schema_version": CLICKHOUSE_TELEMETRY_SCHEMA_VERSION,
            "component": "clickhouse",
            "configured": bool(cfg.get("configured")),
            "config_source": cfg.get("config_source"),
            "reachable": False,
            "status": "unavailable",
            "url": cfg["url_redacted"],
            "detail": _safe_detail(exc),
            "latency_ms": _elapsed_ms(started),
            "telemetry_enabled": bool(cfg.get("enabled")),
            "table": cfg.get("table"),
        }


def clickhouse_telemetry_summary() -> dict[str, Any]:
    cfg = _clickhouse_config()
    started = time.perf_counter()
    base_status = {
        "schema_version": CLICKHOUSE_TELEMETRY_SCHEMA_VERSION,
        "component": "clickhouse",
        "operation": "telemetry_summary",
        "configured": bool(cfg.get("configured")),
        "url": cfg["url_redacted"],
        "table": cfg.get("table"),
        "telemetry_enabled": bool(cfg.get("enabled")),
    }
    if not cfg.get("enabled"):
        return {**base_status, "status": "disabled", "detail": "ClickHouse telemetry is not enabled", "latency_ms": _elapsed_ms(started)}
    try:
        table_sql = _clickhouse_identifier(str(cfg.get("table") or "suite_api_request_events"))
        if cfg.get("database"):
            database = _clickhouse_identifier(str(cfg["database"]))
            table_sql = f"{database}.{table_sql}"
        query = f"SELECT count(), max(event_time) FROM {table_sql} FORMAT TSV"
        status_code, body = _clickhouse_request(cfg, query)
        if not (200 <= status_code < 300):
            return {**base_status, "status": "error", "detail": body[:200], "latency_ms": _elapsed_ms(started), "target_table": table_sql}
        first_line = (body.splitlines() or [""])[0]
        parts = first_line.split("\t")
        row_count = int(parts[0]) if parts and parts[0].isdigit() else 0
        high_water_mark = parts[1].strip() if len(parts) > 1 and parts[1].strip() not in {"", "0000-00-00 00:00:00"} else ""
        return {
            **base_status,
            "status": "ok",
            "row_count": row_count,
            "high_water_mark": high_water_mark,
            "target_table": table_sql,
            "latency_ms": _elapsed_ms(started),
            "detail": "ClickHouse API request telemetry high-water mark read from table",
        }
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace") if hasattr(exc, "read") else str(exc)
        return {**base_status, "status": "unavailable", "detail": _safe_detail(exc) + " " + detail[:300], "latency_ms": _elapsed_ms(started)}
    except (OSError, urllib.error.URLError, ValueError, OptionalRuntimeError, TimeoutError) as exc:
        return {**base_status, "status": "unavailable", "detail": _safe_detail(exc), "latency_ms": _elapsed_ms(started)}


def clickhouse_insert_json_each_row(table: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    global _CLICKHOUSE_BACKOFF_UNTIL
    cfg = _clickhouse_config()
    started = time.perf_counter()
    base_status = {
        "schema_version": CLICKHOUSE_TELEMETRY_SCHEMA_VERSION,
        "component": "clickhouse",
        "operation": "insert_json_each_row",
        "configured": bool(cfg.get("configured")),
        "url": cfg["url_redacted"],
        "table": table,
        "row_count": len(rows),
    }
    if not rows:
        return {**base_status, "status": "skipped", "detail": "no rows", "latency_ms": _elapsed_ms(started)}
    if not cfg.get("enabled"):
        return {**base_status, "status": "disabled", "detail": "ClickHouse telemetry is not enabled", "latency_ms": _elapsed_ms(started)}
    now = time.monotonic()
    if now < _CLICKHOUSE_BACKOFF_UNTIL:
        return {**base_status, "status": "unavailable", "detail": "recent ClickHouse failure backoff", "latency_ms": _elapsed_ms(started)}
    try:
        table_sql = _clickhouse_identifier(table)
        if cfg.get("database"):
            database = _clickhouse_identifier(str(cfg["database"]))
            table_sql = f"{database}.{table_sql}"
        create_query = f"""
        CREATE TABLE IF NOT EXISTS {table_sql}
        (
            schema_version String,
            event_time DateTime64(3, 'UTC'),
            method LowCardinality(String),
            path String,
            route String,
            duration_ms UInt32,
            engine LowCardinality(String),
            source LowCardinality(String)
        )
        ENGINE = MergeTree
        ORDER BY (event_time, route, method)
        """.strip()
        _clickhouse_request(cfg, create_query, data=b"")
        query = f"INSERT INTO {table_sql} FORMAT JSONEachRow"
        data = "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) for row in rows).encode("utf-8")
        status_code, body = _clickhouse_request(cfg, query, data=data)
        ok = 200 <= status_code < 300
        if not ok:
            _CLICKHOUSE_BACKOFF_UNTIL = time.monotonic() + float(cfg.get("backoff_seconds") or 15)
        return {
            **base_status,
            "status": "ok" if ok else "error",
            "http_status": status_code,
            "detail": body[:200] if body else ("ClickHouse insert ok" if ok else "ClickHouse insert failed"),
            "latency_ms": _elapsed_ms(started),
            "bytes": len(data),
            "target_table": table_sql,
        }
    except urllib.error.HTTPError as exc:
        _CLICKHOUSE_BACKOFF_UNTIL = time.monotonic() + float(cfg.get("backoff_seconds") or 15)
        detail = exc.read(500).decode("utf-8", "replace") if hasattr(exc, "read") else str(exc)
        return {**base_status, "status": "unavailable", "detail": _safe_detail(exc) + " " + detail[:300], "latency_ms": _elapsed_ms(started)}
    except (OSError, urllib.error.URLError, ValueError, OptionalRuntimeError) as exc:
        _CLICKHOUSE_BACKOFF_UNTIL = time.monotonic() + float(cfg.get("backoff_seconds") or 15)
        return {**base_status, "status": "unavailable", "detail": _safe_detail(exc), "latency_ms": _elapsed_ms(started)}


def record_api_request(method: str, path: str, *, duration_ms: int, engine: str) -> dict[str, Any]:
    cfg = _clickhouse_config()
    row = {
        "schema_version": "suite-api-request-telemetry-v1",
        "event_time": _clickhouse_datetime_now(),
        "method": str(method or "")[:16],
        "path": str(path or "")[:800],
        "route": urllib.parse.urlparse(str(path or "")).path[:240],
        "duration_ms": int(duration_ms),
        "engine": str(engine or "")[:80],
        "source": "backend.api.read_api",
    }
    return clickhouse_insert_json_each_row(str(cfg.get("table") or "suite_api_request_events"), [row])
