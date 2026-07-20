"""Environment factory used by Uvicorn at the Task 13 cutover."""

from __future__ import annotations

import os
import json
from pathlib import Path

from backend.aichats.config import configured_import_sources
from backend.db.connection import connect
from backend.integrations import ObsidianVaultConfig, PratikrBundleConfig
from backend.integrations.pratikr import PratikrEventsProvider
from backend.search.cache import RedisClient
from backend.ui_registry.service import validate_ui_registry
from backend.ui_registry.seed import seed_current_ui
from backend.agentops.repository import write_agentops_entry
from backend.api_v2.errors import ApiError
from backend.api_v2.security import (
    authenticate_session,
    create_session,
    ensure_local_ui_principal,
)

from .app import build_canonical_route_registry, create_app
from .config import ApiConfig
from .spa import attach_spa


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def _integer(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default))
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def _number(name: str, default: float) -> float:
    raw = os.environ.get(name, str(default))
    try:
        return float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number") from exc


def _path(name: str, default: str, root: Path) -> Path:
    value = Path(os.environ.get(name, default).strip()).expanduser()
    return (root / value).resolve() if not value.is_absolute() else value.resolve()


def _roots(name: str, root: Path) -> tuple[Path, ...]:
    return tuple(
        _path(name, value.strip(), root)
        for value in os.environ.get(name, "").split(",")
        if value.strip()
    )


def create_app_from_env():
    dsn = _required("SUITE_POSTGRES_DSN")
    suite_root = Path(_required("SUITE_ROOT")).resolve()
    origins = tuple(
        value.strip()
        for value in _required("SUITE_API_ALLOWED_ORIGINS").split(",")
        if value.strip()
    )
    timeout_seconds = _number("SUITE_API_TIMEOUT_SECONDS", 15.0)
    statement_timeout_ms = max(100, int(timeout_seconds * 1000))
    events_url = os.environ.get("SUITE_PRATIKR_EVENTS_EXPORT_URL", "").strip()
    events_token = os.environ.get("SUITE_PRATIKR_EVENTS_EXPORT_TOKEN", "").strip()
    if bool(events_url) != bool(events_token):
        raise RuntimeError("Pratikr events URL and token must be configured together")
    import_sources = configured_import_sources()
    extensions = {
        "suite_root": suite_root,
        "heartbeat_dir": _path("SUITE_HEARTBEAT_DIR", "runtime/production/heartbeats", suite_root),
        "obsidian_config": ObsidianVaultConfig(
            _path("SUITE_OBSIDIAN_MANAGED_ROOT", "runtime/production/generated/obsidian", suite_root),
            _roots("SUITE_OBSIDIAN_MEDIA_ROOTS", suite_root),
        ),
        "pratikr_bundle_config": PratikrBundleConfig(
            _path("SUITE_PRATIKR_BUNDLE_ROOT", "runtime/production/generated/pratikr", suite_root),
            _roots("SUITE_PRATIKR_MEDIA_ROOTS", suite_root),
        ),
        "collector_providers": (
            {"website_events": PratikrEventsProvider(events_url, events_token)} if events_url else {}
        ),
        "redis_client": RedisClient(
            host=_required("SUITE_REDIS_HOST"),
            port=_integer("SUITE_REDIS_PORT", 6379),
            timeout_seconds=min(1.0, timeout_seconds),
        ),
        "aichat_import_sources": import_sources,
    }
    config = ApiConfig(
        connection_factory=lambda: connect(
            dsn,
            connect_timeout=max(1, min(10, int(timeout_seconds))),
            options=(
                f"-c statement_timeout={statement_timeout_ms} "
                f"-c idle_in_transaction_session_timeout={max(1000, statement_timeout_ms * 2)}"
            ),
        ),
        allowed_origins=origins,
        request_body_limit=_integer("SUITE_API_BODY_LIMIT", 1_048_576),
        request_timeout_seconds=timeout_seconds,
        read_rate_limit=_integer("SUITE_API_READ_RATE", 120),
        write_rate_limit=_integer("SUITE_API_WRITE_RATE", 30),
        rate_window_seconds=_integer("SUITE_API_RATE_WINDOW_SECONDS", 60),
        session_ttl_seconds=_integer("SUITE_API_SESSION_TTL_SECONDS", 3600),
        idempotency_ttl_seconds=_integer("SUITE_API_IDEMPOTENCY_TTL_SECONDS", 86_400),
        extensions=extensions,
    )
    routes = build_canonical_route_registry()
    registry_connection = config.connection_factory()
    try:
        if os.environ.get("SUITE_ENV", "").strip().lower() == "test":
            with registry_connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM suite_ui_registry_current")
                empty_test_registry = int(cursor.fetchone()[0]) == 0
            registry_connection.rollback()
            if empty_test_registry:
                approval, _ = write_agentops_entry(registry_connection, {
                    "logical_key": "suite.test.ui-registry-bootstrap",
                    "idempotency_key": "suite:test:ui-registry-bootstrap:v1",
                    "entry_type": "approval",
                    "title": "Approve isolated test UI registry",
                    "content_markdown": "Isolated scratch runtime approval for the enforced UI contract.",
                    "status": "active",
                    "owner_id": "suite-system-test",
                    "privacy_level": "internal",
                    "effective_at": "1970-01-01T00:00:00+00:00",
                    "proofs": [], "relationships": [],
                    "tags": ["test-only", "ui-registry"],
                    "metadata": {"test_only": True, "durable_production_truth": False},
                })
                seed_current_ui(registry_connection, approval.agentops_id)
        validate_ui_registry(registry_connection, routes.routes)
    finally:
        registry_connection.close()
    app = create_app(config, registry=routes)
    root = os.environ.get("SUITE_UI_ROOT", "").strip()
    if not root:
        raise RuntimeError("SUITE_UI_ROOT is required")
    def local_ui_session_headers(request):
        existing = request.cookies.get(config.cookie_name, "")
        connection = config.connection_factory()
        try:
            if existing:
                try:
                    authenticate_session(connection, existing)
                    return ()
                except ApiError:
                    pass
            principal = ensure_local_ui_principal(connection)
            session = create_session(
                connection,
                principal,
                user_agent=request.headers.get("user-agent", ""),
                client_ip=request.client.host if request.client else "",
                ttl_seconds=config.session_ttl_seconds,
            )
        finally:
            connection.close()
        secure = "; Secure" if request.url.scheme == "https" else ""
        return (
            (
                "set-cookie",
                f"{config.cookie_name}={session['session_secret']}; Path=/; "
                f"Max-Age={config.session_ttl_seconds}{secure}; HttpOnly; SameSite=Strict",
            ),
            (
                "set-cookie",
                f"suite_csrf={session['csrf_token']}; Path=/; "
                f"Max-Age={config.session_ttl_seconds}{secure}; SameSite=Strict",
            ),
        )

    attach_spa(app, Path(root), session_headers=local_ui_session_headers)
    return app
