"""OpenRouter Wallet account state plus PostgreSQL servant-call activity.

OpenRouter remains the authority for account credits and account-wide activity.
PostgreSQL ``model_call_receipts`` remains the exact Suite-only usage truth.
Redis stores only a short-lived rebuildable response cache.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from openrouter import OpenRouter
from openrouter import __version__ as openrouter_sdk_version
from psycopg2.extras import RealDictCursor

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import OpenRouterWalletUpdateRequest
from ..read_cache import cache_key, invalidate_read_namespace, redis_first_read


def _secret_path(context: RequestContext) -> Path:
    root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
    return root / "runtime" / "secrets" / "openrouter.json"


def _key(path: Path) -> str:
    env = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env:
        return env
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(payload.get("api_key") or "").strip() if isinstance(payload, dict) else ""


def _secret_payload(path: Path) -> dict[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        str(key): str(value).strip()
        for key, value in payload.items()
        if isinstance(value, str) and str(value).strip()
    }


def _management_key(path: Path) -> str:
    env = os.environ.get("OPENROUTER_MANAGEMENT_API_KEY", "").strip()
    if env:
        return env
    return _secret_payload(path).get("management_api_key", "")


def _money(value: object) -> float:
    try:
        return round(float(value or 0), 10)
    except (TypeError, ValueError):
        return 0.0


def _integer(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _sdk_payload(value: object) -> object:
    """Convert official SDK responses to ordinary JSON-safe containers."""

    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, Mapping):
        return dict(value)
    return value


def _sdk_data(value: object) -> object:
    payload = _sdk_payload(value)
    if isinstance(payload, Mapping) and "data" in payload:
        return payload["data"]
    return payload


def _sdk_source(endpoint: str) -> str:
    return f"official-openrouter-python-sdk:{openrouter_sdk_version}:{endpoint}"


def _account_usage(payload: Mapping[str, Any]) -> dict[str, object]:
    """Return only display-safe aggregate fields from ``GET /api/v1/key``."""

    return {
        "limit": None if payload.get("limit") is None else _money(payload.get("limit")),
        "limit_remaining": (
            None if payload.get("limit_remaining") is None
            else _money(payload.get("limit_remaining"))
        ),
        "limit_reset": str(payload.get("limit_reset") or ""),
        "include_byok_in_limit": bool(payload.get("include_byok_in_limit")),
        "usage": _money(payload.get("usage")),
        "usage_daily": _money(payload.get("usage_daily")),
        "usage_weekly": _money(payload.get("usage_weekly")),
        "usage_monthly": _money(payload.get("usage_monthly")),
        "byok_usage": _money(payload.get("byok_usage")),
        "byok_usage_daily": _money(payload.get("byok_usage_daily")),
        "byok_usage_weekly": _money(payload.get("byok_usage_weekly")),
        "byok_usage_monthly": _money(payload.get("byok_usage_monthly")),
        "is_free_tier": bool(payload.get("is_free_tier")),
    }


def _activity_rows(payload: object) -> list[dict[str, object]]:
    """Normalize the official 30-day OpenRouter activity response."""

    rows = payload if isinstance(payload, list) else []
    normalized: list[dict[str, object]] = []
    for item in rows:
        if not isinstance(item, Mapping):
            continue
        date = str(item.get("date") or item.get("date_") or "")
        model = str(item.get("model") or item.get("model_permaslug") or "unknown")
        if len(date) != 10 or not model:
            continue
        normalized.append({
            "date": date,
            "model": model,
            "provider_name": str(item.get("provider_name") or ""),
            "usage": _money(item.get("usage")),
            "byok_usage_inference": _money(item.get("byok_usage_inference")),
            "requests": _integer(item.get("requests")),
            "prompt_tokens": _integer(item.get("prompt_tokens")),
            "completion_tokens": _integer(item.get("completion_tokens")),
            "reasoning_tokens": _integer(item.get("reasoning_tokens")),
        })
    return normalized


def _suite_activity(context: RequestContext) -> dict[str, object]:
    """Exact Suite-attributed spend from the servant receipt table."""

    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT (completed_at AT TIME ZONE 'UTC')::date::text AS date,
                       provider_model_id AS model,
                       api_provider AS provider_name,
                       coalesce(sum(cost_amount),0)::float8 AS usage,
                       count(*)::int AS requests,
                       coalesce(sum(input_tokens),0)::bigint AS prompt_tokens,
                       coalesce(sum(output_tokens),0)::bigint AS completion_tokens
                FROM model_call_receipts
                GROUP BY 1,2,3
                ORDER BY 1,2,3
                """
            )
            rows = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT count(*)::int AS requests,
                       coalesce(sum(cost_amount),0)::float8 AS usage,
                       coalesce(sum(total_tokens),0)::bigint AS tokens,
                       min(completed_at) AS first_call_at,
                       max(completed_at) AS last_call_at
                FROM model_call_receipts
                """
            )
            totals = dict(cursor.fetchone())
        connection.rollback()
    finally:
        connection.close()
    return {
        "status": "ready",
        "source": "servant:model_call_receipts",
        "window_days": 0,
        "rows": [
            {
                **row,
                "usage": _money(row.get("usage")),
                "requests": _integer(row.get("requests")),
                "prompt_tokens": _integer(row.get("prompt_tokens")),
                "completion_tokens": _integer(row.get("completion_tokens")),
                "reasoning_tokens": 0,
                "byok_usage_inference": 0.0,
            }
            for row in rows
        ],
        "totals": totals,
    }


def _write_secret(path: Path, payload: Mapping[str, str]) -> None:
    cleaned = {str(key): str(value) for key, value in payload.items() if str(value).strip()}
    if not cleaned:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    descriptor, temporary = tempfile.mkstemp(prefix="openrouter-", suffix=".json", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(cleaned, handle, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def status(context: RequestContext) -> dict[str, object]:
    path = _secret_path(context)

    def load() -> dict[str, object]:
        key = _key(path)
        management_key = _management_key(path)
        result: dict[str, object] = {
            "schema_version": "suite-openrouter-wallet-v4", "configured": bool(key),
            "provider": "openrouter", "key": {"masked": f"{key[:5]}…{key[-4:]}" if key else ""},
            "sdk": {"name": "openrouter", "version": openrouter_sdk_version, "official": True},
            "retrieved_at": datetime.now(UTC).isoformat(),
            "management_key": {
                "configured": bool(management_key),
                "masked": f"{management_key[:5]}…{management_key[-4:]}" if management_key else "",
            },
            "credits": {}, "account_usage": {},
            "account_activity": {
                "status": "management_key_missing" if not management_key else "unavailable",
                "source": _sdk_source("analytics.get_user_activity"),
                "window_days": 30,
                "rows": [],
            },
            "suite_activity": {},
            "errors": {}, "error": "",
            "sources": {
                "credits": _sdk_source("credits.get_credits"),
                "key_usage": _sdk_source("api_keys.get_current_key_metadata"),
                "account_activity": _sdk_source("analytics.get_user_activity"),
                "suite_activity": "servant:model_call_receipts",
            },
        }
        result["suite_activity"] = _suite_activity(context)
        if not key:
            result["errors"] = {"key": "OpenRouter inference key is not configured"}
            return result
        try:
            with OpenRouter(api_key=key, timeout_ms=20_000) as client:
                credits_data = _sdk_data(client.credits.get_credits())
                if not isinstance(credits_data, Mapping):
                    raise TypeError("OpenRouter credits response has no data object")
                total = _money(credits_data.get("total_credits"))
                used = _money(credits_data.get("total_usage"))
                result["credits"] = {
                    "total": total,
                    "used": used,
                    "available": max(0.0, total - used),
                    "currency": "USD",
                    "live": True,
                }
                key_data = _sdk_data(client.api_keys.get_current_key_metadata())
                result["account_usage"] = _account_usage(
                    key_data if isinstance(key_data, Mapping) else {}
                )
        except Exception:
            result["error"] = "Live OpenRouter account totals are temporarily unavailable"
            result["errors"]["credits"] = result["error"]
            result["errors"]["key_usage"] = result["error"]
        if management_key:
            try:
                with OpenRouter(api_key=management_key, timeout_ms=30_000) as client:
                    data = _sdk_data(client.analytics.get_user_activity())
                result["account_activity"] = {
                    "status": "ready",
                    "source": _sdk_source("analytics.get_user_activity"),
                    "window_days": 30,
                    "rows": _activity_rows(data),
                }
            except Exception:
                result["account_activity"] = {
                    "status": "unavailable",
                    "source": _sdk_source("analytics.get_user_activity"),
                    "window_days": 30,
                    "rows": [],
                }
                result["errors"]["account_activity"] = "OpenRouter account activity is temporarily unavailable"
        return result

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("wallet.openrouter", {"contract": "account-activity-v4-sdk"}),
        loader=load, ttl_seconds=30,
    )


def update(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, OpenRouterWalletUpdateRequest)
    path = _secret_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _secret_payload(path)
    if body.action in {"clear", "clear_management"}:
        payload.pop("api_key" if body.action == "clear" else "management_api_key", None)
        _write_secret(path, payload)
    else:
        if not body.api_key:
            raise ApiError(400, "wallet_key_missing", "OpenRouter key is required", audit=True)
        payload["api_key" if body.action == "save" else "management_api_key"] = body.api_key
        _write_secret(path, payload)
    invalidate_read_namespace(context.config.extensions.get("redis_client"), "wallet.openrouter")
    return HandlerResult({
        "configured": body.action in {"save", "save_management"},
        "provider": "openrouter",
        "key_kind": "management" if "management" in body.action else "inference",
    })


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        "wallet.openrouter.status", "GET", "/v2/wallet/openrouter", "wallet", status,
        False, (), auth_required=False, response_schema="suite-openrouter-wallet-v4",
        description="Official OpenRouter SDK account aggregates plus separately labeled PostgreSQL Suite-call activity.",
    ))
    registry.register(RouteSpec(
        "wallet.openrouter.update", "POST", "/v2/wallet/openrouter", "wallet", update,
        True, ("admin",), request_model=OpenRouterWalletUpdateRequest,
        response_schema="suite-openrouter-wallet-v4", idempotency_required=True,
        confirmation_required=True, description="Save or clear an inference or management key without returning it.",
    ))
