from __future__ import annotations

from types import SimpleNamespace

from backend.api_v2.routes import wallet
from backend.api_v2.routes.wallet import _account_usage, _activity_rows, _sdk_payload


def test_account_usage_returns_only_display_safe_aggregates() -> None:
    result = _account_usage({
        "label": "do-not-return",
        "creator_user_id": "do-not-return",
        "usage": "3.5",
        "usage_daily": 0.5,
        "usage_weekly": 1.5,
        "usage_monthly": 2.5,
        "byok_usage": 0.25,
        "limit": None,
        "limit_remaining": None,
        "is_free_tier": False,
    })
    assert result["usage"] == 3.5
    assert result["usage_daily"] == 0.5
    assert result["byok_usage"] == 0.25
    assert "label" not in result
    assert "creator_user_id" not in result


def test_activity_rows_normalize_official_openrouter_shape() -> None:
    result = _activity_rows([
        {
            "date": "2026-07-15",
            "model": "maker/model",
            "provider_name": "Provider",
            "usage": "1.25",
            "byok_usage_inference": "0.10",
            "requests": "3",
            "prompt_tokens": "100",
            "completion_tokens": 25,
            "reasoning_tokens": 5,
        },
        {"date": "", "model": "bad"},
    ])
    assert result == [{
        "date": "2026-07-15",
        "model": "maker/model",
        "provider_name": "Provider",
        "usage": 1.25,
        "byok_usage_inference": 0.1,
        "requests": 3,
        "prompt_tokens": 100,
        "completion_tokens": 25,
        "reasoning_tokens": 5,
    }]


def test_sdk_payload_uses_json_aliases() -> None:
    class Response:
        def model_dump(self, **kwargs):
            assert kwargs == {"mode": "json", "by_alias": True}
            return {"data": {"date": "2026-07-16"}}

    assert _sdk_payload(Response()) == {"data": {"date": "2026-07-16"}}


def test_wallet_status_uses_official_sdk_and_keeps_account_primary(monkeypatch) -> None:
    class Endpoint:
        def __init__(self, payload):
            self.payload = payload

        def get_credits(self):
            return self.payload

        def get_current_key_metadata(self):
            return self.payload

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "live-inference-key"
            self.credits = Endpoint({"data": {"total_credits": 20, "total_usage": 9}})
            self.api_keys = Endpoint({"data": {
                "usage": 9, "usage_daily": 1, "usage_weekly": 3,
                "usage_monthly": 7, "byok_usage": 0,
            }})

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(wallet, "OpenRouter", FakeClient)
    monkeypatch.setattr(wallet, "_key", lambda _path: "live-inference-key")
    monkeypatch.setattr(wallet, "_management_key", lambda _path: "")
    monkeypatch.setattr(wallet, "_suite_activity", lambda _context: {
        "status": "ready", "source": "servant:model_call_receipts", "rows": [],
    })
    monkeypatch.setattr(wallet, "redis_first_read", lambda _redis, **kwargs: kwargs["loader"]())
    context = SimpleNamespace(config=SimpleNamespace(extensions={"suite_root": ".", "redis_client": None}))

    result = wallet.status(context)

    assert result["sdk"]["official"] is True
    assert result["credits"] == {
        "total": 20.0, "used": 9.0, "available": 11.0,
        "currency": "USD", "live": True,
    }
    assert result["account_usage"]["usage_monthly"] == 7.0
    assert result["account_activity"]["status"] == "management_key_missing"
    assert result["sources"]["credits"].startswith("official-openrouter-python-sdk:")


def test_wallet_management_key_uses_sdk_analytics(monkeypatch) -> None:
    class InferenceClient:
        credits = SimpleNamespace(get_credits=lambda: {
            "data": {"total_credits": 20, "total_usage": 9}
        })
        api_keys = SimpleNamespace(get_current_key_metadata=lambda: {
            "data": {"usage": 9, "usage_daily": 1}
        })

    class ManagementClient:
        analytics = SimpleNamespace(get_user_activity=lambda: {"data": [{
            "date": "2026-07-16", "model": "maker/model", "provider_name": "Provider",
            "usage": 1.5, "requests": 2, "prompt_tokens": 100,
            "completion_tokens": 20, "reasoning_tokens": 0,
        }]})

    class FakeOpenRouter:
        def __init__(self, **kwargs):
            self.client = InferenceClient() if kwargs["api_key"] == "inference" else ManagementClient()

        def __enter__(self):
            return self.client

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(wallet, "OpenRouter", FakeOpenRouter)
    monkeypatch.setattr(wallet, "_key", lambda _path: "inference")
    monkeypatch.setattr(wallet, "_management_key", lambda _path: "management")
    monkeypatch.setattr(wallet, "_suite_activity", lambda _context: {"status": "ready", "rows": []})
    monkeypatch.setattr(wallet, "redis_first_read", lambda _redis, **kwargs: kwargs["loader"]())
    context = SimpleNamespace(config=SimpleNamespace(extensions={"suite_root": ".", "redis_client": None}))

    result = wallet.status(context)

    assert result["account_activity"]["status"] == "ready"
    assert result["account_activity"]["rows"][0]["model"] == "maker/model"
    assert result["account_activity"]["rows"][0]["usage"] == 1.5
