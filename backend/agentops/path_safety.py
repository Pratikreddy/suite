"""Filesystem confinement for disposable Agent Ops build artifacts."""

from __future__ import annotations

import os
import stat
from pathlib import Path, PurePosixPath
from typing import Iterable

from .models import AgentOpsValidationError


SUITE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUILD_ROOT = SUITE_ROOT / "runtime" / "generated" / "agentops"


class UnsafeBuildPathError(AgentOpsValidationError):
    pass


def lexical_absolute(path: Path | str) -> Path:
    raw = os.fspath(path)
    if "\x00" in raw:
        raise UnsafeBuildPathError("build path contains a NUL byte")
    return Path(os.path.abspath(os.path.expanduser(raw)))


def _existing_components(path: Path) -> Iterable[Path]:
    current = Path(path.anchor)
    yield current
    for part in path.parts[1:]:
        current = current / part
        if not current.exists() and not current.is_symlink():
            break
        yield current


def reject_symlink_components(path: Path | str) -> Path:
    requested = lexical_absolute(path)
    # Reject a caller-selected symlink as the build root.  Ancestor aliases
    # supplied by macOS itself (notably /var -> /private/var) are canonicalized
    # before any confinement or write operation.
    if requested.is_symlink():
        raise UnsafeBuildPathError(f"build root cannot be a symlink: {requested}")
    absolute = Path(os.path.realpath(requested))
    for component in _existing_components(absolute):
        try:
            mode = os.lstat(component).st_mode
        except FileNotFoundError:
            break
        if stat.S_ISLNK(mode):
            raise UnsafeBuildPathError(f"symlink component is not allowed: {component}")
    return absolute


def validate_build_root(path: Path | str) -> Path:
    root = reject_symlink_components(path)
    if root == Path(root.anchor):
        raise UnsafeBuildPathError("filesystem root cannot be an Agent Ops build directory")
    try:
        relative = root.relative_to(SUITE_ROOT)
    except ValueError:
        relative = None
    if relative is not None:
        if not relative.parts or relative.parts[0] != "runtime":
            raise UnsafeBuildPathError(
                "Agent Ops builds inside the repository must stay under ignored runtime/"
            )
    if root.exists() and not root.is_dir():
        raise UnsafeBuildPathError(f"build root is not a directory: {root}")
    return root


def secure_makedirs(path: Path | str, *, mode: int = 0o700) -> Path:
    """Create an absolute directory without following a symlink component."""

    absolute = lexical_absolute(path)
    parts = absolute.parts[1:]
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(absolute.anchor, flags)
    try:
        for part in parts:
            try:
                os.mkdir(part, mode=mode, dir_fd=fd)
            except FileExistsError:
                pass
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
    finally:
        os.close(fd)
    return reject_symlink_components(absolute)


def confined_path(root: Path, relative_path: str) -> Path:
    if "\\" in relative_path or "\x00" in relative_path:
        raise UnsafeBuildPathError("relative output path must use safe POSIX separators")
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise UnsafeBuildPathError(f"output path escapes build root: {relative_path!r}")
    candidate = root.joinpath(*relative.parts)
    try:
        candidate.relative_to(root)
    except ValueError as exc:  # defensive: PurePosixPath checks already prevent this
        raise UnsafeBuildPathError(f"output path escapes build root: {relative_path!r}") from exc
    return candidate


def validate_tree_has_no_symlinks(path: Path) -> None:
    if not path.exists():
        return
    for root, directories, files in os.walk(path, followlinks=False):
        root_path = Path(root)
        if stat.S_ISLNK(os.lstat(root_path).st_mode):
            raise UnsafeBuildPathError(f"generated release contains a symlink: {root_path}")
        for name in [*directories, *files]:
            child = root_path / name
            if stat.S_ISLNK(os.lstat(child).st_mode):
                raise UnsafeBuildPathError(f"generated release contains a symlink: {child}")


def secure_write_new(root: Path, relative_path: str, content: bytes, *, mode: int = 0o444) -> Path:
    """Write a new file beneath a newly owned staging directory."""

    target = confined_path(root, relative_path)
    secure_makedirs(target.parent)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags, mode)
    try:
        view = memoryview(content)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(target, mode)
    return target
