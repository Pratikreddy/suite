"""Small deterministic and secret-safe reset helpers."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

from .errors import ResetError


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_bytes(canonical_bytes(value))


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def require_outside_repository(path: Path, root: Path, *, label: str) -> Path:
    resolved = path.expanduser().resolve()
    if resolved == Path("/"):
        raise ResetError(f"{label} cannot be the filesystem root")
    if is_within(resolved, root):
        raise ResetError(f"{label} must be outside the Suite repository: {resolved}")
    return resolved


def write_new_private_file(path: Path, payload: bytes) -> None:
    """Create one private regular file without following a symlink or overwriting."""

    requested_parent = path.parent.expanduser()
    parent_missing = not requested_parent.exists()
    requested_parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent = requested_parent.resolve()
    if not parent.is_dir():
        raise ResetError(f"reset artifact parent must be a directory: {requested_parent}")
    if parent_missing:
        parent.chmod(0o700)
    target = parent / path.name
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(target, flags, 0o600)
    except FileExistsError as exc:
        raise ResetError(f"refusing to overwrite reset artifact: {target}") from exc
    try:
        current = os.fstat(descriptor)
        if not stat.S_ISREG(current.st_mode):
            raise ResetError(f"reset artifact is not a regular file: {target}")
        os.fchmod(descriptor, 0o600)
        view = memoryview(payload)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_new_private_json(path: Path, value: Any) -> None:
    write_new_private_file(path, canonical_bytes(value) + b"\n")


def load_json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ResetError(f"reset JSON is missing or invalid: {path}") from exc
    if not isinstance(value, dict):
        raise ResetError(f"reset JSON must be an object: {path}")
    return value
