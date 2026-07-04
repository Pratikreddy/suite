#!/usr/bin/env python3
"""Central chat-completion provider chain for Suite agents (Whis, future bots).

One place decides keys and order: Gemini (suite free key) FIRST, OpenRouter
fallback. Callers get the answer text plus full provenance (provider, model,
key source, latency, fallback reason) so replies can show exactly what ran.
Reuses annotation.py's HTTP helpers — no duplicated request code.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from backend.children._shared import annotation as ann

ROOT = Path(__file__).resolve().parents[3]
PRATIKR_ENV = Path("/Users/p/Desktop/main/pratikr/frontend/.env.local")
DEFAULT_OPENROUTER_MODEL = "deepseek/deepseek-chat-v3-0324"  # Whis on pratikr.com


def resolve_openrouter_key() -> tuple[str, str]:
    """(key, source). Order: env -> suite secret -> pratikr .env.local (documented legacy home)."""
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if key:
        return key, "env:OPENROUTER_API_KEY"
    key = ann._openrouter_api_key()
    if key:
        return key, "suite:runtime/secrets/openrouter.json"
    if PRATIKR_ENV.exists():
        for line in PRATIKR_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value, "pratikr:.env.local (paste into Suite Enrichment to move it home)"
    return "", "missing"


def resolve_gemini() -> tuple[str, str, str]:
    """(key, model, source)."""
    key = ann._gemini_api_key()
    model = ann._gemini_model() or "gemini-2.5-flash"
    return key, model, ("suite:runtime/secrets/google-gemini.json" if key else "missing")


def openrouter_model() -> str:
    model = os.environ.get("SUITE_CHAT_OPENROUTER_MODEL", "").strip()
    return model or DEFAULT_OPENROUTER_MODEL


def _gemini_chat(key: str, model: str, system: str, prompt: str, max_tokens: int) -> str:
    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    payload = ann._post_gemini_generate(key, model, body)
    candidates = payload.get("candidates") or []
    parts = ((candidates[0] or {}).get("content") or {}).get("parts") if candidates else []
    text = "".join(str(part.get("text") or "") for part in (parts or []) if isinstance(part, dict)).strip()
    if not text:
        raise RuntimeError(f"gemini returned no text (finishReason={((candidates[0] or {}).get('finishReason') if candidates else 'none')})")
    return text


def _openrouter_chat(key: str, model: str, system: str, prompt: str, max_tokens: int) -> str:
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    payload = ann._post_openrouter_chat(key, {"model": model, "messages": messages, "max_tokens": max_tokens})
    choices = payload.get("choices") or []
    text = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip() if choices else ""
    if not text:
        raise RuntimeError(f"openrouter returned no text ({json.dumps(payload)[:160]})")
    return text


def chat_answer(prompt: str, *, system: str = "", max_tokens: int = 700,
                prefer: str = "auto", model_override: str = "") -> dict[str, Any]:
    """Provider chain per key policy (CEO 2026-07-05): OPENROUTER primary,
    Gemini flash fallback (the Google key is a small free flash-only key).
    prefer: auto (openrouter->gemini) | openrouter | gemini. Never raises; check .ok."""
    chain: list[dict[str, str]] = []
    started = time.perf_counter()

    or_key, or_source = resolve_openrouter_key()
    or_model = model_override if (model_override and prefer in {"auto", "openrouter"}) else openrouter_model()
    if prefer == "gemini":
        chain.append({"provider": "openrouter", "model": or_model, "error": "skipped (provider pinned to gemini)"})
    elif or_key:
        try:
            text = _openrouter_chat(or_key, or_model, system, prompt, max_tokens)
            return {"ok": True, "text": text, "provider": "openrouter", "model": or_model,
                    "key_source": or_source, "latency_ms": round((time.perf_counter() - started) * 1000),
                    "fallback_used": False, "chain": chain}
        except Exception as error:  # noqa: BLE001 - fall through to gemini flash
            chain.append({"provider": "openrouter", "model": or_model, "error": str(error)[:220]})
    else:
        chain.append({"provider": "openrouter", "model": or_model, "error": "no key configured"})

    if prefer == "openrouter":
        return {"ok": False, "text": "", "provider": "", "model": "",
                "key_source": "", "latency_ms": round((time.perf_counter() - started) * 1000),
                "fallback_used": False, "chain": chain + [{"provider": "gemini", "model": "", "error": "skipped (provider pinned to openrouter)"}]}

    gem_key, gem_model, gem_source = resolve_gemini()
    if model_override and prefer == "gemini":
        gem_model = model_override
    if gem_key:
        try:
            text = _gemini_chat(gem_key, gem_model, system, prompt, max_tokens)
            return {"ok": True, "text": text, "provider": "gemini", "model": gem_model,
                    "key_source": gem_source, "latency_ms": round((time.perf_counter() - started) * 1000),
                    "fallback_used": bool(chain), "chain": chain}
        except Exception as error:  # noqa: BLE001
            chain.append({"provider": "gemini", "model": gem_model, "error": str(error)[:220]})
    else:
        chain.append({"provider": "gemini", "model": gem_model, "error": "no key configured"})

    return {"ok": False, "text": "", "provider": "", "model": "",
            "key_source": "", "latency_ms": round((time.perf_counter() - started) * 1000),
            "fallback_used": True, "chain": chain}
