"""Atomic, reproducible Agent Ops consumption builds."""

from __future__ import annotations

import fcntl
import os
import shutil
import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .models import (
    GENERATOR_VERSION,
    AgentOpsEntry,
    AgentOpsValidationError,
    BuildResult,
    OutputSpec,
    canonical_json,
    sha256_text,
    snapshot_hash,
)
from .path_safety import (
    DEFAULT_BUILD_ROOT,
    confined_path,
    secure_makedirs,
    secure_write_new,
    validate_build_root,
    validate_tree_has_no_symlinks,
)
from .render import render_context, render_json, render_markdown


DEFAULT_OUTPUTS = (
    OutputSpec("markdown", "AGENT_OPS.md"),
    OutputSpec("json", "agent-ops.json"),
    OutputSpec("context", "context/agent-context.md"),
)
RESERVED_OUTPUTS = frozenset({"manifest.json", "current.json", ".build.lock"})


def _normalized_specs(specs: Sequence[OutputSpec]) -> tuple[OutputSpec, ...]:
    if not specs:
        raise AgentOpsValidationError("at least one output is required")
    normalized = tuple(sorted(specs, key=lambda item: (item.relative_path.casefold(), item.kind)))
    seen: set[str] = set()
    for spec in normalized:
        key = spec.relative_path.casefold()
        if key in seen:
            raise AgentOpsValidationError(f"duplicate output path: {spec.relative_path}")
        if key in RESERVED_OUTPUTS:
            raise AgentOpsValidationError(f"reserved output path: {spec.relative_path}")
        seen.add(key)
    return normalized


def _release_id(snapshot_hash_value: str, specs: Sequence[OutputSpec]) -> str:
    seed = canonical_json(
        {
            "generator_version": GENERATOR_VERSION,
            "snapshot_hash": snapshot_hash_value,
            "outputs": [
                {"kind": spec.kind, "relative_path": spec.relative_path}
                for spec in specs
            ],
        }
    )
    return f"release-{sha256_text(seed)[:32]}"


def _render_outputs(
    entries: Sequence[AgentOpsEntry],
    specs: Sequence[OutputSpec],
    *,
    release_id: str,
    snapshot_hash_value: str,
    statuses: Sequence[str],
    privacy_levels: Sequence[str],
) -> dict[str, bytes]:
    rendered: dict[str, bytes] = {}
    for spec in specs:
        if spec.kind == "markdown":
            content = render_markdown(
                entries,
                release_id=release_id,
                snapshot_hash_value=snapshot_hash_value,
            )
        elif spec.kind == "json":
            content = render_json(
                entries,
                release_id=release_id,
                snapshot_hash_value=snapshot_hash_value,
                statuses=statuses,
                privacy_levels=privacy_levels,
            )
        elif spec.kind == "context":
            content = render_context(
                entries,
                release_id=release_id,
                snapshot_hash_value=snapshot_hash_value,
            )
        else:  # OutputSpec already guards this.
            raise AgentOpsValidationError(f"unsupported output kind: {spec.kind}")
        rendered[spec.relative_path] = content
    return rendered


def _output_rows(specs: Sequence[OutputSpec], rendered: dict[str, bytes]) -> tuple[dict[str, Any], ...]:
    kinds = {spec.relative_path: spec.kind for spec in specs}
    return tuple(
        {
            "kind": kinds[path],
            "relative_path": path,
            "bytes": len(content),
            "sha256": sha256_text(content.decode("utf-8")),
        }
        for path, content in sorted(rendered.items())
    )


def _manifest_bytes(
    *,
    release_id: str,
    snapshot_hash_value: str,
    entries: Sequence[AgentOpsEntry],
    statuses: Sequence[str],
    privacy_levels: Sequence[str],
    outputs: Sequence[dict[str, Any]],
) -> bytes:
    payload = {
        "schema_version": "agentops-build-manifest-v1",
        "generator_version": GENERATOR_VERSION,
        "release_id": release_id,
        "snapshot_hash": snapshot_hash_value,
        "durable_source": "postgresql.agentops",
        "generated_files_are_source": False,
        "row_count": len(entries),
        "agentops_ids": [entry.agentops_id for entry in entries],
        "filters": {
            "statuses": sorted(set(statuses)),
            "privacy_levels": sorted(set(privacy_levels)),
        },
        "outputs": list(outputs),
    }
    return canonical_json(payload, pretty=True).encode("utf-8")


def _atomic_current_pointer(root: Path, pointer: bytes) -> None:
    temporary = root / f".current-{os.getpid()}-{uuid.uuid4().hex}.tmp"
    secure_write_new(root, temporary.name, pointer, mode=0o444)
    os.replace(temporary, root / "current.json")
    directory_fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _expected_release_valid(release: Path, manifest: bytes) -> bool:
    validate_tree_has_no_symlinks(release)
    manifest_path = release / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return False
    if manifest_path.read_bytes() != manifest:
        return False
    try:
        import json

        payload = json.loads(manifest.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    for output in payload.get("outputs", []):
        if not isinstance(output, dict):
            return False
        relative_path = str(output.get("relative_path") or "")
        candidate = confined_path(release, relative_path)
        if not candidate.is_file() or candidate.is_symlink():
            return False
        content = candidate.read_bytes()
        if len(content) != int(output.get("bytes") or -1):
            return False
        if sha256_text(content.decode("utf-8")) != str(output.get("sha256") or ""):
            return False
    return True


def build_outputs(
    entries: Sequence[AgentOpsEntry],
    *,
    output_root: Path | str = DEFAULT_BUILD_ROOT,
    specs: Sequence[OutputSpec] = DEFAULT_OUTPUTS,
    statuses: Sequence[str] = ("active",),
    privacy_levels: Sequence[str] = ("public_safe", "internal", "private"),
    dry_run: bool = False,
) -> BuildResult:
    """Build a committed release and atomically publish a pointer to it.

    Requested files are first written into a private staging directory.  The
    entire directory is renamed into ``releases/<release-id>`` and only then is
    ``current.json`` atomically replaced.  Consumers therefore never observe a
    partly written release.
    """

    root = validate_build_root(output_root)
    specs = _normalized_specs(specs)
    ordered_entries = tuple(
        sorted(entries, key=lambda entry: (entry.logical_key, entry.version, entry.agentops_id))
    )
    snapshot_hash_value = snapshot_hash(
        ordered_entries,
        statuses=statuses,
        privacy_levels=privacy_levels,
    )
    release_id = _release_id(snapshot_hash_value, specs)
    rendered = _render_outputs(
        ordered_entries,
        specs,
        release_id=release_id,
        snapshot_hash_value=snapshot_hash_value,
        statuses=statuses,
        privacy_levels=privacy_levels,
    )
    output_rows = _output_rows(specs, rendered)
    manifest = _manifest_bytes(
        release_id=release_id,
        snapshot_hash_value=snapshot_hash_value,
        entries=ordered_entries,
        statuses=statuses,
        privacy_levels=privacy_levels,
        outputs=output_rows,
    )
    release_relative = f"releases/{release_id}"
    release_path = confined_path(root, release_relative)
    result = BuildResult(
        release_id=release_id,
        snapshot_hash=snapshot_hash_value,
        row_count=len(ordered_entries),
        output_root=str(root),
        release_path=str(release_path),
        outputs=output_rows,
        dry_run=dry_run,
    )
    if dry_run:
        return result

    secure_makedirs(root)
    secure_makedirs(root / "releases")
    lock_path = root / ".build.lock"
    lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        reused = False
        if release_path.exists():
            if not _expected_release_valid(release_path, manifest):
                raise AgentOpsValidationError(
                    f"existing release is corrupt or does not match deterministic manifest: {release_path}"
                )
            reused = True
        else:
            staging = Path(
                tempfile.mkdtemp(
                    prefix=f".staging-{release_id}-",
                    dir=root / "releases",
                )
            )
            try:
                validate_tree_has_no_symlinks(staging)
                for path, content in sorted(rendered.items()):
                    secure_write_new(staging, path, content, mode=0o444)
                secure_write_new(staging, "manifest.json", manifest, mode=0o444)
                validate_tree_has_no_symlinks(staging)
                os.rename(staging, release_path)
                releases_fd = os.open(root / "releases", os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(releases_fd)
                finally:
                    os.close(releases_fd)
            finally:
                if staging.exists():
                    shutil.rmtree(staging)

        pointer = canonical_json(
            {
                "schema_version": "agentops-current-pointer-v1",
                "release_id": release_id,
                "release_path": release_relative,
                "manifest": f"{release_relative}/manifest.json",
                "snapshot_hash": snapshot_hash_value,
            },
            pretty=True,
        ).encode("utf-8")
        _atomic_current_pointer(root, pointer)
        return BuildResult(
            **{
                **result.__dict__,
                "reused": reused,
            }
        )
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
