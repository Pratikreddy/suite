"""Read-only inventory of the complete local tweet-referenced repository corpus."""

from __future__ import annotations

import configparser
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


_SCP_REMOTE = re.compile(r"^(?:[^@\s]+@)?(?P<host>[A-Za-z0-9.-]+):(?P<path>[^\s]+)$")


def _git_directory(marker: Path, root: Path) -> Path:
    if marker.is_dir():
        return marker.resolve()
    text = marker.read_text(encoding="utf-8", errors="strict").strip()
    if not text.startswith("gitdir:"):
        raise ValueError(".git file does not contain gitdir")
    resolved = (marker.parent / text.split(":", 1)[1].strip()).resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("gitdir escapes the corpus root")
    return resolved


def _remote(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    scp = _SCP_REMOTE.fullmatch(raw)
    if scp and "://" not in raw:
        return f"{scp.group('host').lower()}/{scp.group('path').removesuffix('.git').strip('/')}"
    parsed = urlsplit(raw)
    if parsed.scheme in {"http", "https", "ssh", "git"} and parsed.hostname:
        host = parsed.hostname.lower()
        if parsed.port:
            host = f"{host}:{parsed.port}"
        path = parsed.path.removesuffix(".git").strip("/")
        return urlunsplit((parsed.scheme.lower(), host, f"/{path}", "", ""))
    return "local-or-redacted"


def _head(git_dir: Path) -> tuple[str, str]:
    head = (git_dir / "HEAD").read_text(encoding="utf-8", errors="strict").strip()
    if head.startswith("ref: "):
        ref = head[5:].strip()
        ref_path = git_dir / ref
        commit = ref_path.read_text(encoding="ascii", errors="strict").strip() if ref_path.is_file() else ""
        if not commit and (git_dir / "packed-refs").is_file():
            for line in (git_dir / "packed-refs").read_text(encoding="ascii", errors="ignore").splitlines():
                if line and not line.startswith(("#", "^")):
                    value, _, name = line.partition(" ")
                    if name == ref:
                        commit = value
                        break
        return ref, commit if re.fullmatch(r"[0-9a-f]{40,64}", commit) else ""
    return "detached", head if re.fullmatch(r"[0-9a-f]{40,64}", head) else ""


def discover_git_markers(root: Path) -> list[Path]:
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError("repository corpus root is missing")
    result = subprocess.run(
        ["/usr/bin/find", str(root), "-name", ".git", "-prune", "-print"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError("repository corpus discovery failed")
    return sorted({Path(line).resolve() for line in result.stdout.splitlines() if line.strip()})


def scan_repository_corpus(
    root: Path, *, markers: list[Path] | None = None
) -> dict[str, object]:
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError("repository corpus root is missing")
    markers = discover_git_markers(root) if markers is None else sorted(set(markers))
    entries: list[dict[str, object]] = []
    errors: list[dict[str, str]] = []
    for marker in markers:
        relative = marker.parent.relative_to(root).as_posix()
        try:
            git_dir = _git_directory(marker, root)
            parser = configparser.RawConfigParser()
            config_path = git_dir / "config"
            if not config_path.is_file():
                raise ValueError("git config is missing")
            with config_path.open("r", encoding="utf-8", errors="strict") as handle:
                parser.read_file(handle)
            remotes = []
            for section in parser.sections():
                if section.startswith('remote "') and parser.has_option(section, "url"):
                    remotes.append((section[8:-1], _remote(parser.get(section, "url"))))
            remotes.sort(key=lambda item: (item[0] != "origin", item[0], item[1]))
            head_ref, commit = _head(git_dir)
            canonical = remotes[0][1].lower() if remotes and remotes[0][1] else relative.lower()
            entries.append(
                {
                    "relative_path": relative,
                    "owner": relative.split("/", 1)[0],
                    "repository": relative.rsplit("/", 1)[-1],
                    "canonical_remote": remotes[0][1] if remotes else "",
                    "remote_count": len(remotes),
                    "head_ref": head_ref,
                    "head_commit": commit,
                    "canonical_key": canonical,
                }
            )
        except (OSError, UnicodeError, ValueError, configparser.Error) as exc:
            errors.append({"relative_path": relative, "error": str(exc)})
    entries.sort(key=lambda row: str(row["relative_path"]))
    duplicate_map: dict[str, list[str]] = {}
    for entry in entries:
        duplicate_map.setdefault(str(entry["canonical_key"]), []).append(str(entry["relative_path"]))
    duplicates = [
        {"canonical_key": key, "relative_paths": sorted(paths)}
        for key, paths in sorted(duplicate_map.items())
        if len(paths) > 1
    ]
    digest = hashlib.sha256(
        json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "schema_version": "suite-repository-corpus-inventory-v1",
        "root_label": "twitter-x-repos-all",
        "repository_count": len(entries),
        "owner_count": len({str(row["owner"]) for row in entries}),
        "error_count": len(errors),
        "duplicate_remote_count": len(duplicates),
        "manifest_sha256": digest,
        "repositories": entries,
        "duplicate_remotes": duplicates,
        "errors": errors,
    }
