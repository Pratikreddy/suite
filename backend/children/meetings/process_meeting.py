#!/usr/bin/env python3
"""Local meeting processor.

This service intentionally uses only Python's standard library plus tools that
already exist on the laptop. It never installs packages. Raw source recordings
are permanently unlinked only after generated artifacts pass validation.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SUITE_ROOT = Path(__file__).resolve().parents[3]
VIDEO_EXTENSIONS = {".mov", ".mp4", ".m4v", ".qt"}


def artifact_stem(meeting_dir: Path) -> str:
    """Self-describing artifact stem for a meeting: its meeting_id (timeline + name).

    Every generated file is named ``<meeting_id>.<property>.<ext>`` so a stray
    file remains identifiable out of its folder (when it was made, what it is).
    """
    return meeting_dir.name


def proxy_path_for(meeting_dir: Path) -> Path:
    return meeting_dir / "compressed" / f"{artifact_stem(meeting_dir)}.proxy.mp4"


def audio_path_for(meeting_dir: Path) -> Path:
    return meeting_dir / "audio" / f"{artifact_stem(meeting_dir)}.audio.wav"


def transcript_path_for(meeting_dir: Path, ext: str) -> Path:
    # Whisper derives transcript names from the audio stem (``<meeting_id>.audio``).
    return meeting_dir / "transcripts_whisper" / f"{artifact_stem(meeting_dir)}.audio.{ext}"
OLD_MLX_PYTHON = Path(
    os.environ.get(
        "SUITE_ZAPP_MLX_PYTHON",
        str(SUITE_ROOT / "data" / "children" / "meetings" / "legacy-zapp-mlx" / "mlx_python3_venv" / "bin" / "python"),
    )
)
MLX_WHISPER_MODEL = os.environ.get("MLX_WHISPER_MODEL", "mlx-community/whisper-base-mlx")
WHISPER_CLI_CANDIDATES = [
    "whisper",
    "/Library/Frameworks/Python.framework/Versions/3.11/bin/whisper",
    "/Users/p/Downloads/videotodataset/venv/bin/whisper",
]
WHISPER_MODEL = "base"
WHISPER_MODEL_DIR = Path("/Users/p/.cache/whisper")
TINYDIARIZE_MODEL_NAME = "ggml-small.en-tdrz.bin"
STOPWORDS = {
    "about",
    "again",
    "also",
    "because",
    "been",
    "being",
    "could",
    "from",
    "going",
    "have",
    "just",
    "like",
    "need",
    "okay",
    "only",
    "should",
    "that",
    "their",
    "there",
    "then",
    "thing",
    "things",
    "this",
    "what",
    "when",
    "where",
    "which",
    "with",
    "would",
    "yeah",
    "your",
}
IMPORTANT_TERMS = {
    "action",
    "admin",
    "agent",
    "api",
    "assessment",
    "build",
    "client",
    "code",
    "content",
    "data",
    "database",
    "decision",
    "deploy",
    "design",
    "education",
    "error",
    "example",
    "explain",
    "faculty",
    "feature",
    "field",
    "flow",
    "implementation",
    "important",
    "issue",
    "learning",
    "logic",
    "manager",
    "meeting",
    "model",
    "next",
    "pipeline",
    "problem",
    "process",
    "question",
    "requirement",
    "student",
    "system",
    "test",
    "update",
    "workflow",
}
_FRAME_GRAY_CACHE: dict[Path, bytes | None] = {}
LEGACY_ANALYSIS_MEETING_IDS = {
    "meeting_1": "2026-05-04_meeting-1-screen-recording-2026-05-04-compressed",
    "meeting_2": "2026-05-04_meeting-2-output",
}

PROXY_FILTER = (
    "scale=w='min(1440\\,iw)':h=-2:"
    "force_original_aspect_ratio=decrease:force_divisible_by=2,fps=15"
)
FRAME_FILTER = "fps=1/10,scale=w='min(1440\\,iw)':h=-2"
COMPRESSION_MODES = {
    "fast-h264": {
        "description": "Apple VideoToolbox H.264, fast local proxy, compatible MP4",
        "video_args": [
            "-c:v",
            "h264_videotoolbox",
            "-profile:v",
            "high",
            "-b:v",
            "1200k",
            "-maxrate",
            "2200k",
            "-bufsize",
            "4400k",
            "-allow_sw",
            "1",
            "-realtime",
            "0",
            "-prio_speed",
            "1",
        ],
        "audio_bitrate": "96k",
    },
    "fast-hevc": {
        "description": "Apple VideoToolbox HEVC, smaller/faster Mac-native MP4",
        "video_args": [
            "-c:v",
            "hevc_videotoolbox",
            "-profile:v",
            "main",
            "-b:v",
            "800k",
            "-maxrate",
            "1600k",
            "-bufsize",
            "3200k",
            "-tag:v",
            "hvc1",
            "-allow_sw",
            "1",
            "-realtime",
            "0",
            "-prio_speed",
            "1",
        ],
        "audio_bitrate": "96k",
    },
    "small-x264": {
        "description": "CPU libx264 CRF proxy, slower but usually smallest",
        "video_args": [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "26",
            "-pix_fmt",
            "yuv420p",
        ],
        "audio_bitrate": "96k",
    },
}


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_layout(root: Path) -> None:
    for name in ("inbox", "library", "docs", "logs", "state", "scripts"):
        (root / name).mkdir(parents=True, exist_ok=True)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True, ensure_ascii=False))
        handle.write("\n")


def append_log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"[{now_utc()}] {message}\n")


def run_capture(cmd: list[str], log_path: Path | None = None) -> subprocess.CompletedProcess[str]:
    if log_path:
        append_log(log_path, "$ " + " ".join(cmd))
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if log_path:
        if result.stdout.strip():
            append_log(log_path, result.stdout.rstrip())
        if result.stderr.strip():
            append_log(log_path, result.stderr.rstrip())
        append_log(log_path, f"exit={result.returncode}")
    return result


def run_logged(cmd: list[str], log_path: Path) -> int:
    append_log(log_path, "$ " + " ".join(cmd))
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("\n")
        handle.flush()
        proc = subprocess.run(cmd, stdout=handle, stderr=subprocess.STDOUT, text=True)
        handle.write(f"\n[{now_utc()}] exit={proc.returncode}\n")
    return proc.returncode


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"{name} is required but was not found on PATH")
    return path


def ffprobe_json(source: Path, log_path: Path | None = None) -> dict[str, Any]:
    ffprobe = require_tool("ffprobe")
    result = run_capture(
        [
            ffprobe,
            "-hide_banner",
            "-show_format",
            "-show_streams",
            "-print_format",
            "json",
            str(source),
        ],
        log_path,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {source}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def video_stream(probe: dict[str, Any]) -> dict[str, Any] | None:
    for stream in probe.get("streams", []):
        if stream.get("codec_type") == "video":
            return stream
    return None


def audio_stream(probe: dict[str, Any]) -> dict[str, Any] | None:
    for stream in probe.get("streams", []):
        if stream.get("codec_type") == "audio":
            return stream
    return None


def parse_creation_date(probe: dict[str, Any], source: Path) -> str:
    tags = probe.get("format", {}).get("tags", {})
    candidates = [
        tags.get("com.apple.quicktime.creationdate"),
        tags.get("creation_time"),
    ]
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        value = candidate.strip()
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.date().isoformat()
        except ValueError:
            match = re.search(r"(\d{4}-\d{2}-\d{2})", value)
            if match:
                return match.group(1)
    return datetime.fromtimestamp(source.stat().st_mtime).date().isoformat()


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized).strip("-").lower()
    return slug[:80] or "meeting"


def meeting_id_for(source: Path, probe: dict[str, Any]) -> str:
    return f"{parse_creation_date(probe, source)}_{slugify(source.stem)}"


def summarize_probe(probe: dict[str, Any]) -> dict[str, Any]:
    fmt = probe.get("format", {})
    v = video_stream(probe) or {}
    a = audio_stream(probe) or {}
    return {
        "format_name": fmt.get("format_name"),
        "duration_sec": float(fmt.get("duration", 0) or 0),
        "size_bytes": int(fmt.get("size", 0) or 0),
        "bit_rate": fmt.get("bit_rate"),
        "video": {
            "codec": v.get("codec_name"),
            "width": v.get("width"),
            "height": v.get("height"),
            "avg_frame_rate": v.get("avg_frame_rate"),
            "bit_rate": v.get("bit_rate"),
        },
        "audio": {
            "codec": a.get("codec_name"),
            "sample_rate": a.get("sample_rate"),
            "channels": a.get("channels"),
            "bit_rate": a.get("bit_rate"),
        },
        "tags": fmt.get("tags", {}),
    }


def discover_videos(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for base in (root, root / "inbox"):
        if not base.exists():
            continue
        for path in base.iterdir():
            if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS:
                candidates.append(path.resolve())
    return sorted(set(candidates), key=lambda p: p.stat().st_mtime, reverse=True)


def load_manifest(path: Path, source: Path, meeting_id: str, probe: dict[str, Any]) -> dict[str, Any]:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {
        "schema": "meetings.service.v1",
        "meeting_id": meeting_id,
        "service_root": str(ROOT),
        "source": {
            "path": str(source),
            "preserved_original": True,
            "metadata": summarize_probe(probe),
        },
        "artifacts": {},
        "stages": {},
        "status": "initialized",
        "created_at_utc": now_utc(),
        "updated_at_utc": now_utc(),
    }


def mark_stage(
    manifest: dict[str, Any],
    stage: str,
    status: str,
    details: dict[str, Any],
    manifest_path: Path,
) -> None:
    manifest["stages"][stage] = {
        "status": status,
        "updated_at_utc": now_utc(),
        **details,
    }
    manifest["updated_at_utc"] = now_utc()
    write_json(manifest_path, manifest)
    write_action_progress_from_manifest(manifest, stage, status, details)


STAGE_PROGRESS = {
    "ffprobe_source": 5,
    "smoke_compression": 10,
    "full_compression": 24,
    "ffprobe_proxy": 30,
    "audio_extract": 38,
    "frame_extract_10s": 50,
    "mlx_transcription": 64,
    "whisper_transcription": 72,
    "speaker_diarization": 84,
    "artifact_validation": 92,
    "raw_source_delete": 98,
}


def write_action_progress_from_manifest(
    manifest: dict[str, Any],
    stage: str,
    status: str,
    details: dict[str, Any],
) -> None:
    progress_path = os.environ.get("SUITE_ACTION_PROGRESS")
    if not progress_path:
        return
    stage_label = stage.replace("_", " ")
    if stage == "speaker_diarization":
        stage_label = "speaker turns"
    payload = {
        "schema_version": "suite-action-progress-v1",
        "action_id": os.environ.get("SUITE_ACTION_ID", ""),
        "meeting_id": manifest.get("meeting_id", ""),
        "lane": "meetings",
        "tool": "meeting_extractor",
        "stage": stage_label,
        "stage_key": stage,
        "status": status,
        "percent": STAGE_PROGRESS.get(stage),
        "updated_at": manifest.get("updated_at_utc") or now_utc(),
        "engine": details.get("engine") or details.get("speaker_engine") or details.get("model") or "",
        "model": details.get("model") or "",
        "blocked_reason": details.get("reason") or details.get("error") or "",
        "counts": {
            "turn_count": details.get("turn_count"),
            "speaker_count": len(details.get("speaker_labels") or []) if isinstance(details.get("speaker_labels"), list) else None,
        },
    }
    try:
        Path(progress_path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError:
        pass


def replace_path_prefix(value: Any, old_prefix: Path, new_prefix: Path) -> Any:
    if isinstance(value, str):
        old = str(old_prefix)
        if value == old:
            return str(new_prefix)
        if value.startswith(old + os.sep):
            return str(new_prefix / value[len(old) + 1 :])
        return value
    if isinstance(value, list):
        return [replace_path_prefix(item, old_prefix, new_prefix) for item in value]
    if isinstance(value, dict):
        return {key: replace_path_prefix(item, old_prefix, new_prefix) for key, item in value.items()}
    return value


def rewrite_manifest_paths(manifest: dict[str, Any], old_dir: Path, new_dir: Path, root: Path) -> dict[str, Any]:
    rewritten = replace_path_prefix(manifest, old_dir, new_dir)
    rewritten["service_root"] = str(root)
    rewritten["updated_at_utc"] = now_utc()
    return rewritten


def ffmpeg_base() -> str:
    return require_tool("ffmpeg")


def compression_cmd(
    source: Path,
    output: Path,
    seconds: int | None = None,
    mode: str = "fast-h264",
) -> list[str]:
    if mode not in COMPRESSION_MODES:
        raise RuntimeError(f"unknown compression mode: {mode}")
    selected = COMPRESSION_MODES[mode]
    cmd = [
        ffmpeg_base(),
        "-hide_banner",
        "-y",
        "-stats_period",
        "10",
        "-progress",
        "pipe:1",
        "-i",
        str(source),
    ]
    if seconds is not None:
        cmd.extend(["-t", str(seconds)])
    cmd.extend(
        [
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            PROXY_FILTER,
            *selected["video_args"],
            "-c:a",
            "aac",
            "-b:a",
            selected["audio_bitrate"],
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    return cmd


def extract_audio_cmd(proxy: Path, output: Path) -> list[str]:
    return [
        ffmpeg_base(),
        "-hide_banner",
        "-y",
        "-stats_period",
        "10",
        "-progress",
        "pipe:1",
        "-i",
        str(proxy),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output),
    ]


def extract_frames_cmd(proxy: Path, output_pattern: Path) -> list[str]:
    return [
        ffmpeg_base(),
        "-hide_banner",
        "-y",
        "-stats_period",
        "10",
        "-progress",
        "pipe:1",
        "-i",
        str(proxy),
        "-vf",
        FRAME_FILTER,
        "-q:v",
        "3",
        str(output_pattern),
    ]


def candidate_mlx_pythons() -> list[Path]:
    candidates = [
        os.environ.get("MLX_WHISPER_PYTHON", ""),
        str(OLD_MLX_PYTHON),
        sys.executable,
        shutil.which("python3") or "",
        "/opt/homebrew/bin/python3",
        "/usr/bin/python3",
    ]
    seen: set[str] = set()
    paths: list[Path] = []
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if path.exists() and os.access(path, os.X_OK):
            paths.append(path)
    return paths


def check_mlx(log_path: Path) -> dict[str, Any]:
    checked: list[dict[str, Any]] = []
    for python in candidate_mlx_pythons():
        result = run_capture(
            [
                str(python),
                "-c",
                "import mlx_whisper; print('mlx_whisper import ok')",
            ],
            log_path,
        )
        if result.returncode == 0:
            return {
                "available": True,
                "python": str(python),
                "model": MLX_WHISPER_MODEL,
                "message": result.stdout.strip(),
            }
        checked.append(
            {
                "python": str(python),
                "stderr_tail": result.stderr.strip()[-500:],
            }
        )
    if not checked:
        return {
            "available": False,
            "reason": "no executable Python candidates found for mlx_whisper; no install attempted",
        }
    return {
        "available": False,
        "reason": "mlx_whisper import failed in all checked Python runtimes; no install attempted",
        "checked": checked,
    }


def find_whisper_cli() -> Path | None:
    for candidate in WHISPER_CLI_CANDIDATES:
        if os.sep not in candidate:
            resolved = shutil.which(candidate)
            if resolved:
                return Path(resolved)
            continue
        path = Path(candidate)
        if path.exists() and os.access(path, os.X_OK):
            return path
    return None


def check_whisper_cli(log_path: Path) -> dict[str, Any]:
    cli = find_whisper_cli()
    if cli is None:
        return {
            "available": False,
            "reason": "existing Whisper CLI was not found; no install attempted",
        }
    result = run_capture([str(cli), "--help"], log_path)
    if result.returncode != 0:
        return {
            "available": False,
            "command": str(cli),
            "reason": "existing Whisper CLI failed health check; no install attempted",
            "stderr_tail": result.stderr.strip()[-1200:],
        }
    model_path = WHISPER_MODEL_DIR / f"{WHISPER_MODEL}.pt"
    return {
        "available": True,
        "command": str(cli),
        "model": WHISPER_MODEL,
        "model_dir": str(WHISPER_MODEL_DIR),
        "model_cached": model_path.exists(),
        "model_size_bytes": model_path.stat().st_size if model_path.exists() else 0,
    }


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z][A-Za-z0-9_'-]*", text.lower())


def keywords(text: str, limit: int = 8) -> list[str]:
    counts: dict[str, int] = {}
    for word in words(text):
        if len(word) < 4 or word in STOPWORDS:
            continue
        counts[word] = counts.get(word, 0) + 1
    return [word for word, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def interval_type(text: str) -> str:
    if not text:
        return "quiet_or_transition"
    lower = text.lower()
    if "?" in text or any(q in lower for q in ("what ", "why ", "how ", "can you", "do we", "should we")):
        return "question_or_decision"
    if any(term in lower for term in ("need to", "we should", "next", "issue", "problem", "important", "because", "action")):
        return "manager_explanation_or_action"
    return "discussion"


def seconds_to_clock(seconds: float) -> str:
    total = max(0, int(seconds))
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def decode_frame_gray(path: Path) -> bytes | None:
    path = path.resolve()
    if path in _FRAME_GRAY_CACHE:
        return _FRAME_GRAY_CACHE[path]
    if not path.exists():
        _FRAME_GRAY_CACHE[path] = None
        return None
    result = subprocess.run(
        [
            ffmpeg_base(),
            "-hide_banner",
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "scale=96:60,format=gray",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0 or not result.stdout:
        _FRAME_GRAY_CACHE[path] = None
        return None
    _FRAME_GRAY_CACHE[path] = result.stdout
    return result.stdout


def visual_diff(prev_path: Path | None, path: Path) -> float:
    if prev_path is None:
        return 0.0
    prev = decode_frame_gray(prev_path)
    current = decode_frame_gray(path)
    if not prev or not current or len(prev) != len(current):
        return 0.0
    return sum(abs(a - b) for a, b in zip(prev, current)) / len(current)


def importance_score(text: str, diff: float) -> float:
    tokens = words(text)
    important_hits = len(set(tokens) & IMPORTANT_TERMS)
    question_bonus = 2.5 if "?" in text else 0.0
    density = min(len(tokens) / 18.0, 4.0)
    return diff / 6.0 + important_hits * 1.15 + density + question_bonus


def select_screenshots(rows: list[dict[str, Any]], max_count: int = 32) -> set[int]:
    selected: set[int] = set()
    if rows:
        selected.add(0)
    for row in sorted(rows, key=lambda item: item["importance_score"], reverse=True):
        idx = int(row["interval_index"])
        if len(selected) >= max_count:
            break
        if row["importance_score"] < 2.2 and row["visual_diff_from_previous"] < 4.0:
            continue
        if any(abs(idx - existing) < 2 for existing in selected):
            continue
        selected.add(idx)
    for row in sorted(rows, key=lambda item: item["visual_diff_from_previous"], reverse=True):
        idx = int(row["interval_index"])
        if len(selected) >= max_count:
            break
        if row["visual_diff_from_previous"] < 6.0:
            break
        if any(abs(idx - existing) < 2 for existing in selected):
            continue
        selected.add(idx)
    return selected


def run_ocr(image_path: Path) -> str:
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return ""
    try:
        result = subprocess.run(
            [tesseract, str(image_path), "stdout", "--psm", "6"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    lines = [clean_text(line) for line in result.stdout.splitlines()]
    return " | ".join(line for line in lines if line)[:900]


def run_whisper_transcription(
    audio_path: Path,
    transcripts_dir: Path,
    meeting_id: str,
    log_path: Path,
    force: bool = False,
) -> dict[str, Any]:
    status = check_whisper_cli(log_path)
    if not status.get("available"):
        return status
    transcripts_dir.mkdir(parents=True, exist_ok=True)

    txt_path = transcripts_dir / f"{audio_path.stem}.txt"
    json_path = transcripts_dir / f"{audio_path.stem}.json"
    if txt_path.exists() and json_path.exists() and not force:
        return {
            **status,
            "ran": False,
            "reason": "existing transcript artifacts reused",
            "transcript_text": str(txt_path),
            "transcript_json": str(json_path),
        }

    cmd = [
        str(status["command"]),
        str(audio_path),
        "--model",
        WHISPER_MODEL,
        "--model_dir",
        str(WHISPER_MODEL_DIR),
        "--language",
        "en",
        "--output_dir",
        str(transcripts_dir),
        "--output_format",
        "all",
        "--fp16",
        "False",
        "--verbose",
        "False",
    ]
    code = run_logged(cmd, log_path)
    retried_after_cache_repair = False
    if code != 0 and whisper_cache_checksum_failed(log_path):
        repaired = quarantine_whisper_model_cache(log_path)
        if repaired.get("quarantined"):
            retried_after_cache_repair = True
            code = run_logged(cmd, log_path)
    if code != 0:
        return {
            **status,
            "available": False,
            "ran": True,
            "reason": "Whisper transcription command failed; no install attempted",
            "exit_code": code,
            "retried_after_cache_repair": retried_after_cache_repair,
            "stderr_tail": log_tail(log_path),
        }
    if not txt_path.exists() or not json_path.exists():
        return {
            **status,
            "available": False,
            "ran": True,
            "reason": "Whisper finished but expected transcript artifacts were missing",
            "transcript_text": str(txt_path),
            "transcript_json": str(json_path),
        }
    return {
        **status,
        "ran": True,
        "meeting_id": meeting_id,
        "transcript_text": str(txt_path),
        "transcript_json": str(json_path),
        "transcript_srt": str(transcripts_dir / f"{audio_path.stem}.srt"),
        "transcript_vtt": str(transcripts_dir / f"{audio_path.stem}.vtt"),
        "transcript_tsv": str(transcripts_dir / f"{audio_path.stem}.tsv"),
        "retried_after_cache_repair": retried_after_cache_repair,
    }


def run_mlx_transcription(
    audio_path: Path,
    transcripts_dir: Path,
    meeting_id: str,
    log_path: Path,
    force: bool = False,
) -> dict[str, Any]:
    status = check_mlx(log_path)
    if not status.get("available"):
        return status
    transcripts_dir.mkdir(parents=True, exist_ok=True)
    txt_path = transcripts_dir / f"{audio_path.stem}.txt"
    json_path = transcripts_dir / f"{audio_path.stem}.json"
    if txt_path.exists() and json_path.exists() and not force:
        return {
            **status,
            "ran": False,
            "reason": "existing MLX transcript artifacts reused",
            "transcript_text": str(txt_path),
            "transcript_json": str(json_path),
        }

    script = """
import json
import sys
from pathlib import Path
import mlx_whisper

audio_path, txt_path, json_path, model = sys.argv[1:5]
result = mlx_whisper.transcribe(audio_path, path_or_hf_repo=model, language="en")
text = str(result.get("text") or "").strip()
Path(txt_path).write_text(text + "\\n", encoding="utf-8")
Path(json_path).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
"""
    cmd = [
        str(status["python"]),
        "-c",
        script,
        str(audio_path),
        str(txt_path),
        str(json_path),
        str(status.get("model") or MLX_WHISPER_MODEL),
    ]
    code = run_logged(cmd, log_path)
    if code != 0:
        return {
            **status,
            "available": False,
            "ran": True,
            "reason": "MLX Whisper transcription command failed; no install attempted",
            "exit_code": code,
            "stderr_tail": log_tail(log_path),
        }
    if not txt_path.exists() or not json_path.exists():
        return {
            **status,
            "available": False,
            "ran": True,
            "reason": "MLX Whisper finished but expected transcript artifacts were missing",
            "transcript_text": str(txt_path),
            "transcript_json": str(json_path),
        }
    return {
        **status,
        "ran": True,
        "meeting_id": meeting_id,
        "transcript_engine": "mlx_whisper",
        "transcript_text": str(txt_path),
        "transcript_json": str(json_path),
    }


def log_tail(path: Path, max_bytes: int = 4000) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def whisper_cache_checksum_failed(log_path: Path) -> bool:
    tail = log_tail(log_path, 8000)
    return "SHA256 checksum" in tail and "Please retry loading the model" in tail


def quarantine_whisper_model_cache(log_path: Path) -> dict[str, Any]:
    model_path = WHISPER_MODEL_DIR / f"{WHISPER_MODEL}.pt"
    if not model_path.exists():
        return {"quarantined": False, "reason": "model cache file was already absent", "path": str(model_path)}
    target = model_path.with_name(f"{model_path.name}.corrupt-{now_utc().replace(':', '').replace('-', '')}")
    try:
        model_path.rename(target)
    except OSError as exc:
        append_log(log_path, f"failed to quarantine corrupt Whisper model cache {model_path}: {exc}")
        return {"quarantined": False, "reason": str(exc), "path": str(model_path)}
    append_log(log_path, f"quarantined corrupt Whisper model cache {model_path} -> {target}")
    return {"quarantined": True, "path": str(model_path), "quarantine_path": str(target)}


def segment_text_for_window(segments: list[dict[str, Any]], start: float, end: float) -> str:
    chunks = []
    for segment in segments:
        seg_start = float(segment.get("start", 0) or 0)
        seg_end = float(segment.get("end", 0) or 0)
        if seg_end <= start:
            continue
        if seg_start >= end:
            break
        text = clean_text(str(segment.get("text", "")))
        if not text:
            continue
        duration = max(seg_end - seg_start, 0.001)
        tokens = text.split()
        if not tokens or (seg_start >= start and seg_end <= end) or duration <= 8:
            chunks.append(text)
            continue
        selected = []
        for index, token in enumerate(tokens):
            token_time = seg_start + ((index + 0.5) / len(tokens)) * duration
            if start <= token_time < end:
                selected.append(token)
        if selected:
            chunks.append(" ".join(selected))
    return clean_text(" ".join(chunks))


def build_breakdown_artifacts(
    meeting_dir: Path,
    meeting_id: str,
    transcript_json: Path,
    frames_dir: Path,
    screenshots_dir: Path,
) -> dict[str, Any]:
    data = json.loads(transcript_json.read_text(encoding="utf-8"))
    segments = data.get("segments") or []
    duration = 0.0
    proxy = proxy_path_for(meeting_dir)
    if proxy.exists():
        duration = float(ffprobe_json(proxy).get("format", {}).get("duration", 0) or 0)
    if segments:
        duration = max(duration, max(float(segment.get("end", 0) or 0) for segment in segments))

    frames = sorted(frames_dir.glob("t_*.jpg"))
    bucket_count = max(len(frames), int((duration + 9.999) // 10))
    rows: list[dict[str, Any]] = []
    previous_frame: Path | None = None
    for index in range(bucket_count):
        start = float(index * 10)
        end = min(start + 10.0, duration) if duration else start + 10.0
        frame = frames[index] if index < len(frames) else None
        text = segment_text_for_window(segments, start, end)
        diff = visual_diff(previous_frame, frame) if frame else 0.0
        if frame:
            previous_frame = frame
        detail = text or "No clear speech detected; likely a pause, screen transition, or non-verbal review."
        rows.append(
            {
                "meeting_id": meeting_id,
                "meeting_label": meeting_id,
                "interval_index": index,
                "start_sec": round(start, 3),
                "end_sec": round(end, 3),
                "start_time": seconds_to_clock(start),
                "end_time": seconds_to_clock(end),
                "detail": detail,
                "transcript_text": text,
                "keywords": keywords(text),
                "event_type": interval_type(text),
                "visual_diff_from_previous": round(diff, 3),
                "importance_score": round(importance_score(text, diff), 3),
                "frame_path": str(frame) if frame else "",
                "screenshot": None,
                "screenshot_relative": None,
                "ocr_text": "",
            }
        )

    selected_indices = select_screenshots(rows)
    jsonl_path = meeting_dir / "meeting_breakdown_mlx.jsonl"
    json_path = meeting_dir / "meeting_breakdown_mlx.json"
    csv_path = meeting_dir / "meeting_breakdown_mlx.csv"
    md_path = meeting_dir / "meeting_breakdown_mlx.md"
    screenshots_index_path = meeting_dir / "screenshots_index_mlx.json"
    meeting_screenshots_dir = screenshots_dir / meeting_id
    meeting_screenshots_dir.mkdir(parents=True, exist_ok=True)
    for old_path in meeting_screenshots_dir.glob("*.jpg"):
        old_path.unlink()

    screenshot_index = []
    for index in sorted(selected_indices):
        if index >= len(rows):
            continue
        row = rows[index]
        source = Path(str(row.get("frame_path") or ""))
        if not source.exists():
            continue
        dest = meeting_screenshots_dir / f"{meeting_id}_{int(float(row['start_sec'])):06d}s.jpg"
        shutil.copy2(source, dest)
        relative = dest.relative_to(meeting_dir).as_posix()
        ocr_text = run_ocr(dest)
        row["screenshot"] = str(dest)
        row["screenshot_relative"] = relative
        row["ocr_text"] = ocr_text
        screenshot_index.append(
            {
                "meeting_id": meeting_id,
                "interval_index": row["interval_index"],
                "time": row["start_time"],
                "start_sec": row["start_sec"],
                "path": str(dest),
                "relative_path": relative,
                "detail": row["detail"],
                "keywords": row["keywords"],
                "ocr_text": ocr_text,
                "importance_score": row["importance_score"],
            }
        )

    write_json(
        json_path,
        {
            "schema": "meetings.breakdown.v1",
            "generated_root": str(meeting_dir),
            "generated_at_utc": now_utc(),
            "meetings": [
                {
                    "meeting": {
                        "id": meeting_id,
                        "label": meeting_id,
                        "source_video": str(proxy) if proxy.exists() else "",
                        "duration_sec": duration,
                    },
                    "segments_count": len(segments),
                    "intervals": rows,
                    "screenshots": screenshot_index,
                }
            ],
        },
    )

    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "meeting_id",
                "interval_index",
                "start_sec",
                "end_sec",
                "start_time",
                "end_time",
                "event_type",
                "detail",
                "transcript_text",
                "keywords",
                "frame_path",
                "screenshot",
                "screenshot_relative",
                "ocr_text",
                "importance_score",
                "visual_diff_from_previous",
            ],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(row[key], ensure_ascii=False) if isinstance(row.get(key), list) else row.get(key) for key in writer.fieldnames or []})

    lines = [
        "# Meeting 10-Second Breakdown",
        "",
        "Generated from local Whisper transcription and 10-second screen frame anchors.",
        "Screenshots are selected context points, not every interval.",
        "",
        f"## {meeting_id}",
        "",
        f"- Source: `{str(proxy) if proxy.exists() else ''}`",
        f"- Duration: {seconds_to_clock(duration)}",
        f"- 10-second intervals: {len(rows)}",
        f"- Selected screenshots: {len(screenshot_index)}",
        "",
        "### Selected Screenshot Moments",
        "",
    ]
    for shot in screenshot_index:
        lines.append(f"- {shot['time']} - `{shot['path']}` - {shot['detail'][:220]}")
    lines.extend(["", "### 10-Second Timeline", ""])
    for row in rows:
        shot = f" Screenshot: `{row['screenshot']}`." if row["screenshot"] else ""
        lines.append(f"- {row['start_time']} to {row['end_time']} [{row['event_type']}]: {row['detail']}{shot}")
    md_path.write_text("\n".join(lines), encoding="utf-8")

    write_json(screenshots_index_path, screenshot_index)

    return {
        "meeting_breakdown_json": str(json_path),
        "meeting_breakdown_jsonl": str(jsonl_path),
        "meeting_breakdown_csv": str(csv_path),
        "meeting_breakdown_md": str(md_path),
        "screenshots_index": str(screenshots_index_path),
        "screenshots_dir": str(screenshots_dir),
        "bucket_count": len(rows),
        "selected_screenshots": len(screenshot_index),
        "transcript_duration_sec": duration,
        "ocr_enabled": bool(shutil.which("tesseract")),
        "visual_diff_method": "ffmpeg raw grayscale frame diff",
    }


def transcribe_existing_meeting(
    root: Path,
    meeting_id: str,
    force: bool = False,
    prefer_mlx: bool = True,
) -> dict[str, Any]:
    meeting_dir = root / "library" / meeting_id
    manifest_path = meeting_dir / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.setdefault("artifacts", {})
    logs_dir = meeting_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "processing.log"
    audio_path = Path(artifacts.get("audio_wav", audio_path_for(meeting_dir)))
    frames_dir = Path(artifacts.get("frames_10s", meeting_dir / "frames_10s"))
    mlx_transcripts_dir = meeting_dir / "transcripts_mlx"
    whisper_transcripts_dir = meeting_dir / "transcripts_whisper"
    screenshots_dir = meeting_dir / "screenshots_mlx"
    if not audio_path.exists():
        raise RuntimeError(f"audio artifact not found: {audio_path}")
    if not frames_dir.exists():
        raise RuntimeError(f"frames artifact directory not found: {frames_dir}")

    result: dict[str, Any] | None = None
    transcript_stage = "whisper_transcription"
    if prefer_mlx:
        mlx_result = run_mlx_transcription(audio_path, mlx_transcripts_dir, meeting_id, log_path, force=force)
        artifacts["transcripts_mlx"] = str(mlx_transcripts_dir)
        if mlx_result.get("available"):
            result = mlx_result
            transcript_stage = "mlx_transcription"
        else:
            mark_stage(manifest, "mlx_transcription", "blocked", mlx_result, manifest_path)

    if result is None:
        result = run_whisper_transcription(audio_path, whisper_transcripts_dir, meeting_id, log_path, force=force)
        artifacts["transcripts_whisper"] = str(whisper_transcripts_dir)
    if not result.get("available"):
        manifest["status"] = "ffmpeg_complete_transcription_blocked"
        mark_stage(manifest, transcript_stage, "blocked", result, manifest_path)
        write_status_markdown(meeting_dir, manifest)
        update_index(root)
        return {"meeting_id": meeting_id, "status": manifest["status"], **result}

    transcript_json = Path(result["transcript_json"])
    transcript_text = Path(result["transcript_text"])
    artifacts["transcript_text"] = str(transcript_text)
    artifacts["transcript_json"] = str(transcript_json)
    if result.get("transcript_srt"):
        artifacts["transcript_srt"] = result["transcript_srt"]
    if result.get("transcript_vtt"):
        artifacts["transcript_vtt"] = result["transcript_vtt"]
    if result.get("transcript_tsv"):
        artifacts["transcript_tsv"] = result["transcript_tsv"]
    mark_stage(manifest, transcript_stage, "ok", result, manifest_path)

    breakdown = build_breakdown_artifacts(
        meeting_dir=meeting_dir,
        meeting_id=meeting_id,
        transcript_json=transcript_json,
        frames_dir=frames_dir,
        screenshots_dir=screenshots_dir,
    )
    artifacts.update(breakdown)
    artifacts["screenshots_mlx"] = str(screenshots_dir)
    mark_stage(manifest, "ten_second_breakdown", "ok", breakdown, manifest_path)
    mark_stage(
        manifest,
        "screenshot_selection",
        "ok",
        {
            "screenshots_index": breakdown["screenshots_index"],
            "selected_screenshots": breakdown["selected_screenshots"],
        },
        manifest_path,
    )
    manifest["status"] = "transcript_complete_whisper_fallback"
    manifest["updated_at_utc"] = now_utc()
    write_json(manifest_path, manifest)
    write_status_markdown(meeting_dir, manifest)
    update_index(root)
    return {
        "meeting_id": meeting_id,
        "status": manifest["status"],
        "manifest": str(manifest_path),
        "transcript_text": str(transcript_text),
        **breakdown,
    }


def diarize_existing_meeting(
    root: Path,
    meeting_id: str,
    model_path: Path | None = None,
    force: bool = False,
    duration_sec: int | None = None,
) -> dict[str, Any]:
    meeting_dir = root / "library" / meeting_id
    manifest_path = meeting_dir / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.setdefault("artifacts", {})
    audio_path = Path(artifacts.get("audio_wav", audio_path_for(meeting_dir)))
    transcript_json = Path(artifacts.get("transcript_json", transcript_path_for(meeting_dir, "json")))
    if not audio_path.exists():
        audio_path = audio_path_for(meeting_dir)
    if not transcript_json.exists():
        transcript_json = transcript_path_for(meeting_dir, "json")
    diarize_dir = meeting_dir / "speaker_diarization"
    speaker_json = diarize_dir / f"{meeting_id}.speaker_source.json"
    speaker_turns = diarize_dir / f"{meeting_id}.speaker_turns.jsonl"
    speaker_text = diarize_dir / f"{meeting_id}.speaker_transcript.txt"
    speaker_summary = diarize_dir / f"{meeting_id}.speaker_summary.json"
    speaker_identity_notes = diarize_dir / f"{meeting_id}.speaker_identity_notes.json"
    log_path = meeting_dir / "logs" / "speaker_diarization.log"
    default_model = root / "models" / TINYDIARIZE_MODEL_NAME
    model = model_path or Path(os.environ.get("MEETING_DIARIZE_MODEL", str(default_model))).expanduser()

    if not audio_path.exists():
        result = {"available": False, "reason": f"missing audio: {audio_path}"}
        mark_stage(manifest, "speaker_diarization", "blocked", result, manifest_path)
        write_status_markdown(meeting_dir, manifest)
        return {"meeting_id": meeting_id, "status": "blocked", **result}
    if not transcript_json.exists():
        result = {"available": False, "reason": f"missing transcript json: {transcript_json}"}
        mark_stage(manifest, "speaker_diarization", "blocked", result, manifest_path)
        write_status_markdown(meeting_dir, manifest)
        return {"meeting_id": meeting_id, "status": "blocked", **result}
    if not model.exists():
        result = {
            "available": False,
            "reason": f"missing tinydiarize model: {model}",
            "model_hint": "download ggml-small.en-tdrz.bin into data/children/meetings/models/",
            "engine": "whisper.cpp tinydiarize fallback",
            "recommended_engine": "pyannote/speaker-diarization-community-1 local, or pyannote precision-2 when API use is allowed",
        }
        mark_stage(manifest, "speaker_diarization", "blocked", result, manifest_path)
        write_status_markdown(meeting_dir, manifest)
        return {"meeting_id": meeting_id, "status": "blocked", **result}
    if speaker_turns.exists() and speaker_text.exists() and not force:
        rows = _read_speaker_turn_rows(speaker_turns)
        source_text = speaker_json.read_text(encoding="utf-8") if speaker_json.exists() else ""
        identity_notes = _speaker_identity_notes(meeting_id, rows, source_text)
        write_json(speaker_identity_notes, identity_notes)
        artifacts.update({"speaker_identity_notes_json": str(speaker_identity_notes)})
        write_json(manifest_path, manifest)
        return {
            "meeting_id": meeting_id,
            "status": "reused",
            "speaker_turns_jsonl": str(speaker_turns),
            "speaker_transcript_text": str(speaker_text),
            "speaker_identity_notes_json": str(speaker_identity_notes),
        }

    diarize_dir.mkdir(parents=True, exist_ok=True)
    output_base = diarize_dir / f"{meeting_id}.tinydiarize"
    cmd = [
        "whisper-cli",
        "-m",
        str(model),
        "-f",
        str(audio_path),
        "-tdrz",
        "-oj",
        "-ojf",
        "-of",
        str(output_base),
        "-l",
        "en",
        "-np",
    ]
    if duration_sec:
        cmd.extend(["-d", str(int(duration_sec * 1000))])
    result = run_capture(cmd, log_path)
    generated_json = Path(str(output_base) + ".json")
    if result.returncode != 0 or not generated_json.exists():
        details = {
            "available": True,
            "returncode": result.returncode,
            "stderr_tail": result.stderr[-1200:],
            "stdout_tail": result.stdout[-1200:],
            "model": str(model),
        }
        mark_stage(manifest, "speaker_diarization", "failed", details, manifest_path)
        write_status_markdown(meeting_dir, manifest)
        return {"meeting_id": meeting_id, "status": "failed", **details}
    speaker_json.write_text(generated_json.read_text(encoding="utf-8"), encoding="utf-8")

    transcript_segments = _load_transcript_segments(transcript_json)
    if duration_sec:
        transcript_segments = [segment for segment in transcript_segments if segment["start"] < duration_sec]
    diarize_segments = _load_diarize_segments(speaker_json)
    rows = _join_speaker_turns(transcript_segments, diarize_segments)
    with speaker_turns.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
    speaker_text.write_text(_speaker_transcript_text(rows), encoding="utf-8")
    identity_notes = _speaker_identity_notes(meeting_id, rows, speaker_json.read_text(encoding="utf-8"))
    write_json(speaker_identity_notes, identity_notes)
    summary = {
        "schema": "meeting.speaker_diarization.v1",
        "meeting_id": meeting_id,
        "engine": "whisper.cpp tinydiarize",
        "model": str(model),
        "recommended_engine": "pyannote/speaker-diarization-community-1 local, or pyannote precision-2 when API use is allowed",
        "source_audio": str(audio_path),
        "source_transcript_json": str(transcript_json),
        "speaker_label_policy": "provisional: tinydiarize marks speaker turns, labels alternate as Speaker 1 / Speaker 2",
        "partial_duration_sec": duration_sec,
        "turn_count": len(rows),
        "speaker_labels": sorted({row["speaker_label"] for row in rows}),
        "speaker_identity_policy": "not automatic: identity notes record cues only; no real person names are assigned by the core engine",
        "generated_at_utc": now_utc(),
    }
    write_json(speaker_summary, summary)
    artifacts.update(
        {
            "speaker_diarization_dir": str(diarize_dir),
            "speaker_source_json": str(speaker_json),
            "speaker_turns_jsonl": str(speaker_turns),
            "speaker_transcript_text": str(speaker_text),
            "speaker_summary_json": str(speaker_summary),
            "speaker_identity_notes_json": str(speaker_identity_notes),
        }
    )
    mark_stage(manifest, "speaker_diarization", "ok", summary, manifest_path)
    write_json(manifest_path, manifest)
    write_status_markdown(meeting_dir, manifest)
    return {"meeting_id": meeting_id, "status": "ok", **summary, "speaker_transcript_text": str(speaker_text)}


def _load_transcript_segments(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = data.get("segments", []) if isinstance(data, dict) else []
    out = []
    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        out.append({"start": float(segment.get("start") or 0.0), "end": float(segment.get("end") or 0.0), "text": text})
    return out


def _load_diarize_segments(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_segments = data.get("segments") or data.get("transcription") or [] if isinstance(data, dict) else []
    out = []
    for segment in raw_segments:
        text = str(segment.get("text") or "").strip()
        token_text = " ".join(str(token.get("text") or "") for token in segment.get("tokens", []) if isinstance(token, dict))
        if text:
            out.append(
                {
                    "start": _segment_time(segment, "start", "from"),
                    "end": _segment_time(segment, "end", "to"),
                    "text": text,
                    "speaker_turn": "[SPEAKER_TURN]" in text or "[_SOLM_]" in token_text,
                }
            )
    return out


def _segment_time(segment: dict[str, Any], simple_key: str, timestamp_key: str) -> float:
    if simple_key in segment:
        try:
            return float(segment.get(simple_key) or 0.0)
        except (TypeError, ValueError):
            return 0.0
    timestamps = segment.get("timestamps")
    if isinstance(timestamps, dict):
        return _parse_timestamp(str(timestamps.get(timestamp_key) or "0"))
    offsets = segment.get("offsets")
    if isinstance(offsets, dict):
        try:
            return float(offsets.get(timestamp_key) or 0) / 1000.0
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _parse_timestamp(value: str) -> float:
    numbers = [float(part) for part in re.findall(r"\d+(?:\.\d+)?", value)]
    if len(numbers) >= 3:
        return numbers[-3] * 3600 + numbers[-2] * 60 + numbers[-1]
    if len(numbers) == 2:
        return numbers[0] * 60 + numbers[1]
    return numbers[0] if numbers else 0.0


def _join_speaker_turns(transcript_segments: list[dict[str, Any]], diarize_segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    speaker = 1
    diarize_index = 0
    rows = []
    for index, segment in enumerate(transcript_segments):
        while diarize_index < len(diarize_segments) and diarize_segments[diarize_index]["end"] <= segment["start"]:
            if diarize_segments[diarize_index]["speaker_turn"]:
                speaker = 2 if speaker == 1 else 1
            diarize_index += 1
        marker = next(
            (
                item
                for item in diarize_segments[diarize_index : diarize_index + 3]
                if item["start"] < segment["end"] and item["end"] > segment["start"]
            ),
            {},
        )
        rows.append(
            {
                "schema": "meeting.speaker_turn.v1",
                "segment_index": index,
                "speaker_label": f"Speaker {speaker}",
                "start_sec": segment["start"],
                "end_sec": segment["end"],
                "text": segment["text"],
                "diarization_note": "provisional_tinydiarize_turn_join",
                "speaker_turn_marker": bool(marker.get("speaker_turn")),
            }
        )
        if marker.get("speaker_turn"):
            speaker = 2 if speaker == 1 else 1
    return rows


def _speaker_transcript_text(rows: list[dict[str, Any]]) -> str:
    lines = []
    for row in rows:
        lines.append(
            f"[{_format_sec(float(row['start_sec']))} --> {_format_sec(float(row['end_sec']))}] "
            f"{row['speaker_label']}: {row['text']}"
        )
    return "\n".join(lines) + ("\n" if lines else "")


def _read_speaker_turn_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _speaker_identity_notes(meeting_id: str, rows: list[dict[str, Any]], source_text: str = "") -> dict[str, Any]:
    speakers: dict[str, dict[str, Any]] = {}
    for row in rows:
        label = str(row.get("speaker_label") or "Speaker")
        text = str(row.get("text") or "")
        lower = text.lower()
        item = speakers.setdefault(
            label,
            {
                "label": label,
                "segment_count": 0,
                "duration_sec": 0.0,
                "text_cues": {"sudha": 0, "sir": 0},
                "evidence": [],
            },
        )
        item["segment_count"] += 1
        item["duration_sec"] += max(0.0, float(row.get("end_sec") or 0.0) - float(row.get("start_sec") or 0.0))
        for cue in ("sudha", "sir"):
            if cue in lower:
                item["text_cues"][cue] += lower.count(cue)
                if len(item["evidence"]) < 5:
                    item["evidence"].append(
                        {
                            "cue": cue,
                            "start_sec": row.get("start_sec"),
                            "end_sec": row.get("end_sec"),
                            "text": text[:240],
                        }
                    )
    for item in speakers.values():
        item["duration_sec"] = round(float(item["duration_sec"]), 3)
    return {
        "schema": "meeting.speaker_identity_notes.v1",
        "meeting_id": meeting_id,
        "generated_at_utc": now_utc(),
        "policy": "identity is not assigned automatically; this records simple text cues for later human or AI labeling",
        "speaker_count_detected": len(speakers),
        "global_text_cues_not_speaker_aligned": {
            "sudha": source_text.lower().count("sudha"),
            "sir": source_text.lower().count("sir"),
        },
        "speakers": [speakers[key] for key in sorted(speakers)],
    }


def _format_sec(value: float) -> str:
    millis = int(round(value * 1000))
    seconds, ms = divmod(millis, 1000)
    minutes, sec = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours:02d}:{minute:02d}:{sec:02d}.{ms:03d}"


def write_status_markdown(meeting_dir: Path, manifest: dict[str, Any]) -> None:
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
        "",
        "## Artifacts",
        "",
    ]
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


def validate_artifact_bundle(
    meeting_dir: Path,
    manifest: dict[str, Any],
    expected_frame_count: int | None = None,
) -> dict[str, Any]:
    artifacts = manifest.get("artifacts") or {}
    proxy = Path(artifacts.get("compressed_proxy", proxy_path_for(meeting_dir)))
    audio = Path(artifacts.get("audio_wav", audio_path_for(meeting_dir)))
    frames_dir = Path(artifacts.get("frames_10s", meeting_dir / "frames_10s"))

    if not (meeting_dir / "manifest.json").exists():
        raise RuntimeError(f"missing manifest: {meeting_dir / 'manifest.json'}")
    if not proxy.exists() or proxy.stat().st_size <= 0:
        raise RuntimeError(f"missing compressed proxy: {proxy}")
    if not audio.exists() or audio.stat().st_size <= 0:
        raise RuntimeError(f"missing audio WAV: {audio}")
    if not frames_dir.exists():
        raise RuntimeError(f"missing frames directory: {frames_dir}")

    proxy_probe = ffprobe_json(proxy)
    frame_count = len(list(frames_dir.glob("t_*.jpg")))
    if expected_frame_count is not None and frame_count != expected_frame_count:
        raise RuntimeError(f"expected {expected_frame_count} frames, found {frame_count}")
    if expected_frame_count is None:
        duration = float(proxy_probe.get("format", {}).get("duration", 0) or 0)
        expected_min = max(1, int(duration // 10))
        if frame_count < expected_min:
            raise RuntimeError(f"expected at least {expected_min} frames, found {frame_count}")

    return {
        "validated_at_utc": now_utc(),
        "meeting_dir": str(meeting_dir),
        "compressed_proxy": str(proxy),
        "compressed_proxy_size_bytes": proxy.stat().st_size,
        "audio_wav": str(audio),
        "audio_wav_size_bytes": audio.stat().st_size,
        "frames_dir": str(frames_dir),
        "frame_count": frame_count,
        "proxy_metadata": summarize_probe(proxy_probe),
    }


def delete_raw_source_after_validation(
    root: Path,
    source: Path,
    manifest: dict[str, Any],
    meeting_dir: Path,
    manifest_path: Path,
    log_path: Path,
    validation: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    source = source.expanduser().resolve()
    ledger_path = root / "state" / "raw_deletion_ledger.jsonl"
    record: dict[str, Any] = {
        "schema": "meetings.raw_deletion.v1",
        "meeting_id": manifest.get("meeting_id"),
        "source_path": str(source),
        "meeting_dir": str(meeting_dir),
        "manifest": str(manifest_path),
        "reason": reason,
        "requested_at_utc": now_utc(),
        "artifact_validation": validation,
        "source_metadata": manifest.get("source", {}).get("metadata"),
        "status": "pending",
    }

    if not source.exists():
        record["status"] = "already_absent"
        record["deleted_at_utc"] = now_utc()
        append_jsonl(ledger_path, record)
        mark_stage(
            manifest,
            "raw_source_delete",
            "already_absent",
            {"path": str(source), "ledger": str(ledger_path)},
            manifest_path,
        )
        return record

    source_stat = source.stat()
    record["source_size_bytes"] = source_stat.st_size
    record["source_hardlink_count_before_unlink"] = source_stat.st_nlink
    record["source_inode"] = source_stat.st_ino
    record["source_mtime"] = datetime.fromtimestamp(source_stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    append_log(log_path, f"permanently unlinking raw source after validation: {source}")
    source.unlink()
    if source.exists():
        record["status"] = "failed_still_exists"
        append_jsonl(ledger_path, record)
        mark_stage(
            manifest,
            "raw_source_delete",
            "failed",
            {"path": str(source), "ledger": str(ledger_path), "reason": "source still exists after unlink"},
            manifest_path,
        )
        raise RuntimeError(f"raw source still exists after unlink: {source}")

    record["status"] = "deleted"
    record["deleted_at_utc"] = now_utc()
    record["verified_absent"] = True
    append_jsonl(ledger_path, record)
    manifest.setdefault("source", {})["raw_deleted"] = True
    manifest["source"]["raw_deleted_at_utc"] = record["deleted_at_utc"]
    manifest["source"]["raw_deletion_ledger"] = str(ledger_path)
    mark_stage(
        manifest,
        "raw_source_delete",
        "ok",
        {"path": str(source), "ledger": str(ledger_path), "deleted_at_utc": record["deleted_at_utc"]},
        manifest_path,
    )
    return record


def update_index(root: Path) -> None:
    manifests = []
    for manifest_path in sorted((root / "library").glob("*/manifest.json")):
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
        root / "state" / "meetings_index.json",
        {"schema": "meetings.service.index.v1", "updated_at_utc": now_utc(), "meetings": manifests},
    )


def directory_size_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size
    return total


def write_transcript_text(transcript_json: Path, transcript_text: Path) -> None:
    data = json.loads(transcript_json.read_text(encoding="utf-8"))
    text = clean_text(str(data.get("text") or " ".join(str(seg.get("text", "")) for seg in data.get("segments", []))))
    transcript_text.parent.mkdir(parents=True, exist_ok=True)
    transcript_text.write_text(text + "\n", encoding="utf-8")


def smoke_copy_cmd(source: Path, output: Path) -> list[str]:
    return [
        ffmpeg_base(),
        "-hide_banner",
        "-y",
        "-i",
        str(source),
        "-t",
        "60",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output),
    ]


def validate_complete_meeting(
    meeting_dir: Path,
    expected_rows: int | None = None,
    expected_screenshots: int | None = None,
) -> dict[str, Any]:
    manifest_path = meeting_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    base_validation = validate_artifact_bundle(meeting_dir, manifest)
    artifacts = manifest.get("artifacts") or {}
    transcript_json = Path(artifacts.get("transcript_json") or artifacts.get("transcript_mlx_json", ""))
    transcript_text = Path(artifacts.get("transcript_text") or artifacts.get("transcript_mlx_text", ""))
    breakdown_jsonl = Path(artifacts.get("meeting_breakdown_jsonl", meeting_dir / "meeting_breakdown_mlx.jsonl"))
    breakdown_csv = Path(artifacts.get("meeting_breakdown_csv", meeting_dir / "meeting_breakdown_mlx.csv"))
    breakdown_md = Path(artifacts.get("meeting_breakdown_md", meeting_dir / "meeting_breakdown_mlx.md"))
    screenshots_index = Path(artifacts.get("screenshots_index", meeting_dir / "screenshots_index_mlx.json"))

    for required in (transcript_json, transcript_text, breakdown_jsonl, breakdown_csv, breakdown_md, screenshots_index):
        if not required.exists() or required.stat().st_size <= 0:
            raise RuntimeError(f"missing required meeting artifact: {required}")

    row_count = sum(1 for _ in breakdown_jsonl.open(encoding="utf-8"))
    if expected_rows is not None and row_count != expected_rows:
        raise RuntimeError(f"{meeting_dir.name}: expected {expected_rows} rows, found {row_count}")

    screenshots = json.loads(screenshots_index.read_text(encoding="utf-8"))
    if expected_screenshots is not None and len(screenshots) != expected_screenshots:
        raise RuntimeError(f"{meeting_dir.name}: expected {expected_screenshots} screenshots, found {len(screenshots)}")
    missing_screenshots = [shot.get("path") for shot in screenshots if not Path(str(shot.get("path", ""))).exists()]
    if missing_screenshots:
        raise RuntimeError(f"{meeting_dir.name}: missing screenshot files: {missing_screenshots[:3]}")

    return {
        **base_validation,
        "row_count": row_count,
        "selected_screenshots": len(screenshots),
        "missing_screenshots": len(missing_screenshots),
        "transcript_json": str(transcript_json),
        "transcript_text": str(transcript_text),
        "breakdown_jsonl": str(breakdown_jsonl),
        "breakdown_csv": str(breakdown_csv),
        "breakdown_md": str(breakdown_md),
        "screenshots_index": str(screenshots_index),
    }


def import_legacy_analysis(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    legacy_dir = Path(args.legacy_dir).expanduser().resolve()
    source_dir = Path(args.source_dir).expanduser().resolve()
    ensure_layout(root)
    if not legacy_dir.exists():
        raise RuntimeError(f"legacy analysis directory not found: {legacy_dir}")
    legacy_manifest_path = legacy_dir / "manifest_mlx.json"
    if not legacy_manifest_path.exists():
        raise RuntimeError(f"legacy manifest not found: {legacy_manifest_path}")

    legacy_manifest = json.loads(legacy_manifest_path.read_text(encoding="utf-8"))
    imported = []
    for meeting in legacy_manifest.get("meetings", []):
        old_id = meeting["id"]
        meeting_id = LEGACY_ANALYSIS_MEETING_IDS.get(old_id, f"legacy-{slugify(old_id)}")
        source_basename = Path(meeting["source_video"]).name
        source = source_dir / source_basename
        if not source.exists():
            source = Path(meeting["source_video"]).expanduser()
        if not source.exists():
            raise RuntimeError(f"legacy source video not found for {old_id}: {source}")

        target_dir = root / "library" / meeting_id
        staging_dir = root / "library" / f".staging_{meeting_id}"
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        if target_dir.exists():
            if not args.force:
                raise RuntimeError(f"target exists; use --force to replace: {target_dir}")
            shutil.rmtree(target_dir)

        compressed_dir = staging_dir / "compressed"
        audio_dir = staging_dir / "audio"
        frames_dir = staging_dir / "frames_10s"
        transcripts_mlx_dir = staging_dir / "transcripts_mlx"
        transcripts_whisper_dir = staging_dir / "transcripts_whisper"
        screenshots_dir = staging_dir / "screenshots_mlx"
        logs_dir = staging_dir / "logs"
        for directory in (compressed_dir, audio_dir, frames_dir, transcripts_mlx_dir, transcripts_whisper_dir, screenshots_dir, logs_dir):
            directory.mkdir(parents=True, exist_ok=True)

        log_path = logs_dir / "processing.log"
        source_probe = ffprobe_json(source, log_path)
        proxy_path = compressed_dir / f"{meeting_id}.proxy.mp4"
        smoke_path = compressed_dir / "smoke_60s.mp4"
        audio_path = audio_dir / f"{meeting_id}.audio.wav"
        transcript_mlx_json = transcripts_mlx_dir / f"{meeting_id}.json"
        transcript_mlx_text = transcripts_mlx_dir / f"{meeting_id}.txt"
        transcript_json = transcripts_whisper_dir / f"{meeting_id}.audio.json"
        transcript_text = transcripts_whisper_dir / f"{meeting_id}.audio.txt"

        append_log(log_path, f"importing legacy analysis {old_id} from {legacy_dir}")
        shutil.copy2(source, proxy_path)
        smoke_code = run_logged(smoke_copy_cmd(source, smoke_path), log_path)
        if smoke_code != 0:
            raise RuntimeError(f"failed to write smoke proxy for {meeting_id}")
        shutil.copy2(legacy_dir / "audio" / f"{old_id}.wav", audio_path)
        shutil.copytree(legacy_dir / "frames_10s" / old_id, frames_dir, dirs_exist_ok=True)
        shutil.copy2(legacy_dir / "transcripts_mlx" / f"{old_id}.json", transcript_mlx_json)
        shutil.copy2(transcript_mlx_json, transcript_json)
        write_transcript_text(transcript_mlx_json, transcript_mlx_text)
        shutil.copy2(transcript_mlx_text, transcript_text)

        proxy_probe = ffprobe_json(proxy_path, log_path)
        manifest = {
            "schema": "meetings.service.v1",
            "meeting_id": meeting_id,
            "legacy_id": old_id,
            "service_root": str(root),
            "source": {
                "path": str(source),
                "preserved_original": False,
                "metadata": summarize_probe(source_probe),
                "raw_delete_policy": "delete_after_artifact_validation",
                "legacy_analysis_dir": str(legacy_dir),
            },
            "artifacts": {
                "compressed_proxy": str(proxy_path),
                "smoke_proxy": str(smoke_path),
                "audio_wav": str(audio_path),
                "frames_10s": str(frames_dir),
                "transcripts_mlx": str(transcripts_mlx_dir),
                "transcript_mlx_json": str(transcript_mlx_json),
                "transcript_mlx_text": str(transcript_mlx_text),
                "transcripts_whisper": str(transcripts_whisper_dir),
                "transcript_json": str(transcript_json),
                "transcript_text": str(transcript_text),
                "screenshots_mlx": str(screenshots_dir),
            },
            "stages": {},
            "status": "legacy_import_running",
            "created_at_utc": now_utc(),
            "updated_at_utc": now_utc(),
        }
        manifest_path = staging_dir / "manifest.json"
        write_json(manifest_path, manifest)
        mark_stage(manifest, "legacy_import", "ok", {"legacy_id": old_id, "legacy_dir": str(legacy_dir)}, manifest_path)
        mark_stage(manifest, "ffprobe_source", "ok", {"summary": summarize_probe(source_probe)}, manifest_path)
        mark_stage(manifest, "full_compression", "imported_existing_proxy", {"path": str(proxy_path)}, manifest_path)
        mark_stage(manifest, "smoke_compression", "ok", {"path": str(smoke_path), "method": "ffmpeg copy first 60 seconds"}, manifest_path)
        mark_stage(manifest, "ffprobe_proxy", "ok", {"summary": summarize_probe(proxy_probe)}, manifest_path)
        mark_stage(manifest, "audio_extract", "imported_existing", {"path": str(audio_path)}, manifest_path)
        mark_stage(manifest, "frame_extract_10s", "imported_existing", {"directory": str(frames_dir), "frame_count": len(list(frames_dir.glob('t_*.jpg')))}, manifest_path)
        mark_stage(manifest, "mlx_transcription", "imported_existing", {"transcript_json": str(transcript_mlx_json), "language": json.loads(transcript_mlx_json.read_text(encoding="utf-8")).get("language")}, manifest_path)

        breakdown = build_breakdown_artifacts(
            meeting_dir=staging_dir,
            meeting_id=meeting_id,
            transcript_json=transcript_mlx_json,
            frames_dir=frames_dir,
            screenshots_dir=screenshots_dir,
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("artifacts", {}).update(breakdown)
        write_json(manifest_path, manifest)
        mark_stage(manifest, "ten_second_breakdown", "ok", breakdown, manifest_path)
        mark_stage(manifest, "screenshot_selection", "ok", {"screenshots_index": breakdown["screenshots_index"], "selected_screenshots": breakdown["selected_screenshots"]}, manifest_path)

        validation = validate_complete_meeting(
            staging_dir,
            expected_rows=int(meeting["intervals"]),
            expected_screenshots=int(meeting["selected_screenshots"]),
        )
        mark_stage(manifest, "artifact_validation", "ok", validation, manifest_path)
        staging_dir.rename(target_dir)
        manifest_path = target_dir / "manifest.json"
        manifest = rewrite_manifest_paths(json.loads(manifest_path.read_text(encoding="utf-8")), staging_dir, target_dir, root)
        manifest["status"] = "legacy_import_complete"
        write_json(manifest_path, manifest)
        breakdown = build_breakdown_artifacts(
            meeting_dir=target_dir,
            meeting_id=meeting_id,
            transcript_json=Path(manifest["artifacts"]["transcript_mlx_json"]),
            frames_dir=Path(manifest["artifacts"]["frames_10s"]),
            screenshots_dir=Path(manifest["artifacts"]["screenshots_mlx"]),
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("artifacts", {}).update(breakdown)
        write_json(manifest_path, manifest)
        mark_stage(manifest, "ten_second_breakdown", "ok", breakdown, manifest_path)
        mark_stage(manifest, "screenshot_selection", "ok", {"screenshots_index": breakdown["screenshots_index"], "selected_screenshots": breakdown["selected_screenshots"]}, manifest_path)
        validation = validate_complete_meeting(
            target_dir,
            expected_rows=int(meeting["intervals"]),
            expected_screenshots=int(meeting["selected_screenshots"]),
        )
        mark_stage(manifest, "artifact_validation", "ok", validation, manifest_path)
        delete_raw_source_after_validation(
            root=root,
            source=source,
            manifest=manifest,
            meeting_dir=target_dir,
            manifest_path=manifest_path,
            log_path=target_dir / "logs" / "processing.log",
            validation=validation,
            reason="legacy two-meeting analysis imported into Palimpsest and validated",
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["status"] = "legacy_import_complete_raw_deleted"
        write_json(manifest_path, manifest)
        write_status_markdown(target_dir, manifest)
        imported.append({"legacy_id": old_id, "meeting_id": meeting_id, "manifest": str(manifest_path), "raw_source_deleted": not source.exists()})

    update_index(root)
    print(json.dumps({"imported": imported, "count": len(imported)}, indent=2, ensure_ascii=False))
    return 0


def delete_invalid_stub(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    source = Path(args.path).expanduser().resolve()
    ensure_layout(root)
    if not source.exists():
        print(json.dumps({"path": str(source), "status": "already_absent"}, indent=2))
        return 0
    probe = ffprobe_json(source)
    summary = summarize_probe(probe)
    duration = float(summary.get("duration_sec") or 0)
    size = int(summary.get("size_bytes") or source.stat().st_size)
    if duration > args.max_duration_sec or size > args.max_size_bytes:
        raise RuntimeError(f"refusing to delete non-stub video: duration={duration} size={size} path={source}")
    record = {
        "schema": "meetings.raw_deletion.v1",
        "meeting_id": f"invalid-stub-{slugify(source.stem)}",
        "source_path": str(source),
        "reason": args.reason,
        "requested_at_utc": now_utc(),
        "source_metadata": summary,
        "source_size_bytes": source.stat().st_size,
        "source_inode": source.stat().st_ino,
        "source_hardlink_count_before_unlink": source.stat().st_nlink,
        "status": "pending",
    }
    source.unlink()
    record["status"] = "deleted"
    record["deleted_at_utc"] = now_utc()
    record["verified_absent"] = not source.exists()
    append_jsonl(root / "state" / "raw_deletion_ledger.jsonl", record)
    print(json.dumps(record, indent=2, ensure_ascii=False))
    return 0


def cleanup_legacy_dir(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    target = Path(args.path).expanduser().resolve()
    ensure_layout(root)
    ledger_path = root / "state" / "cleanup_ledger.jsonl"
    if not target.exists():
        record = {"schema": "meetings.cleanup.v1", "path": str(target), "status": "already_absent", "reason": args.reason, "recorded_at_utc": now_utc()}
        append_jsonl(ledger_path, record)
        print(json.dumps(record, indent=2))
        return 0

    media_files = [item for item in target.rglob("*") if item.is_file() and item.suffix.lower() in VIDEO_EXTENSIONS | {".wav", ".jpg", ".jpeg"}]
    if media_files and not args.allow_media:
        raise RuntimeError(f"refusing to remove {target}; contains {len(media_files)} media files")
    record = {
        "schema": "meetings.cleanup.v1",
        "path": str(target),
        "reason": args.reason,
        "requested_at_utc": now_utc(),
        "size_bytes": directory_size_bytes(target),
        "file_count": sum(1 for item in target.rglob("*") if item.is_file()),
        "media_file_count": len(media_files),
        "status": "pending",
    }
    shutil.rmtree(target)
    record["status"] = "removed"
    record["removed_at_utc"] = now_utc()
    record["verified_absent"] = not target.exists()
    append_jsonl(ledger_path, record)
    print(json.dumps(record, indent=2, ensure_ascii=False))
    return 0


def validate_library(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    expected = {
        "2026-05-04_meeting-1-screen-recording-2026-05-04-compressed": (133, 32),
        "2026-05-04_meeting-2-output": (156, 32),
        "2026-05-12_screen-recording-2026-05-12-at-2-33-09-pm": (287, 32),
    }
    results = []
    for meeting_id, (rows, screenshots) in expected.items():
        validation = validate_complete_meeting(root / "library" / meeting_id, expected_rows=rows, expected_screenshots=screenshots)
        results.append({"meeting_id": meeting_id, "status": "ok", **validation})
    print(json.dumps({"status": "ok", "meetings": results}, indent=2, ensure_ascii=False))
    return 0


def process_meeting(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    ensure_layout(root)

    source = Path(args.input).expanduser().resolve()
    if not source.exists():
        raise RuntimeError(f"source file not found: {source}")
    if source.suffix.lower() not in VIDEO_EXTENSIONS:
        raise RuntimeError(f"unsupported source extension: {source.suffix}")

    probe = ffprobe_json(source)
    meeting_id = args.meeting_id or meeting_id_for(source, probe)
    meeting_dir = root / "library" / meeting_id
    compressed_dir = meeting_dir / "compressed"
    audio_dir = meeting_dir / "audio"
    frames_dir = meeting_dir / "frames_10s"
    transcripts_dir = meeting_dir / "transcripts_mlx"
    screenshots_dir = meeting_dir / "screenshots_mlx"
    logs_dir = meeting_dir / "logs"
    for directory in (compressed_dir, audio_dir, frames_dir, transcripts_dir, screenshots_dir, logs_dir):
        directory.mkdir(parents=True, exist_ok=True)

    log_path = logs_dir / "processing.log"
    manifest_path = meeting_dir / "manifest.json"
    manifest = load_manifest(manifest_path, source, meeting_id, probe)
    append_log(log_path, f"start meeting_id={meeting_id}")
    manifest["status"] = "running"
    mark_stage(manifest, "ffprobe_source", "ok", {"summary": summarize_probe(probe)}, manifest_path)

    smoke_path = compressed_dir / "smoke_60s.mp4"
    if smoke_path.exists() and not args.force:
        mark_stage(manifest, "smoke_compression", "skipped_existing", {"path": str(smoke_path)}, manifest_path)
    else:
        code = run_logged(compression_cmd(source, smoke_path, seconds=60, mode=args.compression_mode), log_path)
        if code != 0:
            manifest["status"] = "failed"
            mark_stage(
                manifest,
                "smoke_compression",
                "failed",
                {
                    "path": str(smoke_path),
                    "compression_mode": args.compression_mode,
                    "mode_description": COMPRESSION_MODES[args.compression_mode]["description"],
                },
                manifest_path,
            )
            write_status_markdown(meeting_dir, manifest)
            update_index(root)
            return code
        mark_stage(
            manifest,
            "smoke_compression",
            "ok",
            {
                "path": str(smoke_path),
                "compression_mode": args.compression_mode,
                "mode_description": COMPRESSION_MODES[args.compression_mode]["description"],
            },
            manifest_path,
        )

    proxy_path = proxy_path_for(meeting_dir)
    if proxy_path.exists() and not args.force:
        mark_stage(manifest, "full_compression", "skipped_existing", {"path": str(proxy_path)}, manifest_path)
    else:
        code = run_logged(compression_cmd(source, proxy_path, mode=args.compression_mode), log_path)
        if code != 0:
            manifest["status"] = "failed"
            mark_stage(
                manifest,
                "full_compression",
                "failed",
                {
                    "path": str(proxy_path),
                    "compression_mode": args.compression_mode,
                    "mode_description": COMPRESSION_MODES[args.compression_mode]["description"],
                },
                manifest_path,
            )
            write_status_markdown(meeting_dir, manifest)
            update_index(root)
            return code
        mark_stage(
            manifest,
            "full_compression",
            "ok",
            {
                "path": str(proxy_path),
                "compression_mode": args.compression_mode,
                "mode_description": COMPRESSION_MODES[args.compression_mode]["description"],
            },
            manifest_path,
        )

    proxy_probe = ffprobe_json(proxy_path, log_path)
    proxy_summary = summarize_probe(proxy_probe)
    manifest["artifacts"]["compressed_proxy"] = str(proxy_path)
    manifest["artifacts"]["smoke_proxy"] = str(smoke_path)
    mark_stage(manifest, "ffprobe_proxy", "ok", {"summary": proxy_summary}, manifest_path)

    audio_path = audio_path_for(meeting_dir)
    if audio_path.exists() and not args.force:
        mark_stage(manifest, "audio_extract", "skipped_existing", {"path": str(audio_path)}, manifest_path)
    else:
        code = run_logged(extract_audio_cmd(proxy_path, audio_path), log_path)
        if code != 0:
            manifest["status"] = "failed"
            mark_stage(manifest, "audio_extract", "failed", {"path": str(audio_path)}, manifest_path)
            write_status_markdown(meeting_dir, manifest)
            update_index(root)
            return code
        mark_stage(manifest, "audio_extract", "ok", {"path": str(audio_path)}, manifest_path)
    manifest["artifacts"]["audio_wav"] = str(audio_path)

    frame_pattern = frames_dir / "t_%05d.jpg"
    existing_frames = list(frames_dir.glob("t_*.jpg"))
    if existing_frames and not args.force:
        mark_stage(
            manifest,
            "frame_extract_10s",
            "skipped_existing",
            {"directory": str(frames_dir), "frame_count": len(existing_frames)},
            manifest_path,
        )
    else:
        code = run_logged(extract_frames_cmd(proxy_path, frame_pattern), log_path)
        frames = list(frames_dir.glob("t_*.jpg"))
        if code != 0:
            manifest["status"] = "failed"
            mark_stage(
                manifest,
                "frame_extract_10s",
                "failed",
                {"directory": str(frames_dir), "frame_count": len(frames)},
                manifest_path,
            )
            write_status_markdown(meeting_dir, manifest)
            update_index(root)
            return code
        mark_stage(
            manifest,
            "frame_extract_10s",
            "ok",
            {"directory": str(frames_dir), "frame_count": len(frames)},
            manifest_path,
        )
    manifest["artifacts"]["frames_10s"] = str(frames_dir)
    manifest["artifacts"]["transcripts_mlx"] = str(transcripts_dir)
    manifest["artifacts"]["screenshots_mlx"] = str(screenshots_dir)

    if args.no_mlx:
        mlx_status = {
            "available": False,
            "reason": "MLX stage disabled by --no-mlx",
        }
    else:
        mlx_status = check_mlx(log_path)

    if mlx_status.get("available"):
        manifest["status"] = "ffmpeg_complete_mlx_ready"
        mark_stage(
            manifest,
            "mlx_transcription",
            "ready_not_run",
            {
                **mlx_status,
                "note": "MLX health passed, but this runner only performs the no-install ffmpeg service stages.",
            },
            manifest_path,
        )
    else:
        manifest["status"] = "ffmpeg_complete_mlx_blocked"
        mark_stage(manifest, "mlx_transcription", "blocked", mlx_status, manifest_path)

    if not args.no_transcribe:
        transcribe_existing_meeting(root, meeting_id, force=args.force, prefer_mlx=not args.no_mlx)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if getattr(args, "diarize", False):
        diarize_existing_meeting(root, meeting_id, force=args.force)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    validation = validate_artifact_bundle(meeting_dir, manifest)
    mark_stage(manifest, "artifact_validation", "ok", validation, manifest_path)
    if args.keep_raw:
        mark_stage(
            manifest,
            "raw_source_delete",
            "skipped",
            {"path": str(source), "reason": "--keep-raw was provided"},
            manifest_path,
        )
    else:
        delete_raw_source_after_validation(
            root=root,
            source=source,
            manifest=manifest,
            meeting_dir=meeting_dir,
            manifest_path=manifest_path,
            log_path=log_path,
            validation=validation,
            reason="successful extractor run completed artifact validation",
        )

    write_status_markdown(meeting_dir, manifest)
    update_index(root)
    append_log(log_path, f"done status={manifest['status']}")
    print(json.dumps({"meeting_id": meeting_id, "manifest": str(manifest_path), "status": manifest["status"]}, indent=2))
    return 0


def migrate_legacy(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    ensure_layout(root)
    legacy_dir = Path(args.legacy_dir).expanduser().resolve()
    raw_source = Path(args.raw_source).expanduser().resolve()
    if not legacy_dir.exists():
        raise RuntimeError(f"legacy directory not found: {legacy_dir}")

    legacy_manifest_path = legacy_dir / "manifest.json"
    if not legacy_manifest_path.exists():
        raise RuntimeError(f"legacy manifest not found: {legacy_manifest_path}")
    legacy_manifest = json.loads(legacy_manifest_path.read_text(encoding="utf-8"))
    meeting_id = args.meeting_id or legacy_manifest.get("meeting_id") or legacy_dir.name
    target_dir = root / "library" / meeting_id
    staging_dir = root / "library" / f".staging_{meeting_id}"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    if target_dir.exists():
        if not args.force:
            raise RuntimeError(f"target already exists; use --force to replace: {target_dir}")
        shutil.rmtree(target_dir)

    shutil.copytree(legacy_dir, staging_dir)
    manifest_path = staging_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest = rewrite_manifest_paths(manifest, legacy_dir, staging_dir, root)
    manifest.setdefault("source", {})["path"] = str(raw_source)
    manifest["source"]["raw_delete_policy"] = "delete_after_artifact_validation"
    write_json(manifest_path, manifest)

    validation = validate_artifact_bundle(staging_dir, manifest, expected_frame_count=args.expected_frames)
    mark_stage(manifest, "artifact_validation", "ok", validation, manifest_path)
    staging_dir.rename(target_dir)
    manifest_path = target_dir / "manifest.json"
    manifest = rewrite_manifest_paths(manifest, staging_dir, target_dir, root)
    write_json(manifest_path, manifest)

    log_path = target_dir / "logs" / "processing.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    append_log(log_path, f"migrated legacy artifact bundle from {legacy_dir} to {target_dir}")
    validation = validate_artifact_bundle(target_dir, manifest, expected_frame_count=args.expected_frames)
    mark_stage(manifest, "artifact_validation", "ok", validation, manifest_path)
    delete_raw_source_after_validation(
        root=root,
        source=raw_source,
        manifest=manifest,
        meeting_dir=target_dir,
        manifest_path=manifest_path,
        log_path=log_path,
        validation=validation,
        reason="legacy artifact bundle migrated to Palimpsest and validated",
    )
    write_status_markdown(target_dir, manifest)
    if args.remove_legacy_dir:
        shutil.rmtree(legacy_dir)
        mark_stage(
            manifest,
            "legacy_artifact_cleanup",
            "ok",
            {"legacy_dir": str(legacy_dir), "removed_at_utc": now_utc()},
            manifest_path,
        )
        write_status_markdown(target_dir, manifest)
    update_index(root)
    print(
        json.dumps(
            {
                "meeting_id": meeting_id,
                "manifest": str(manifest_path),
                "target_dir": str(target_dir),
                "raw_source_deleted": not raw_source.exists(),
                "legacy_dir_removed": not legacy_dir.exists(),
            },
            indent=2,
        )
    )
    return 0


def scan(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    ensure_layout(root)
    rows = []
    for path in discover_videos(root):
        try:
            probe = ffprobe_json(path)
            rows.append(
                {
                    "path": str(path),
                    "meeting_id": meeting_id_for(path, probe),
                    "metadata": summarize_probe(probe),
                }
            )
        except Exception as exc:  # noqa: BLE001 - scanner should report all candidates.
            rows.append({"path": str(path), "error": str(exc)})
    print(json.dumps({"root": str(root), "videos": rows}, indent=2, ensure_ascii=False))
    return 0


def transcribe_command(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    ensure_layout(root)
    result = transcribe_existing_meeting(root, args.meeting_id, force=args.force, prefer_mlx=not args.no_mlx)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def diarize_command(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    ensure_layout(root)
    result = diarize_existing_meeting(
        root,
        args.meeting_id,
        model_path=Path(args.model_path).expanduser() if args.model_path else None,
        force=args.force,
        duration_sec=args.duration_sec,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("status") in {"ok", "reused"} else 1


def pipeline(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    ensure_layout(root)
    candidates = discover_videos(root)
    if args.limit is not None:
        candidates = candidates[: args.limit]
    results = []
    exit_code = 0
    for source in candidates:
        item_args = argparse.Namespace(
            root=str(root),
            input=str(source),
            meeting_id=None,
            force=args.force,
            no_mlx=args.no_mlx,
            no_transcribe=args.no_transcribe,
            diarize=args.diarize,
            keep_raw=args.keep_raw,
            compression_mode=args.compression_mode,
        )
        try:
            code = process_meeting(item_args)
            results.append({"source": str(source), "exit_code": code})
            if code != 0:
                exit_code = code
        except Exception as exc:  # noqa: BLE001 - batch mode should report all failures.
            results.append({"source": str(source), "exit_code": 1, "error": str(exc)})
            exit_code = 1
    print(json.dumps({"root": str(root), "processed": results, "count": len(results)}, indent=2, ensure_ascii=False))
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process local meeting screen recordings.")
    parser.add_argument("--root", default=str(ROOT), help="meetings service root")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="list candidate meeting videos")
    scan_parser.set_defaults(func=scan)

    process_parser = sub.add_parser("process", help="process one meeting recording")
    process_parser.add_argument("--input", required=True, help="source video path")
    process_parser.add_argument("--meeting-id", default=None, help="override generated meeting id")
    process_parser.add_argument("--force", action="store_true", help="overwrite generated artifacts")
    process_parser.add_argument("--no-mlx", action="store_true", help="skip MLX health check")
    process_parser.add_argument("--no-transcribe", action="store_true", help="skip existing Whisper CLI transcription fallback")
    process_parser.add_argument("--diarize", action="store_true", help="append speaker-turn sidecars after transcription")
    process_parser.add_argument("--keep-raw", action="store_true", help="keep raw input after artifact validation")
    process_parser.add_argument(
        "--compression-mode",
        choices=sorted(COMPRESSION_MODES),
        default="fast-h264",
        help="compression strategy; default is Apple hardware H.264",
    )
    process_parser.set_defaults(func=process_meeting)

    migrate_parser = sub.add_parser("migrate-legacy", help="move a completed legacy run into this service root")
    migrate_parser.add_argument("--legacy-dir", required=True, help="completed legacy meeting directory")
    migrate_parser.add_argument("--raw-source", required=True, help="raw source video to delete after validation")
    migrate_parser.add_argument("--meeting-id", default=None, help="override meeting id")
    migrate_parser.add_argument("--expected-frames", type=int, default=None, help="exact frame count required before delete")
    migrate_parser.add_argument("--force", action="store_true", help="replace existing target meeting directory")
    migrate_parser.add_argument(
        "--remove-legacy-dir",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="remove the legacy generated artifact directory after Palimpsest validation",
    )
    migrate_parser.set_defaults(func=migrate_legacy)

    import_parser = sub.add_parser("import-legacy-analysis", help="import the old two-meeting analysis bundle")
    import_parser.add_argument("--legacy-dir", required=True, help="legacy meeting_analysis_2026-05-05 directory")
    import_parser.add_argument("--source-dir", required=True, help="directory containing the old source MP4 files")
    import_parser.add_argument("--force", action="store_true", help="replace existing imported meeting directories")
    import_parser.set_defaults(func=import_legacy_analysis)

    stub_parser = sub.add_parser("delete-invalid-stub", help="delete a tiny invalid screen-recording stub with a deletion ledger")
    stub_parser.add_argument("--path", required=True, help="stub video path")
    stub_parser.add_argument("--max-duration-sec", type=float, default=1.0, help="maximum allowed duration for stub deletion")
    stub_parser.add_argument("--max-size-bytes", type=int, default=5_000_000, help="maximum allowed size for stub deletion")
    stub_parser.add_argument("--reason", default="invalid 0.05s screen-recording stub after meeting cleanup", help="deletion reason")
    stub_parser.set_defaults(func=delete_invalid_stub)

    cleanup_parser = sub.add_parser("cleanup-legacy-dir", help="remove a validated legacy generated directory with a cleanup ledger")
    cleanup_parser.add_argument("--path", required=True, help="legacy directory to remove")
    cleanup_parser.add_argument("--reason", required=True, help="cleanup reason")
    cleanup_parser.add_argument("--allow-media", action="store_true", help="allow removal of generated media files in the legacy directory")
    cleanup_parser.set_defaults(func=cleanup_legacy_dir)

    validate_parser = sub.add_parser("validate-library", help="validate the finalized three-meeting Palimpsest library")
    validate_parser.set_defaults(func=validate_library)

    transcribe_parser = sub.add_parser("transcribe", help="transcribe an existing processed meeting")
    transcribe_parser.add_argument("--meeting-id", required=True, help="meeting id under library/")
    transcribe_parser.add_argument("--force", action="store_true", help="rerun transcription and rebuild derived artifacts")
    transcribe_parser.add_argument("--no-mlx", action="store_true", help="skip local MLX Whisper and use CLI Whisper fallback")
    transcribe_parser.set_defaults(func=transcribe_command)

    diarize_parser = sub.add_parser("diarize", help="append speaker-turn sidecars for an existing meeting")
    diarize_parser.add_argument("--meeting-id", required=True, help="meeting id under library/")
    diarize_parser.add_argument("--model-path", default=None, help="tinydiarize ggml model path")
    diarize_parser.add_argument("--duration-sec", type=int, default=None, help="process only the first N seconds for smoke checks")
    diarize_parser.add_argument("--force", action="store_true", help="overwrite existing speaker sidecars")
    diarize_parser.set_defaults(func=diarize_command)

    pipeline_parser = sub.add_parser(
        "pipeline",
        aliases=["process-new"],
        help="scan root/inbox and process every discovered meeting recording",
    )
    pipeline_parser.add_argument("--limit", type=int, default=None, help="process at most this many newest videos")
    pipeline_parser.add_argument("--force", action="store_true", help="overwrite generated artifacts")
    pipeline_parser.add_argument("--no-mlx", action="store_true", help="skip MLX health check")
    pipeline_parser.add_argument("--no-transcribe", action="store_true", help="skip existing Whisper CLI transcription fallback")
    pipeline_parser.add_argument("--diarize", action="store_true", help="append speaker-turn sidecars after transcription")
    pipeline_parser.add_argument("--keep-raw", action="store_true", help="keep raw inputs after artifact validation")
    pipeline_parser.add_argument(
        "--compression-mode",
        choices=sorted(COMPRESSION_MODES),
        default="fast-h264",
        help="compression strategy; default is Apple hardware H.264",
    )
    pipeline_parser.set_defaults(func=pipeline)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001 - command line tool should report cleanly.
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
