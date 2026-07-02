#!/usr/bin/env python3
"""The only sanctioned way to write to Suite's canonical Agent Ops ledgers.

Every other file this script owns is chmod 444 (read-only) on disk. Writing
to them directly -- Edit tool, `cat >>`, vim, anything that is not this
script -- throws a real OS PermissionError, not a polite convention. This
script is the sole path in: it unlocks the target, appends one attributed
entry, and relocks it, every time, even if the write raises.

Why this exists: canonical Agent Ops docs were repeatedly edited directly by
agents (Claude and Codex both, across many sessions), which is how they
accumulated cross-project noise and inconsistent formatting with no single
point of accountability. Pratik asked for this specific enforcement
explicitly, more than once.

Usage:
    python3 agent_ops_write.py --lock
        Apply read-only protection to all target files. Run once after setup
        or after any manual/legacy write to re-lock a file left writable.

    python3 agent_ops_write.py --key research-md --agent "Claude" --content "..."
        Append an attributed, timestamped entry to research.md, then relock it.

Keys: agentops-md, research-md, mistakes-md, insultbench-md, edit-log
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent

TARGETS = {
    "agentops-md": ROOT / "AGENT_OPS.md",
    "research-md": ROOT / "research.md",
    "mistakes-md": ROOT / "MISTAKES.md",
    "insultbench-md": ROOT / "insultbench.md",
    "edit-log": ROOT / "canonical-edits" / "suite-edit-log.jsonl",
}

READ_ONLY = 0o444
WRITABLE = 0o644


def lock_all() -> int:
    locked = []
    for key, path in TARGETS.items():
        if not path.exists():
            print(f"skip (missing): {key} -> {path}", file=sys.stderr)
            continue
        path.chmod(READ_ONLY)
        locked.append(key)
    print(f"locked {len(locked)} canonical file(s): {', '.join(locked)}")
    return 0


def _append_locked(target: Path, body: str) -> None:
    try:
        target.chmod(WRITABLE)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(body)
    finally:
        target.chmod(READ_ONLY)


def write_entry(key: str, agent: str, content: str) -> int:
    if key not in TARGETS:
        print(f"unknown key {key!r}; valid keys: {', '.join(sorted(TARGETS))}", file=sys.stderr)
        return 2
    target = TARGETS[key]
    if not target.exists():
        print(f"target does not exist: {target}", file=sys.stderr)
        return 2

    ts = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
    if target.suffix == ".md":
        body = f"\n## {ts} | {agent}\n\n{content.rstrip()}\n"
    else:
        body = content.rstrip() + "\n"

    _append_locked(target, body)
    written = [f"{key} ({len(body)} bytes)"]

    # Canonical-hub model: agents interact with ONE writer, and every entry lands
    # both in the main Agent Ops file and in its data-type file. The main file is
    # the single chronological stream; the type files are the per-lane views.
    main = TARGETS["agentops-md"]
    if key != "agentops-md" and main.exists():
        main_body = f"\n## {ts} | {agent} | lane:{key}\n\n{content.rstrip()}\n"
        _append_locked(main, main_body)
        written.append(f"agentops-md mirror ({len(main_body)} bytes)")

    print(f"written: {' + '.join(written)} by {agent!r}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lock", action="store_true", help="Read-only-protect all target files and exit")
    parser.add_argument("--key", choices=sorted(TARGETS), help="Which canonical file to append to")
    parser.add_argument("--agent", help="Who is writing, e.g. 'Claude' or 'Codex manager'")
    parser.add_argument("--content", help="Entry body to append")
    args = parser.parse_args(argv)

    if args.lock:
        return lock_all()

    if not args.key or not args.agent or args.content is None:
        parser.error("--key, --agent, and --content are all required unless using --lock")

    return write_entry(args.key, args.agent, args.content)


if __name__ == "__main__":
    raise SystemExit(main())
