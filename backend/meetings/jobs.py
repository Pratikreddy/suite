"""Allowlisted Meeting extraction job; source originals are never processed in place."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from backend.children.meetings.meeting_bric import meeting_id_for
from backend.meetings.recover import recover_processed_meeting
from backend.meetings.paid import run_paid_transcription
from backend.meetings.repository import current_meeting
from backend.path_policy import DESKTOP_ROOT, MEETING_INBOX, ROOT


_VIDEO = {".mov", ".mp4", ".m4v", ".qt"}


def _has_retained_outputs(manifest: Mapping[str, Any]) -> bool:
    """Only discard a Desktop original when its compact replacements exist."""

    artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), Mapping) else {}
    required = ("compressed_proxy", "audio_wav")
    for key in required:
        value = str(artifacts.get(key) or "")
        raw = Path(value) if value else Path()
        path = raw.resolve() if raw.is_absolute() else (ROOT / raw).resolve()
        if not path.is_file() or not path.is_relative_to(ROOT):
            return False
    return True


def _delete_desktop_original_after_success(source: Path, manifest: Mapping[str, Any]) -> bool:
    """Delete only a validated Desktop source; never touch retained artifacts."""

    if (
        source.is_file()
        and source.resolve().parent == DESKTOP_ROOT.resolve()
        and _has_retained_outputs(manifest)
    ):
        source.unlink()
    return not source.exists()


def _confined(relative: str) -> Path:
    candidates = [(DESKTOP_ROOT / relative).resolve(), (ROOT / relative).resolve(), (MEETING_INBOX / relative).resolve()]
    roots = (DESKTOP_ROOT.resolve(), ROOT.resolve(), MEETING_INBOX.resolve())
    for candidate in candidates:
        if not candidate.is_file() or candidate.suffix.lower() not in _VIDEO:
            continue
        if any(candidate.is_relative_to(root) for root in roots):
            return candidate
    raise ValueError("the selected Meeting video was not found in an approved local source")


def _desktop_videos() -> list[Path]:
    rows = [path for path in DESKTOP_ROOT.iterdir() if path.is_file() and path.suffix.lower() in _VIDEO]
    if not rows:
        raise ValueError("no Meeting video was found on Desktop")
    return sorted(rows, key=lambda path: (path.stat().st_mtime_ns, path.name))


def _existing_meeting(context: Any, meeting_id: str) -> tuple[Any, Any] | None:
    with context.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT meeting_id,palimpsest_id FROM meetings
            WHERE source_record_id=%s AND state='active' AND is_tombstone=false
            ORDER BY source_version DESC LIMIT 1
            """,
            (meeting_id,),
        )
        row = cursor.fetchone()
    context.connection.rollback()
    return row


def _extract_one(source: Path, payload: Mapping[str, Any], context: Any, mode: str) -> Mapping[str, Any]:
    context.raise_if_cancelled()
    source_meeting_id = meeting_id_for(source)
    existing = _existing_meeting(context, source_meeting_id)
    if existing is not None:
        child_meeting_id, father_id = existing
        paid_result: Mapping[str, Any] = {}
        status = "skipped_existing"
        # A deliberate Paid pull must upgrade an existing Local transcript.
        # Previously it silently skipped the meeting, which left two meetings
        # from the same pull with different transcript quality.
        current = current_meeting(context.connection, child_meeting_id)
        current_manifest = dict((current or {}).get("artifact_manifest") or {})
        if mode == "paid" and str(current_manifest.get("transcript_source") or "") != "paid":
            provider_model_id = str(payload.get("provider_model_id") or "").strip()
            if not provider_model_id:
                raise ValueError("choose a Wallet-approved paid transcription model")
            paid_result = run_paid_transcription(
                context.connection,
                root=ROOT,
                meeting_id=child_meeting_id,
                provider_model_id=provider_model_id,
                max_cost_usd=Decimal("0.50"),
            )
            status = "upgraded_existing_paid"
        # Desktop is only the human inbox.  Once the compressed proxy, audio,
        # and requested transcript are complete, remove the large original;
        # Suite keeps the compressed proxy and extracted audio only.
        original_deleted = _delete_desktop_original_after_success(source, current_manifest)
        return {
            "meeting_id": source_meeting_id,
            "father_ids": list(paid_result.get("father_ids") or [str(father_id)]),
            "status": status,
            "paid_transcription": dict(paid_result),
            "desktop_original_deleted": original_deleted,
        }

    MEETING_INBOX.mkdir(parents=True, exist_ok=True)
    staged = MEETING_INBOX / source.name
    if source.resolve() != staged.resolve():
        shutil.copy2(source, staged)
    context.raise_if_cancelled()
    meeting_id = meeting_id_for(staged)
    command = [sys.executable, str(ROOT / "backend/children/meetings/meeting_bric.py"), "run", "--input", str(staged), "--meeting-id", meeting_id]
    if mode == "paid":
        command.append("--no-transcribe")
    result = subprocess.run(command, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=7000, check=False)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "Meeting extraction failed")[-1000:])
    recovered = recover_processed_meeting(context.connection, ROOT, meeting_id)
    identity = _existing_meeting(context, meeting_id)
    if identity is None:
        raise RuntimeError("Meeting identity was not created after extraction")
    child_meeting_id, father_id = identity
    paid_result: Mapping[str, Any] = {}
    if mode == "paid":
        provider_model_id = str(payload.get("provider_model_id") or "").strip()
        if not provider_model_id:
            raise ValueError("choose a Wallet-approved paid transcription model")
        paid_result = run_paid_transcription(
            context.connection,
            root=ROOT,
            meeting_id=child_meeting_id,
            provider_model_id=provider_model_id,
            max_cost_usd=Decimal("0.50"),
        )
    # The bric has already deleted its temporary Suite inbox copy after
    # validation.  Delete the original Desktop inbox item only after every
    # requested stage above succeeds.
    original_deleted = _delete_desktop_original_after_success(source, manifest={"artifacts": {
        "compressed_proxy": str(ROOT / "data" / "children" / "meetings" / "library" / meeting_id / "compressed" / f"{meeting_id}.proxy.mp4"),
        "audio_wav": str(ROOT / "data" / "children" / "meetings" / "library" / meeting_id / "audio" / f"{meeting_id}.audio.wav"),
    }})
    return {
        "meeting_id": meeting_id,
        "recovery": recovered,
        "paid_transcription": dict(paid_result),
        "father_ids": list(paid_result.get("father_ids") or [str(father_id)]),
        "status": "created",
        "desktop_original_deleted": original_deleted,
    }


def extract(payload: Mapping[str, Any], context: Any) -> Mapping[str, Any]:
    context.raise_if_cancelled()
    mode = str(payload.get("transcription_mode") or "paid")
    if mode not in {"local", "paid"}:
        raise ValueError("Meeting transcription mode is invalid")
    action = str(payload.get("action") or "")
    sources = _desktop_videos() if action == "scan_desktop" else [_confined(str(payload.get("relative_path") or ""))]
    rows = [_extract_one(source, payload, context, mode) for source in sources]
    created = [row for row in rows if row.get("status") == "created"]
    return {
        "ok": True,
        "transcription_mode": mode,
        "scanned": len(sources),
        "created": len(created),
        "skipped_existing": len(rows) - len(created),
        "meetings": rows,
        "cache_namespace": "meetings",
        "father_ids": [father_id for row in rows for father_id in row.get("father_ids", [])],
    }
