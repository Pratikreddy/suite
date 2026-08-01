"""Small provider adapter used by the Whis Matrix responder.

Credentials stay in Suite's private secret files.  The caller receives only
sanitized provider provenance; keys are never returned or logged.
"""

from __future__ import annotations

import http.client
import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from backend.db.connection import connect
from backend.db.ids import stable_uuid


ROOT = Path(__file__).resolve().parents[3]
SECRETS = ROOT / "runtime" / "secrets"
DEFAULT_OPENROUTER_MODEL = "deepseek/deepseek-chat-v3-0324"


def _secret(name: str) -> dict[str, Any]:
    try:
        value = json.loads((SECRETS / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def openrouter_model() -> str:
    override = os.environ.get("SUITE_CHAT_OPENROUTER_MODEL", "").strip()
    if override:
        return override
    dsn = os.environ.get("SUITE_POSTGRES_DSN", "").strip()
    if dsn:
        connection = None
        try:
            connection = connect(dsn, connect_timeout=3)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT model.provider_model_id
                    FROM suite_model_assignments assignment
                    JOIN suite_models model USING (suite_model_id)
                    WHERE assignment.gate_key = 'whis_conversation'
                      AND assignment.assignment_role = 'primary'
                      AND assignment.is_active
                      AND model.api_provider = 'openrouter'
                      AND model.availability = 'available'
                    LIMIT 1
                    """
                )
                row = cursor.fetchone()
                if row and str(row[0]).strip():
                    return str(row[0]).strip()
        except Exception:
            pass
        finally:
            if connection is not None:
                connection.close()
    return DEFAULT_OPENROUTER_MODEL


def _openrouter(prompt: str, system: str, model: str, max_tokens: int) -> tuple[str, str, dict[str, Any]]:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip() or str(_secret("openrouter.json").get("api_key") or "").strip()
    if not key:
        raise RuntimeError("no OpenRouter key configured")
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens}).encode()
    connection = http.client.HTTPSConnection("openrouter.ai", timeout=120)
    try:
        connection.request("POST", "/api/v1/chat/completions", body=body, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
            "Accept": "application/json", "HTTP-Referer": "http://localhost:8788", "X-Title": "Suite Whis",
        })
        response = connection.getresponse()
        raw = response.read(2_000_000)
        if response.status >= 400:
            raise RuntimeError(f"OpenRouter HTTP {response.status}: {raw.decode('utf-8', 'ignore')[:240]}")
        payload = json.loads(raw.decode())
        text = str((((payload.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
        if not text:
            raise RuntimeError("OpenRouter returned no text")
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        return text, str(payload.get("id") or ""), {
            "input_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
            "cost_amount": str(usage.get("cost") or ""),
        }
    finally:
        connection.close()


def _gemini(prompt: str, system: str, model: str, max_tokens: int) -> tuple[str, str, dict[str, Any]]:
    config = _secret("google-gemini.json")
    key = os.environ.get("GEMINI_API_KEY", "").strip() or str(config.get("api_key") or "").strip()
    if not key:
        raise RuntimeError("no Gemini key configured")
    chosen = model or os.environ.get("GEMINI_MODEL", "").strip() or str(config.get("model") or "gemini-2.5-flash")
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4},
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    path = f"/v1beta/models/{chosen}:generateContent?{urlencode({'key': key})}"
    connection = http.client.HTTPSConnection("generativelanguage.googleapis.com", timeout=120)
    try:
        connection.request("POST", path, body=json.dumps(payload).encode(), headers={"Content-Type": "application/json", "Accept": "application/json"})
        response = connection.getresponse()
        raw = response.read(2_000_000)
        if response.status >= 400:
            raise RuntimeError(f"Gemini HTTP {response.status}: {raw.decode('utf-8', 'ignore')[:240]}")
        result = json.loads(raw.decode())
        candidates = result.get("candidates") or []
        parts = (((candidates[0] or {}).get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(str(part.get("text") or "") for part in parts if isinstance(part, dict)).strip()
        if not text:
            raise RuntimeError("Gemini returned no text")
        usage = result.get("usageMetadata") if isinstance(result.get("usageMetadata"), dict) else {}
        return text, "", {
            "input_tokens": int(usage.get("promptTokenCount") or 0),
            "output_tokens": int(usage.get("candidatesTokenCount") or 0),
            "total_tokens": int(usage.get("totalTokenCount") or 0),
            "cost_amount": "",
        }
    finally:
        connection.close()


def _record_receipt(*, provider: str, model: str, provider_request_id: str,
                    request_hash: str, usage: dict[str, Any], latency_ms: int,
                    started_at: datetime, completed_at: datetime) -> str:
    """Record the servant receipt without storing the private prompt or reply."""

    dsn = os.environ.get("SUITE_POSTGRES_DSN", "").strip()
    if not dsn:
        return "unconfigured"
    connection = None
    try:
        from decimal import Decimal, InvalidOperation
        from psycopg2.extras import Json

        connection = connect(dsn, connect_timeout=3)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT suite_model_id,input_price_per_million,output_price_per_million,currency
                FROM suite_models
                WHERE api_provider=%s AND provider_model_id=%s
                LIMIT 1
                """,
                (provider, model),
            )
            row = cursor.fetchone()
            if not row:
                connection.rollback()
                return "catalogue_missing"
            input_tokens = max(0, int(usage.get("input_tokens") or 0))
            output_tokens = max(0, int(usage.get("output_tokens") or 0))
            total_tokens = max(input_tokens + output_tokens, int(usage.get("total_tokens") or 0))
            try:
                cost = Decimal(str(usage.get("cost_amount") or ""))
            except InvalidOperation:
                cost = Decimal(0)
            if cost < 0:
                cost = Decimal(0)
            if cost == 0 and (input_tokens or output_tokens):
                cost = (
                    Decimal(input_tokens) * Decimal(row[1])
                    + Decimal(output_tokens) * Decimal(row[2])
                ) / Decimal(1_000_000)
            receipt_id = stable_uuid(
                "servant.model_call",
                provider,
                provider_request_id or request_hash,
                "whis_conversation",
            )
            cursor.execute(
                """
                INSERT INTO model_call_receipts(
                  model_call_receipt_id,suite_model_id,api_provider,provider_model_id,
                  provider_request_id,gate_key,request_hash,input_tokens,output_tokens,total_tokens,
                  cost_amount,currency,latency_ms,status,failure_code,started_at,completed_at,metadata
                ) VALUES (%s,%s,%s,%s,%s,'whis_conversation',%s,%s,%s,%s,%s,%s,%s,
                          'succeeded','',%s,%s,%s)
                ON CONFLICT (model_call_receipt_id) DO NOTHING
                """,
                (
                    receipt_id, row[0], provider, model, provider_request_id, request_hash,
                    input_tokens, output_tokens, total_tokens, cost, row[3], max(0, latency_ms),
                    started_at, completed_at,
                    Json({"surface": "whis", "stores_prompt": False, "stores_reply": False}),
                ),
            )
        connection.commit()
        return "recorded"
    except Exception:
        if connection is not None:
            connection.rollback()
        return "failed"
    finally:
        if connection is not None:
            connection.close()


def chat_answer(prompt: str, *, system: str = "", max_tokens: int = 700,
                prefer: str = "auto", model_override: str = "") -> dict[str, Any]:
    started = time.perf_counter()
    started_at = datetime.now(UTC)
    request_hash = hashlib.sha256(f"{system}\n\n{prompt}".encode("utf-8")).hexdigest()
    chain: list[dict[str, str]] = []
    order = ["openrouter", "gemini"] if prefer == "auto" else [prefer]
    for provider in order:
        try:
            if provider == "openrouter":
                model = model_override or openrouter_model()
                text, request_id, usage = _openrouter(prompt, system, model, max_tokens)
            elif provider == "gemini":
                model = model_override
                text, request_id, usage = _gemini(prompt, system, model, max_tokens)
                if not model:
                    model = str(_secret("google-gemini.json").get("model") or "gemini-2.5-flash")
            else:
                raise RuntimeError(f"unsupported provider: {provider}")
            completed_at = datetime.now(UTC)
            latency_ms = round((time.perf_counter() - started) * 1000)
            receipt_status = _record_receipt(
                provider=provider, model=model, provider_request_id=request_id,
                request_hash=request_hash, usage=usage, latency_ms=latency_ms,
                started_at=started_at, completed_at=completed_at,
            )
            return {"ok": True, "text": text, "provider": provider, "model": model,
                    "provider_request_id": request_id,
                    "usage": usage, "receipt_status": receipt_status,
                    "latency_ms": latency_ms,
                    "fallback_used": bool(chain), "chain": chain}
        except Exception as error:  # keep Whis alive and try the approved fallback
            chain.append({"provider": provider, "model": model_override, "error": str(error)[:220]})
    return {"ok": False, "text": "", "provider": "", "model": "",
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "fallback_used": bool(chain), "chain": chain}
