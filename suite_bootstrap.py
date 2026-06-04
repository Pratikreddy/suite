#!/usr/bin/env python3
"""Suite v1 install/bootstrap helpers.

This keeps v1 layout creation separate from v0 archived evidence. A fresh Suite
checkout should create root folders deterministically, while Agent Ops manager
files are created lazily only when a canonical write targets them.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
INSTALL_DIRS = (
    "agent-ops",
    "documentation",
    "sysdocs",
    "sysdocs/documentation",
    "logs",
    "runtime",
)
AGENT_OPS_FILES = {
    "agentops_md": Path("agent-ops/AGENT_OPS.md"),
    "research_md": Path("agent-ops/research.md"),
    "mistakes_md": Path("agent-ops/MISTAKES.md"),
    "insultbench_md": Path("agent-ops/insultbench.md"),
    "start_md": Path("agent-ops/start.md"),
    "canonical_log": Path("agent-ops/canonical-edits/suite-edit-log.jsonl"),
    "agent_timestamps": Path("agent-ops/generated/agent-timestamps.jsonl"),
    "talk_to_agent": Path("agent-ops/proof/talk-to-agent.jsonl"),
    "talk_to_chrome": Path("agent-ops/proof/talk-to-chrome.jsonl"),
}
SECRET_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def ensure_install_layout(root: Path = ROOT) -> dict[str, Any]:
    """Create install-time directories only.

    This intentionally does not create Agent Ops content files. Those are
    created by canonical_agent_ops_write() on first write.
    """

    created: list[str] = []
    existing: list[str] = []
    for relative in INSTALL_DIRS:
        path = root / relative
        if path.exists():
            existing.append(relative)
            continue
        path.mkdir(parents=True, exist_ok=True)
        created.append(relative)
    return {
        "schema_version": "suite-install-layout-v1",
        "root": str(root),
        "created_dirs": created,
        "existing_dirs": existing,
        "agent_ops_files_lazy": True,
        "agent_ops_file_keys": sorted(AGENT_OPS_FILES),
    }


def agent_ops_file_status(root: Path = ROOT) -> dict[str, Any]:
    ensure_install_layout(root)
    files = []
    for key, relative in sorted(AGENT_OPS_FILES.items()):
        path = root / relative
        files.append(
            {
                "key": key,
                "path": relative.as_posix(),
                "exists": path.exists(),
                "size_bytes": path.stat().st_size if path.exists() else 0,
            }
        )
    return {
        "schema_version": "suite-agent-ops-files-v1",
        "root": "agent-ops",
        "creation_mode": "lazy_on_canonical_write",
        "files": files,
    }


def canonical_agent_ops_write(
    key: str,
    content: str,
    *,
    root: Path = ROOT,
    append: bool = False,
    source: str = "canonical_editor",
) -> dict[str, Any]:
    """Write an Agent Ops file through the v1 canonical boundary."""

    ensure_install_layout(root)
    if key not in AGENT_OPS_FILES:
        raise ValueError(f"unknown Agent Ops file key: {key}")
    if _contains_secret_like_value(content):
        raise ValueError("secret-like value rejected")
    path = root / AGENT_OPS_FILES[key]
    path.parent.mkdir(parents=True, exist_ok=True)
    existed_before = path.exists()
    if append:
        existing = path.read_text(encoding="utf-8") if existed_before else _default_agent_ops_content(key)
        next_content = existing.rstrip() + "\n\n" + content.strip() + "\n"
    else:
        next_content = content
    path.write_text(next_content, encoding="utf-8")
    return {
        "schema_version": "suite-canonical-agent-ops-write-v1",
        "key": key,
        "path": AGENT_OPS_FILES[key].as_posix(),
        "created": not existed_before,
        "append": append,
        "source": source,
        "written_at": datetime.now(UTC).isoformat(),
    }


def _default_agent_ops_content(key: str) -> str:
    title = {
        "agentops_md": "Agent Ops",
        "research_md": "Agent Ops Research",
        "mistakes_md": "Agent Ops Mistakes",
        "insultbench_md": "Agent Ops Insultbench",
        "start_md": "Agent Ops Start",
    }.get(key, key.replace("_", " ").title())
    return f"# {title}\n\nGenerated lazily by Suite v1 canonical editor.\n"


def _contains_secret_like_value(text: str) -> bool:
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


def main() -> None:
    parser = argparse.ArgumentParser(description="Suite v1 bootstrap helper")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ensure")
    sub.add_parser("agent-ops-status")
    write = sub.add_parser("agent-ops-write")
    write.add_argument("--key", required=True, choices=sorted(AGENT_OPS_FILES))
    write.add_argument("--content", required=True)
    write.add_argument("--append", action="store_true")
    args = parser.parse_args()

    if args.command == "ensure":
        payload = ensure_install_layout()
    elif args.command == "agent-ops-status":
        payload = agent_ops_file_status()
    else:
        payload = canonical_agent_ops_write(args.key, args.content, append=args.append)
    print(json.dumps(payload, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
