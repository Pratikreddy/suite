#!/usr/bin/env python3
"""Migrate legacy ``source_proxy.*`` artifact names to the self-describing
``<meeting_id>.<property>.<ext>`` convention.

For every meeting under ``<root>/library/<meeting_id>/`` this renames:

    compressed/source_proxy.mp4          -> compressed/<meeting_id>.proxy.mp4
    audio/source_proxy.wav               -> audio/<meeting_id>.audio.wav
    transcripts_whisper/source_proxy.*   -> transcripts_whisper/<meeting_id>.audio.*

and rewrites every ``source_proxy`` path stored inside that meeting's
``manifest.json`` so downstream readers (RAG, UI) follow automatically.

Default is a dry run. Pass ``--apply`` to perform the changes. Idempotent:
already-migrated meetings are skipped.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def plan_for_meeting(meeting_dir: Path) -> list[tuple[Path, Path]]:
    stem = meeting_dir.name
    moves: list[tuple[Path, Path]] = []

    proxy = meeting_dir / "compressed" / "source_proxy.mp4"
    if proxy.exists():
        moves.append((proxy, proxy.with_name(f"{stem}.proxy.mp4")))

    audio = meeting_dir / "audio" / "source_proxy.wav"
    if audio.exists():
        moves.append((audio, audio.with_name(f"{stem}.audio.wav")))

    tdir = meeting_dir / "transcripts_whisper"
    if tdir.is_dir():
        for t in sorted(tdir.glob("source_proxy.*")):
            moves.append((t, t.with_name(f"{stem}.audio{t.suffix}")))

    return moves


def rewrite_manifest(meeting_dir: Path, apply: bool) -> int:
    manifest_path = meeting_dir / "manifest.json"
    if not manifest_path.exists():
        return 0
    text = manifest_path.read_text(encoding="utf-8")
    if "source_proxy" not in text:
        return 0
    stem = meeting_dir.name
    new_text = (
        text.replace("transcripts_whisper/source_proxy.", f"transcripts_whisper/{stem}.audio.")
        .replace("compressed/source_proxy.mp4", f"compressed/{stem}.proxy.mp4")
        .replace("audio/source_proxy.wav", f"audio/{stem}.audio.wav")
    )
    # Validate it still parses as JSON before writing.
    json.loads(new_text)
    if apply:
        manifest_path.write_text(new_text, encoding="utf-8")
    return text.count("source_proxy")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="meeting-extractor root")
    ap.add_argument("--apply", action="store_true", help="perform changes (default: dry run)")
    args = ap.parse_args()

    library = Path(args.root).expanduser().resolve() / "library"
    if not library.is_dir():
        raise SystemExit(f"library not found: {library}")

    total_files = 0
    total_manifest_refs = 0
    for meeting_dir in sorted(p for p in library.iterdir() if p.is_dir() and not p.name.startswith(".")):
        moves = plan_for_meeting(meeting_dir)
        manifest_refs = rewrite_manifest(meeting_dir, args.apply)
        if not moves and not manifest_refs:
            continue
        print(f"\n{meeting_dir.name}")
        for src, dst in moves:
            if dst.exists() and src != dst:
                print(f"  SKIP (target exists): {src.name} -> {dst.name}")
                continue
            print(f"  {'mv' if args.apply else 'would mv'}: {src.relative_to(meeting_dir)} -> {dst.relative_to(meeting_dir)}")
            if args.apply:
                src.rename(dst)
            total_files += 1
        if manifest_refs:
            print(f"  manifest: {'rewrote' if args.apply else 'would rewrite'} {manifest_refs} source_proxy ref(s)")
            total_manifest_refs += manifest_refs

    mode = "APPLIED" if args.apply else "DRY RUN (use --apply to perform)"
    print(f"\n{mode}: {total_files} file(s), {total_manifest_refs} manifest ref(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
