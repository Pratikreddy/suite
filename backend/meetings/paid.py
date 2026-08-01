"""One bounded OpenRouter audio transcription with live wallet and servant receipt."""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping
from uuid import UUID

from psycopg2.extras import Json, RealDictCursor

from backend.db.ids import stable_uuid
from backend.meetings.repository import append_paid_transcript, current_meeting


GATE_KEY = "meetings_audio_transcription"
PROVIDER = "openrouter"
PROMPT_VERSION = "meeting-paid-transcript-v1"


def _secret(root: Path) -> str:
    path = root / "runtime" / "secrets" / "openrouter.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        key = str(value.get("api_key") or "").strip()
    except (OSError, json.JSONDecodeError):
        key = ""
    if not key:
        raise RuntimeError("OpenRouter Wallet key is not configured")
    return key


def _request(url: str, key: str, *, body: Mapping[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
    request = urllib.request.Request(
        url, data=data, method="GET" if body is None else "POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "Suite Meetings"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenRouter returned HTTP {exc.code}: {detail[:500]}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError("OpenRouter request failed safely") from exc
    if not isinstance(result, dict):
        raise RuntimeError("OpenRouter returned an invalid response")
    return result


def _wallet(key: str) -> dict[str, Decimal]:
    result = _request("https://openrouter.ai/api/v1/credits", key)
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    credits = Decimal(str(data.get("total_credits") or 0))
    used = Decimal(str(data.get("total_usage") or 0))
    return {"total_credits": credits, "total_usage": used, "available": max(Decimal("0"), credits - used)}


def _audio_path(root: Path, manifest: Mapping[str, Any]) -> Path:
    artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), Mapping) else {}
    value = str(artifacts.get("audio_wav") or "")
    path = Path(value) if value else Path()
    path = path.resolve() if path.is_absolute() else (root / path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise RuntimeError("Meeting audio is outside the Suite root")
    if not path.is_file():
        raise RuntimeError("Meeting audio is unavailable")
    return path


def _content(response: Mapping[str, Any]) -> str:
    choices = response.get("choices") if isinstance(response.get("choices"), list) else []
    message = choices[0].get("message") if choices and isinstance(choices[0], Mapping) else {}
    content = message.get("content") if isinstance(message, Mapping) else ""
    if isinstance(content, list):
        text = "\n".join(str(item.get("text") or "") for item in content if isinstance(item, Mapping))
    else:
        text = str(content or "")
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    if not text:
        raise RuntimeError("OpenRouter returned no transcript text")
    return text


def run_paid_transcription(
    connection: Any,
    *,
    root: Path,
    meeting_id: UUID,
    provider_model_id: str,
    max_cost_usd: Decimal = Decimal("0.50"),
) -> dict[str, Any]:
    current = current_meeting(connection, meeting_id)
    if current is None:
        raise RuntimeError("Meeting was not found")
    # ``current_meeting`` is a read, but PostgreSQL still opens a transaction.
    # The worker heartbeat/finish paths require an idle connection, so close
    # that read transaction before the potentially long provider workflow.
    connection.rollback()
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT model.suite_model_id,model.input_modalities
            FROM suite_models model JOIN suite_model_assignments assignment USING(suite_model_id)
            WHERE model.api_provider=%s AND model.provider_model_id=%s
              AND model.availability='available' AND assignment.gate_key=%s
              AND assignment.is_active
            LIMIT 1
            """,
            (PROVIDER, provider_model_id, GATE_KEY),
        )
        model = cursor.fetchone()
    connection.rollback()
    if model is None or "audio" not in list(model["input_modalities"] or []):
        raise RuntimeError("selected Wallet model is not assigned for Meeting audio")
    audio = _audio_path(root, current.get("artifact_manifest") or {})
    audio_hash = hashlib.sha256(audio.read_bytes()).hexdigest()
    request_hash = hashlib.sha256(f"{PROVIDER}:{provider_model_id}:{audio_hash}:{PROMPT_VERSION}".encode()).hexdigest()
    receipt_id = stable_uuid("servant.model_call", PROVIDER, request_hash)
    key = _secret(root)
    wallet = _wallet(key)
    if wallet["available"] < max_cost_usd:
        raise RuntimeError("OpenRouter Wallet available balance is below the per-call safety cap")
    started = datetime.now(UTC)
    started_clock = time.monotonic()
    status = "failed"
    failure_code = "provider_failed"
    response: dict[str, Any] = {}
    transcript = ""
    try:
        with tempfile.TemporaryDirectory(prefix="suite-meeting-paid-") as temporary:
            encoded_path = Path(temporary) / "meeting.mp3"
            convert = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(audio), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(encoded_path)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600, check=False,
            )
            if convert.returncode != 0 or not encoded_path.is_file():
                raise RuntimeError("Meeting audio preparation failed")
            audio_b64 = base64.b64encode(encoded_path.read_bytes()).decode("ascii")
            response = _request(
                "https://openrouter.ai/api/v1/chat/completions", key, timeout=900,
                body={
                    "model": provider_model_id,
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": "Transcribe this meeting accurately in English and preserve domain terms. Return only speaker-labelled turns, one turn per line, using exactly Speaker 1:, Speaker 2:, Speaker 3: and so on. Keep the same provisional number for the same voice throughout. Never guess real names. Do not return an unlabelled paragraph."},
                        {"type": "input_audio", "input_audio": {"data": audio_b64, "format": "mp3"}},
                    ]}],
                    "temperature": 0,
                    "max_tokens": 24000,
                },
            )
            transcript = _content(response)
        status = "succeeded"
        failure_code = ""
    except Exception as exc:
        failure_code = type(exc).__name__.lower()[:80]
        raise
    finally:
        completed = datetime.now(UTC)
        usage = response.get("usage") if isinstance(response.get("usage"), Mapping) else {}
        input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        total_tokens = max(int(usage.get("total_tokens") or 0), input_tokens + output_tokens)
        cost = Decimal(str(usage.get("cost") or 0))
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO model_call_receipts(
                  model_call_receipt_id,suite_model_id,api_provider,provider_model_id,
                  provider_request_id,gate_key,request_hash,input_tokens,output_tokens,
                  total_tokens,cost_amount,currency,latency_ms,status,failure_code,
                  started_at,completed_at,metadata
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'USD',%s,%s,%s,%s,%s,%s)
                ON CONFLICT (model_call_receipt_id) DO NOTHING
                """,
                (receipt_id,model["suite_model_id"],PROVIDER,provider_model_id,str(response.get("id") or ""),GATE_KEY,
                 request_hash,input_tokens,output_tokens,total_tokens,cost,int((time.monotonic()-started_clock)*1000),
                 status,failure_code,started,completed,Json({
                     "meeting_source_record_id": str(current["source_record_id"]),
                     "prompt_version": PROMPT_VERSION,
                     "wallet_available_before": str(wallet["available"]),
                     "per_call_safety_cap_usd": str(max_cost_usd),
                     "audio_sha256": audio_hash,
                     "raw_audio_not_stored_in_receipt": True,
                 }))
            )
        if status != "succeeded":
            connection.commit()
    result = append_paid_transcript(
        connection, meeting_id, transcript_text=transcript, provider=PROVIDER,
        provider_model_id=provider_model_id, model_call_receipt_id=receipt_id,
    )
    return {
        **result, "model_call_receipt_id": str(receipt_id), "provider": PROVIDER,
        "provider_model_id": provider_model_id, "cost_usd": str(Decimal(str((response.get("usage") or {}).get("cost") or 0))),
        "cache_namespace": "meetings", "father_ids": [result["palimpsest_id"]],
    }
