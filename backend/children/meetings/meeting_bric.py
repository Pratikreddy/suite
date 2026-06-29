#!/usr/bin/env python3
"""Canonical Palimpsest meeting extraction bric.

This wrapper owns source selection, source stability checks, raw-preservation
policy, and machine-readable bric summaries. It delegates extraction to the
existing process_meeting.py engine.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CODE_ROOT = Path(__file__).resolve().parent
SUITE_ROOT = CODE_ROOT.parents[2]
MEETING_ROOT = SUITE_ROOT / "data" / "children" / "meetings"
PROCESS_MEETING = CODE_ROOT / "process_meeting.py"
DESKTOP = Path("/Users/p/Desktop")
STATE_DIR = MEETING_ROOT / "state" / "bric_runs"
AGENT_OPS_MIRROR_DIR: Path | None = None
RAW_ARCHIVE_DIR = MEETING_ROOT / "state" / "raw_archive"
RAW_ARCHIVE_LEDGER = MEETING_ROOT / "state" / "raw_archive_ledger.jsonl"
VIDEO_EXTENSIONS = {".mov", ".mp4", ".m4v", ".qt"}
BRIC_ID = "meeting-bric-runtime-promoted"
STAGE_BRIC_IDS = {
    "runtime": "meeting-bric-runtime-promoted",
    "source": "meeting-bric-source-freeze",
    "compression": "meeting-bric-compression",
    "extraction": "meeting-bric-data-extraction",
    "validation": "meeting-bric-artifact-validation",
    "summary": "meeting-bric-summary-output",
}
RAW_ARCHIVE_BRIC_ID = "meeting-bric-raw-archive"
RAW_ARCHIVE_STAGE_BRIC_IDS = {
    "cleanup_check": "meeting-bric-raw-cleanup-check",
    "archive": "meeting-bric-raw-archive",
    "ledger": "meeting-bric-raw-archive-ledger",
    "delete_gate": "meeting-bric-raw-delete-gate",
}
APPROVED_RAW_ARCHIVE_CANDIDATES = {
    "/Users/p/Desktop/Screen Recording 2026-05-25 at 11.03.30\u202fAM.mov",
    "/Users/p/Desktop/Screen Recording 2026-05-25 at 3.07.06\u202fPM.mov",
    "/Users/p/Desktop/Screen Recording 2026-05-27 at 11.04.47\u202fAM.mov",
    "/Users/p/Desktop/Screen Recording 2026-05-29 at 11.08.26\u202fAM.mov",
    "/Users/p/Desktop/Screen Recording 2026-06-01 at 11.03.57\u202fAM.mov",
    "/Users/p/Desktop/Screen Recording 2026-06-02 at 11.10.04\u202fAM.mov",
    "/Users/p/Desktop/Screen Recording 2026-06-04 at 11.17.24\u202fAM.mov",
    "/Users/p/Desktop/Screen Recording 2026-06-10 at 10.55.58\u202fAM.mov",
}


def local_now() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        handle.write("\n")


def run_capture(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def tool_path(name: str) -> str | None:
    return shutil.which(name)


def require_tool(name: str) -> str:
    path = tool_path(name)
    if not path:
        raise RuntimeError(f"{name} is required but was not found on PATH")
    return path


def stat_snapshot(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "path": str(path),
        "size_bytes": stat.st_size,
        "mtime_epoch": int(stat.st_mtime),
        "mtime_ns": stat.st_mtime_ns,
        "mtime_local": datetime.fromtimestamp(stat.st_mtime).astimezone().replace(microsecond=0).isoformat(),
    }


def lsof_holders(path: Path) -> list[str]:
    if not tool_path("lsof"):
        return []
    result = run_capture(["lsof", "-n", "-P", str(path)])
    if result.returncode != 0 or not result.stdout.strip():
        return []
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if lines and lines[0].startswith("COMMAND"):
        lines = lines[1:]
    return lines


def ffprobe_json(path: Path) -> dict[str, Any]:
    ffprobe = require_tool("ffprobe")
    result = run_capture(
        [
            ffprobe,
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-print_format",
            "json",
            str(path),
        ]
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    return json.loads(result.stdout)


def summarize_probe(probe: dict[str, Any]) -> dict[str, Any]:
    fmt = probe.get("format", {})
    video = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})
    audio = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {
        "format_name": fmt.get("format_name"),
        "duration_sec": float(fmt["duration"]) if fmt.get("duration") else None,
        "size_bytes": int(fmt["size"]) if fmt.get("size") else None,
        "bit_rate": fmt.get("bit_rate"),
        "video": {
            "codec": video.get("codec_name"),
            "width": video.get("width"),
            "height": video.get("height"),
            "avg_frame_rate": video.get("avg_frame_rate"),
        },
        "audio": {
            "codec": audio.get("codec_name"),
            "sample_rate": audio.get("sample_rate"),
            "channels": audio.get("channels"),
        },
    }


def normalize_slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower()).strip("-")


def meeting_id_for(path: Path) -> str:
    stem = unicodedata.normalize("NFKC", path.stem)
    match = re.search(r"(\d{4}-\d{2}-\d{2})", stem)
    date = match.group(1) if match else datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    return f"{date}_{normalize_slug(stem)}"


def newest_desktop_video() -> Path:
    candidates: list[Path] = []
    for child in DESKTOP.iterdir():
        if child.is_file() and child.suffix.lower() in VIDEO_EXTENSIONS:
            if child.name.lower().startswith("screen recording"):
                candidates.append(child)
    if not candidates:
        for child in DESKTOP.iterdir():
            if child.is_file() and child.suffix.lower() in VIDEO_EXTENSIONS:
                candidates.append(child)
    if not candidates:
        raise RuntimeError(f"no Desktop video files found under {DESKTOP}")
    return max(candidates, key=lambda item: item.stat().st_mtime_ns)


def resolve_source(args: argparse.Namespace) -> Path:
    if args.input:
        source = Path(args.input).expanduser().resolve()
    elif args.latest_desktop:
        source = newest_desktop_video()
    else:
        raise RuntimeError("pass --input or --latest-desktop")
    if not source.exists():
        raise RuntimeError(f"source file not found: {source}")
    if source.suffix.lower() not in VIDEO_EXTENSIONS:
        raise RuntimeError(f"unsupported source extension: {source.suffix}")
    return source


def verify_stable(source: Path, wait_seconds: float, retries: int) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    for attempt in range(1, retries + 1):
        before = stat_snapshot(source)
        holders = lsof_holders(source)
        time.sleep(wait_seconds)
        after = stat_snapshot(source)
        stable_size = before["size_bytes"] == after["size_bytes"]
        stable_mtime = before["mtime_ns"] == after["mtime_ns"]
        attempt_payload = {
            "attempt": attempt,
            "before": before,
            "after": after,
            "lsof_holders": holders,
            "stable_size": stable_size,
            "stable_mtime": stable_mtime,
        }
        attempts.append(attempt_payload)
        if stable_size and stable_mtime and not holders:
            probe = ffprobe_json(source)
            return {
                "ok": True,
                "attempts": attempts,
                "stat": after,
                "ffprobe": summarize_probe(probe),
            }
        if attempt < retries:
            time.sleep(wait_seconds)
    return {
        "ok": False,
        "attempts": attempts,
        "stat": stat_snapshot(source),
        "error": "source is still changing or open by another process",
    }


def count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        return sum(1 for line in handle if line.strip())


def safe_load_json(path: Path) -> Any:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def required_artifact_paths(meeting_dir: Path) -> dict[str, Path]:
    stem = meeting_dir.name
    return {
        "manifest": meeting_dir / "manifest.json",
        "processing_status": meeting_dir / "PROCESSING_STATUS.md",
        "compressed_proxy": meeting_dir / "compressed" / f"{stem}.proxy.mp4",
        "audio_wav": meeting_dir / "audio" / f"{stem}.audio.wav",
        "frames_10s": meeting_dir / "frames_10s",
        "transcript_text": meeting_dir / "transcripts_whisper" / f"{stem}.audio.txt",
        "transcript_json": meeting_dir / "transcripts_whisper" / f"{stem}.audio.json",
        "meeting_breakdown_json": meeting_dir / "meeting_breakdown_mlx.json",
        "meeting_breakdown_jsonl": meeting_dir / "meeting_breakdown_mlx.jsonl",
        "meeting_breakdown_md": meeting_dir / "meeting_breakdown_mlx.md",
        "screenshots_index": meeting_dir / "screenshots_index_mlx.json",
    }


def collect_manifest_summary(meeting_id: str) -> dict[str, Any]:
    meeting_dir = MEETING_ROOT / "library" / meeting_id
    manifest_path = meeting_dir / "manifest.json"
    manifest = safe_load_json(manifest_path) or {}
    artifacts = manifest.get("artifacts", {})
    transcript_path = Path(artifacts.get("transcript_text") or meeting_dir / "transcripts_whisper" / f"{meeting_id}.audio.txt")
    screenshots_index = meeting_dir / "screenshots_index_mlx.json"
    screenshots = safe_load_json(screenshots_index)
    screenshot_count = len(screenshots) if isinstance(screenshots, list) else int(artifacts.get("selected_screenshots") or 0)
    transcript_chars = 0
    if transcript_path.exists():
        transcript_chars = len(transcript_path.read_text(encoding="utf-8", errors="replace"))
    required = required_artifact_paths(meeting_dir)
    return {
        "meeting_id": meeting_id,
        "meeting_dir": str(meeting_dir),
        "manifest_path": str(manifest_path),
        "status": manifest.get("status"),
        "source_preserved": manifest.get("source", {}).get("preserved_original"),
        "duration_sec": manifest.get("source", {}).get("metadata", {}).get("duration_sec"),
        "counts": {
            "frames_10s": len(list((meeting_dir / "frames_10s").glob("t_*.jpg"))),
            "breakdown_rows": count_lines(meeting_dir / "meeting_breakdown_mlx.jsonl"),
            "screenshots": screenshot_count,
            "transcript_chars": transcript_chars,
        },
        "required_artifacts": {name: {"path": str(path), "exists": path.exists()} for name, path in required.items()},
    }


def artifact_exists(path: Path) -> bool:
    if path.is_dir():
        return any(path.iterdir())
    return path.exists() and path.stat().st_size > 0


def raw_archive_stage_brics(default_status: str, **updates: str) -> list[dict[str, str]]:
    rows = [
        ("cleanup_check", "validated raw archive candidate scan"),
        ("archive", "move approved raw source into local quarantine"),
        ("ledger", "append-only raw archive ledger"),
        ("delete_gate", "permanent delete remains blocked"),
    ]
    return [
        {
            "brick_id": RAW_ARCHIVE_STAGE_BRIC_IDS[key],
            "stage": key,
            "status": updates.get(key, default_status),
            "description": description,
        }
        for key, description in rows
    ]


def cleanup_payload(mode: str) -> dict[str, Any]:
    return {
        "bric_id": RAW_ARCHIVE_BRIC_ID if mode == "archive-raw" else RAW_ARCHIVE_STAGE_BRIC_IDS["cleanup_check"],
        "mode": mode,
        "generated_at_local": local_now(),
        "status": "initializing",
        "meeting_root": str(MEETING_ROOT),
        "raw_policy": "archive-first; permanent delete blocked",
        "approved_raw_candidates": sorted(APPROVED_RAW_ARCHIVE_CANDIDATES),
        "raw_archive_dir": str(RAW_ARCHIVE_DIR),
        "raw_archive_ledger": str(RAW_ARCHIVE_LEDGER),
        "candidates": [],
        "archive_result": None,
        "stage_brics": raw_archive_stage_brics("pending"),
        "summary_path": None,
        "latest_summary_path": None,
    }


def load_meeting_manifest(meeting_id: str) -> tuple[Path, Path, dict[str, Any]]:
    meeting_dir = MEETING_ROOT / "library" / meeting_id
    manifest_path = meeting_dir / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"missing manifest for meeting id: {meeting_id}")
    return meeting_dir, manifest_path, json.loads(manifest_path.read_text(encoding="utf-8"))


def archive_candidate_for(meeting_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    meeting_id = manifest.get("meeting_id") or meeting_dir.name
    source = manifest.get("source") or {}
    source_path = Path(str(source.get("path") or "")).expanduser() if source.get("path") else None
    source_path_resolved = str(source_path.resolve()) if source_path and source_path.exists() else str(source_path) if source_path else None
    required = required_artifact_paths(meeting_dir)
    missing_required = [name for name, path in required.items() if not artifact_exists(path)]
    approved_source = source_path_resolved in APPROVED_RAW_ARCHIVE_CANDIDATES if source_path_resolved else False
    preserved_original = source.get("preserved_original") is True
    source_exists = bool(source_path and source_path.exists())
    source_size = source_path.stat().st_size if source_path and source_path.exists() else None
    compressed_proxy = required["compressed_proxy"]
    can_archive = bool(approved_source and preserved_original and source_exists and not missing_required)
    if source.get("raw_archived"):
        recommended_action = "already_archived"
    elif can_archive:
        recommended_action = "archive_raw"
    elif not approved_source:
        recommended_action = "skip_not_approved_candidate"
    else:
        recommended_action = "blocked_validation"
    return {
        "meeting_id": meeting_id,
        "meeting_dir": str(meeting_dir),
        "manifest_path": str(meeting_dir / "manifest.json"),
        "source_path": source_path_resolved,
        "source_exists": source_exists,
        "source_size_bytes": source_size,
        "source_size_mb": round(source_size / 1024 / 1024, 1) if source_size is not None else None,
        "compressed_proxy_path": str(compressed_proxy),
        "compressed_proxy_exists": compressed_proxy.exists(),
        "compressed_proxy_size_bytes": compressed_proxy.stat().st_size if compressed_proxy.exists() else None,
        "compressed_proxy_size_mb": round(compressed_proxy.stat().st_size / 1024 / 1024, 1) if compressed_proxy.exists() else None,
        "preserved_original": preserved_original,
        "raw_archived": bool(source.get("raw_archived")),
        "approved_source": approved_source,
        "missing_required_artifacts": missing_required,
        "can_archive": can_archive,
        "recommended_action": recommended_action,
    }


def cleanup_candidates(include_all: bool = False) -> list[dict[str, Any]]:
    library = MEETING_ROOT / "library"
    candidates: list[dict[str, Any]] = []
    for manifest_path in sorted(library.glob("*/manifest.json")):
        meeting_dir = manifest_path.parent
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        candidate = archive_candidate_for(meeting_dir, manifest)
        if include_all or candidate["approved_source"]:
            candidates.append(candidate)
    return candidates


def write_processing_status(meeting_dir: Path, manifest: dict[str, Any]) -> None:
    source = manifest.get("source", {})
    artifacts = manifest.get("artifacts", {})
    stages = manifest.get("stages", {})
    lines = [
        "# Processing Status",
        "",
        f"- Meeting ID: `{manifest.get('meeting_id')}`",
        f"- Status: `{manifest.get('status')}`",
        f"- Source: `{source.get('path')}`",
        f"- Original preserved: `{source.get('preserved_original')}`",
    ]
    if source.get("raw_archived"):
        archive = source.get("archive") or {}
        lines.extend(
            [
                f"- Raw archived: `{source.get('raw_archived')}`",
                f"- Original source before archive: `{archive.get('original_path')}`",
                f"- Archive path: `{archive.get('archive_path')}`",
            ]
        )
    lines.extend(["", "## Artifacts", ""])
    if artifacts:
        for key, value in sorted(artifacts.items()):
            lines.append(f"- `{key}`: `{value}`")
    else:
        lines.append("- No artifacts written yet.")
    lines.extend(["", "## Stages", ""])
    for key, value in stages.items():
        lines.append(f"- `{key}`: `{value.get('status')}`")
        reason = value.get("reason") or value.get("stderr_tail")
        if reason:
            lines.append(f"  - `{reason}`")
    (meeting_dir / "PROCESSING_STATUS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_meetings_index() -> None:
    manifests = []
    for manifest_path in sorted((MEETING_ROOT / "library").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        manifests.append(
            {
                "meeting_id": manifest.get("meeting_id"),
                "status": manifest.get("status"),
                "manifest": str(manifest_path),
                "source": manifest.get("source", {}).get("path"),
                "updated_at_utc": manifest.get("updated_at_utc"),
            }
        )
    write_json(
        MEETING_ROOT / "state" / "meetings_index.json",
        {
            "schema": "meetings.service.index.v1",
            "updated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "meetings": manifests,
        },
    )


def process_command(args: argparse.Namespace, source: Path, meeting_id: str) -> list[str]:
    cmd = [
        sys.executable,
        str(PROCESS_MEETING),
        "--root",
        str(MEETING_ROOT),
        "process",
        "--input",
        str(source),
        "--meeting-id",
        meeting_id,
        "--compression-mode",
        args.compression_mode,
    ]
    if args.force:
        cmd.append("--force")
    if args.no_mlx:
        cmd.append("--no-mlx")
    if args.no_transcribe:
        cmd.append("--no-transcribe")
    if args.diarize:
        cmd.append("--diarize")
    return cmd


def base_payload(mode: str) -> dict[str, Any]:
    return {
        "bric_id": BRIC_ID,
        "mode": mode,
        "generated_at_local": local_now(),
        "status": "initializing",
        "source": None,
        "meeting_id": None,
        "meeting_root": str(MEETING_ROOT),
        "raw_policy": "delete-raw after artifact validation",
        "source_verification": None,
        "process_command": None,
        "manifest_summary": None,
        "stage_brics": stage_brics("pending"),
        "summary_path": None,
        "latest_summary_path": None,
    }


def stage_brics(default_status: str, **updates: str) -> list[dict[str, str]]:
    rows = [
        ("runtime", "doctor/runtime availability"),
        ("source", "source freeze and stability check"),
        ("compression", "smoke and full compressed proxy"),
        ("extraction", "audio, frames, transcript, breakdown, screenshots"),
        ("validation", "required artifact validation"),
        ("summary", "canonical and mirror summary output"),
    ]
    return [
        {
            "brick_id": STAGE_BRIC_IDS[key],
            "stage": key,
            "status": updates.get(key, default_status),
            "description": description,
        }
        for key, description in rows
    ]


def doctor_payload() -> dict[str, Any]:
    payload = base_payload("doctor")
    checks = {
        "meeting_root_exists": MEETING_ROOT.exists(),
        "process_meeting_exists": PROCESS_MEETING.exists(),
        "library_exists": (MEETING_ROOT / "library").exists(),
        "state_exists": (MEETING_ROOT / "state").exists(),
        "ffprobe": tool_path("ffprobe"),
        "ffmpeg": tool_path("ffmpeg"),
        "lsof": tool_path("lsof"),
        "raw_preservation_policy": "raw deleted by process_meeting after artifact validation",
    }
    ok = all(bool(checks[key]) for key in ("meeting_root_exists", "process_meeting_exists", "ffprobe", "ffmpeg"))
    payload["status"] = "ready" if ok else "blocked"
    payload["doctor"] = checks
    payload["stage_brics"] = stage_brics("pending", runtime="done" if ok else "blocked")
    return payload


def write_outputs(summary_dir: Path, meeting_id: str | None, payload: dict[str, Any], mirror_dir: Path | None) -> None:
    safe_id = meeting_id or "no-source"
    mode = payload.get("mode")
    if mode == "run":
        output_path = summary_dir / "runs" / f"{safe_id}.json"
        latest_path = summary_dir / "latest.json"
    elif mode == "check":
        output_path = summary_dir / "checks" / f"{safe_id}.json"
        latest_path = summary_dir / "latest-check.json"
    elif mode == "cleanup-check":
        output_path = summary_dir / "raw_cleanup" / "cleanup-check.json"
        latest_path = summary_dir / "latest-cleanup-check.json"
    elif mode == "archive-raw":
        output_path = summary_dir / "raw_cleanup" / f"archive-raw-{safe_id}.json"
        latest_path = summary_dir / "latest-archive-raw.json"
    else:
        output_path = summary_dir / "checks" / "doctor.json"
        latest_path = summary_dir / "latest-doctor.json"
    payload["summary_path"] = str(output_path)
    payload["latest_summary_path"] = str(latest_path)
    if mirror_dir:
        payload["agent_ops_mirror_path"] = str(mirror_dir / latest_path.name)
    write_json(output_path, payload)
    write_json(latest_path, payload)
    if mirror_dir:
        mirror_output = mirror_dir / output_path.relative_to(summary_dir)
        mirror_latest = mirror_dir / latest_path.name
        write_json(mirror_output, payload)
        write_json(mirror_latest, payload)


def run_doctor(args: argparse.Namespace) -> int:
    summary_dir = Path(args.summary_dir).expanduser().resolve()
    mirror_dir = Path(args.agent_ops_mirror_dir).expanduser().resolve() if args.agent_ops_mirror_dir else None
    payload = doctor_payload()
    write_outputs(summary_dir, None, payload, mirror_dir)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if payload["status"] == "ready" else 1


def run_check_or_extract(args: argparse.Namespace) -> int:
    source = resolve_source(args)
    meeting_id = args.meeting_id or meeting_id_for(source)
    summary_dir = Path(args.summary_dir).expanduser().resolve()
    mirror_dir = Path(args.agent_ops_mirror_dir).expanduser().resolve() if args.agent_ops_mirror_dir else None
    payload = base_payload(args.command)
    payload["source"] = str(source)
    payload["meeting_id"] = meeting_id

    stable = verify_stable(source, args.wait_seconds, args.retries)
    payload["source_verification"] = stable
    if not stable["ok"]:
        payload["status"] = "blocked_source_not_stable"
        payload["stage_brics"] = stage_brics("pending", runtime="done", source="blocked")
        write_outputs(summary_dir, meeting_id, payload, mirror_dir)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 2

    cmd = process_command(args, source, meeting_id)
    payload["process_command"] = cmd
    if args.command == "check":
        payload["status"] = "ready"
        payload["manifest_summary"] = collect_manifest_summary(meeting_id)
        payload["stage_brics"] = stage_brics("pending", runtime="done", source="done", summary="done")
        write_outputs(summary_dir, meeting_id, payload, mirror_dir)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(f"[{BRIC_ID}] source ok: {source}", flush=True)
    print(f"[{BRIC_ID}] meeting_id: {meeting_id}", flush=True)
    print(f"[{BRIC_ID}] running process_meeting.py (raw deleted after artifact validation)", flush=True)
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    payload["process_result"] = {
        "exit_code": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }
    manifest_summary = collect_manifest_summary(meeting_id)
    payload["manifest_summary"] = manifest_summary
    artifacts = manifest_summary.get("required_artifacts", {})
    missing = [name for name, item in artifacts.items() if not item.get("exists")]
    status_ok = result.returncode == 0 and not missing
    payload["status"] = "done" if status_ok else "failed"
    payload["validation"] = {"missing_required_artifacts": missing}
    payload["stage_brics"] = stage_brics(
        "done" if status_ok else "blocked",
        runtime="done",
        source="done",
        compression="done" if not missing else "blocked",
        extraction="done" if not missing else "blocked",
        validation="done" if not missing else "blocked",
        summary="done",
    )
    write_outputs(summary_dir, meeting_id, payload, mirror_dir)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return int(result.returncode) if result.returncode != 0 else (1 if missing else 0)


def run_cleanup_check(args: argparse.Namespace) -> int:
    summary_dir = Path(args.summary_dir).expanduser().resolve()
    mirror_dir = Path(args.agent_ops_mirror_dir).expanduser().resolve() if args.agent_ops_mirror_dir else None
    payload = cleanup_payload("cleanup-check")
    candidates = cleanup_candidates(include_all=args.include_all)
    payload["candidates"] = candidates
    payload["candidate_count"] = len(candidates)
    payload["archivable_count"] = sum(1 for item in candidates if item.get("can_archive"))
    payload["total_archivable_bytes"] = sum(int(item.get("source_size_bytes") or 0) for item in candidates if item.get("can_archive"))
    payload["status"] = "ready" if candidates else "no_candidates"
    payload["stage_brics"] = raw_archive_stage_brics(
        "pending",
        cleanup_check="done",
        delete_gate="done",
    )
    write_outputs(summary_dir, None, payload, mirror_dir)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def run_archive_raw(args: argparse.Namespace) -> int:
    summary_dir = Path(args.summary_dir).expanduser().resolve()
    mirror_dir = Path(args.agent_ops_mirror_dir).expanduser().resolve() if args.agent_ops_mirror_dir else None
    meeting_dir, manifest_path, manifest = load_meeting_manifest(args.meeting_id)
    payload = cleanup_payload("archive-raw")
    payload["meeting_id"] = args.meeting_id
    candidate = archive_candidate_for(meeting_dir, manifest)
    payload["candidates"] = [candidate]

    if not candidate["can_archive"]:
        payload["status"] = "blocked_validation"
        payload["archive_result"] = {
            "status": "blocked",
            "reason": candidate["recommended_action"],
            "missing_required_artifacts": candidate["missing_required_artifacts"],
        }
        payload["stage_brics"] = raw_archive_stage_brics(
            "pending",
            cleanup_check="done",
            archive="blocked",
            ledger="blocked",
            delete_gate="done",
        )
        write_outputs(summary_dir, args.meeting_id, payload, mirror_dir)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 2

    source = Path(str(candidate["source_path"]))
    holders = lsof_holders(source)
    if holders:
        payload["status"] = "blocked_source_open"
        payload["archive_result"] = {"status": "blocked", "reason": "source is open by another process", "lsof_holders": holders}
        payload["stage_brics"] = raw_archive_stage_brics(
            "pending",
            cleanup_check="done",
            archive="blocked",
            ledger="blocked",
            delete_gate="done",
        )
        write_outputs(summary_dir, args.meeting_id, payload, mirror_dir)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 2

    archive_date = datetime.now().astimezone().strftime("%Y-%m-%d")
    archive_dir = RAW_ARCHIVE_DIR / archive_date / args.meeting_id
    archive_path = archive_dir / source.name
    if archive_path.exists():
        payload["status"] = "blocked_archive_exists"
        payload["archive_result"] = {"status": "blocked", "reason": "archive target already exists", "archive_path": str(archive_path)}
        payload["stage_brics"] = raw_archive_stage_brics(
            "pending",
            cleanup_check="done",
            archive="blocked",
            ledger="blocked",
            delete_gate="done",
        )
        write_outputs(summary_dir, args.meeting_id, payload, mirror_dir)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 2

    source_stat = source.stat()
    archive_dir.mkdir(parents=True, exist_ok=True)
    archived_at = local_now()
    shutil.move(str(source), str(archive_path))
    if source.exists() or not archive_path.exists() or archive_path.stat().st_size != source_stat.st_size:
        raise RuntimeError(f"archive move verification failed for {source} -> {archive_path}")

    archive_record = {
        "schema": "meetings.raw_archive.v1",
        "meeting_id": args.meeting_id,
        "status": "archived",
        "archived_at_local": archived_at,
        "original_path": str(source),
        "archive_path": str(archive_path),
        "source_size_bytes": source_stat.st_size,
        "source_mtime_epoch": int(source_stat.st_mtime),
        "meeting_dir": str(meeting_dir),
        "manifest": str(manifest_path),
        "artifact_validation": {
            "missing_required_artifacts": candidate["missing_required_artifacts"],
            "compressed_proxy": candidate["compressed_proxy_path"],
            "compressed_proxy_size_bytes": candidate["compressed_proxy_size_bytes"],
        },
        "permanent_delete": "blocked",
    }
    append_jsonl(RAW_ARCHIVE_LEDGER, archive_record)

    source_meta = manifest.setdefault("source", {})
    source_meta["path"] = str(archive_path)
    source_meta["raw_archived"] = True
    source_meta["raw_archived_at_local"] = archived_at
    source_meta["raw_archive_ledger"] = str(RAW_ARCHIVE_LEDGER)
    source_meta["archive"] = {
        "schema": "meetings.raw_archive.v1",
        "status": "archived",
        "original_path": str(source),
        "archive_path": str(archive_path),
        "archived_at_local": archived_at,
        "source_size_bytes": source_stat.st_size,
        "ledger": str(RAW_ARCHIVE_LEDGER),
    }
    manifest["updated_at_local"] = archived_at
    manifest.setdefault("stages", {})["raw_source_archive"] = {
        "status": "ok",
        "original_path": str(source),
        "archive_path": str(archive_path),
        "ledger": str(RAW_ARCHIVE_LEDGER),
        "archived_at_local": archived_at,
    }
    write_json(manifest_path, manifest)
    write_processing_status(meeting_dir, manifest)
    update_meetings_index()

    payload["status"] = "done"
    payload["archive_result"] = archive_record
    payload["stage_brics"] = raw_archive_stage_brics(
        "done",
        cleanup_check="done",
        archive="done",
        ledger="done",
        delete_gate="done",
    )
    write_outputs(summary_dir, args.meeting_id, payload, mirror_dir)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def run_ingest(args: argparse.Namespace) -> int:
    source = resolve_source(args)
    meeting_id = args.meeting_id or meeting_id_for(source)

    run_args = argparse.Namespace(**vars(args))
    run_args.command = "run"
    run_args.meeting_id = meeting_id
    run_status = run_check_or_extract(run_args)
    if run_status != 0:
        return run_status

    archive_args = argparse.Namespace(
        command="archive-raw",
        meeting_id=meeting_id,
        summary_dir=args.summary_dir,
        agent_ops_mirror_dir=args.agent_ops_mirror_dir,
    )
    return run_archive_raw(archive_args)


def add_shared_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--summary-dir", default=str(STATE_DIR), help="canonical bric output directory")
    parser.add_argument(
        "--agent-ops-mirror-dir",
        default=str(AGENT_OPS_MIRROR_DIR) if AGENT_OPS_MIRROR_DIR else None,
        help="optional explicit Agent Ops mirror directory for manager compatibility",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the canonical Palimpsest meeting extraction bric.")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="verify bric runtime prerequisites without a meeting source")
    add_shared_args(doctor)
    doctor.set_defaults(func=run_doctor)

    cleanup = sub.add_parser("cleanup-check", help="report validated raw originals that can be archived")
    cleanup.add_argument("--include-all", action="store_true", help="include non-approved and already-archived meetings in the report")
    add_shared_args(cleanup)
    cleanup.set_defaults(func=run_cleanup_check)

    archive = sub.add_parser("archive-raw", help="move one validated approved raw source to local quarantine")
    archive.add_argument("--meeting-id", required=True, help="meeting id whose raw source should be archived")
    add_shared_args(archive)
    archive.set_defaults(func=run_archive_raw)

    for name in ("check", "run", "ingest"):
        item = sub.add_parser(name, help=f"{name} the meeting extraction bric")
        source = item.add_mutually_exclusive_group(required=True)
        source.add_argument("--latest-desktop", action="store_true", help="use newest Desktop screen recording/video")
        source.add_argument("--input", help="explicit source video path")
        item.add_argument("--meeting-id", help="override generated meeting id")
        item.add_argument("--wait-seconds", type=float, default=3.0, help="seconds between source stability stat checks")
        item.add_argument("--retries", type=int, default=3, help="source stability retry attempts")
        item.add_argument("--force", action="store_true", help="pass --force to the extractor")
        item.add_argument("--no-mlx", action="store_true", help="pass --no-mlx to the extractor")
        item.add_argument("--no-transcribe", action="store_true", help="pass --no-transcribe to the extractor")
        item.add_argument("--diarize", action="store_true", help="append speaker-turn sidecars after transcription")
        item.add_argument(
            "--compression-mode",
            choices=("fast-h264", "fast-hevc", "small-x264"),
            default="fast-h264",
            help="extractor compression mode",
        )
        add_shared_args(item)
        item.set_defaults(func=run_ingest if name == "ingest" else run_check_or_extract)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001 - command should emit clean JSON for agents.
        payload = base_payload(getattr(args, "command", "unknown"))
        payload["status"] = "failed_before_run"
        payload["error"] = str(exc)
        print(json.dumps(payload, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
