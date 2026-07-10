"""Read-only Git inventory and explicitly enabled, confined checkout worker."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import unquote, urlparse
from uuid import UUID

from .models import (
    RepositoryReviewRequired,
    RepositoryValidationError,
    UnsafeCheckoutPath,
    confined_checkout_path,
    parse_repository_url,
)
from .repository import (
    RepositoryConflictError,
    begin_checkout_attempt,
    ensure_inventory_source_father,
    finish_checkout_attempt,
    record_inventory_checkout,
    record_mention,
)


GIT_COMMAND_ALLOWLIST = frozenset({"clone", "checkout", "config", "rev-parse", "symbolic-ref"})
_SAFE_GIT_CONFIG = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "submodule.recurse=false",
    "-c",
    "filter.lfs.required=false",
)


class GitSafetyError(RuntimeError):
    """A Git operation violated the no-execution or verification contract."""


def _git_executable() -> str:
    executable = shutil.which("git")
    if not executable:
        raise GitSafetyError("git executable was not found")
    return executable


def _git_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for name in (
        "GIT_TEMPLATE_DIR",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
        "GIT_PROXY_COMMAND",
        "GIT_EXTERNAL_DIFF",
    ):
        environment.pop(name, None)
    environment.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "",
            "GIT_LFS_SKIP_SMUDGE": "1",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_PAGER": "cat",
            "PAGER": "cat",
            "LC_ALL": "C",
        }
    )
    return environment


def _run_git(
    command: str,
    arguments: list[str],
    *,
    cwd: Path | None = None,
    timeout_seconds: int = 30,
    allow_file_protocol: bool = False,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    if command not in GIT_COMMAND_ALLOWLIST:
        raise GitSafetyError(f"Git command is not allowlisted: {command}")
    timeout = max(1, min(int(timeout_seconds), 600))
    protocol = "always" if allow_file_protocol else "never"
    argv = [
        _git_executable(),
        *_SAFE_GIT_CONFIG,
        "-c",
        f"protocol.file.allow={protocol}",
        command,
        *arguments,
    ]
    try:
        result = subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            env=_git_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitSafetyError(f"git {command} exceeded {timeout}s") from exc
    if check and result.returncode != 0:
        error = " ".join(result.stderr.strip().split())[:1000]
        raise GitSafetyError(f"git {command} failed ({result.returncode}): {error}")
    return result


def _tree_size(root: Path) -> tuple[int, int, int, list[str]]:
    bytes_total = 0
    file_count = 0
    symlink_count = 0
    errors: list[str] = []
    pending = [root]
    while pending:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            errors.append(f"{current.relative_to(root)}: {exc}")
            continue
        for entry in entries:
            try:
                mode = entry.stat(follow_symlinks=False).st_mode
                if stat.S_ISLNK(mode):
                    symlink_count += 1
                    file_count += 1
                    bytes_total += entry.stat(follow_symlinks=False).st_size
                elif stat.S_ISDIR(mode):
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(mode):
                    file_count += 1
                    bytes_total += entry.stat(follow_symlinks=False).st_size
            except OSError as exc:
                errors.append(f"{Path(entry.path).relative_to(root)}: {exc}")
    return bytes_total, file_count, symlink_count, errors[:100]


def scan_git_checkout(path: Path | str, *, timeout_seconds: int = 30) -> dict[str, Any]:
    """Read exact Git/object/filesystem state without importing or running repository code."""

    root = Path(path)
    if root.is_symlink() or not root.is_dir():
        raise GitSafetyError(f"checkout path is not a real directory: {root}")
    git_metadata = root / ".git"
    if git_metadata.is_symlink() or not git_metadata.is_dir():
        raise GitSafetyError(f"checkout has no confined .git directory: {root}")
    remote = _run_git(
        "config", ["--local", "--get", "remote.origin.url"], cwd=root, timeout_seconds=timeout_seconds
    ).stdout.strip()
    if not remote:
        raise GitSafetyError("checkout has no origin remote")
    commit = _run_git(
        "rev-parse", ["--verify", "HEAD"], cwd=root, timeout_seconds=timeout_seconds
    ).stdout.strip().lower()
    tree_hash = _run_git(
        "rev-parse", ["--verify", "HEAD^{tree}"], cwd=root, timeout_seconds=timeout_seconds
    ).stdout.strip().lower()
    branch_result = _run_git(
        "symbolic-ref",
        ["--quiet", "--short", "HEAD"],
        cwd=root,
        timeout_seconds=timeout_seconds,
        check=False,
    )
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else ""
    size_bytes, file_count, symlink_count, scan_errors = _tree_size(root)
    return {
        "remote_url": remote,
        "commit_sha": commit,
        "tree_hash": tree_hash,
        "branch": branch,
        "size_bytes": size_bytes,
        "file_count": file_count,
        "symlink_count": symlink_count,
        "scan_errors": scan_errors,
        "scan_version": "repo-git-safe-v1",
        "executed_repository_code": False,
        "git_commands": ["config", "rev-parse", "rev-parse", "symbolic-ref"],
    }


def _inventory_directories(root: Path) -> list[tuple[Path, str]]:
    rows: list[tuple[Path, str]] = []
    for owner in sorted(root.iterdir(), key=lambda item: item.name.lower()):
        if owner.name.startswith(".") or owner.is_symlink() or not owner.is_dir():
            continue
        for repo in sorted(owner.iterdir(), key=lambda item: item.name.lower()):
            if repo.name.startswith(".") or repo.is_symlink() or not repo.is_dir():
                continue
            rows.append((repo, f"{owner.name}/{repo.name}"))
    return rows


def inventory_repository_root(
    connection: Any,
    root_path: Path | str,
    *,
    limit: int = 0,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    """Reconcile an existing owner/repository tree without modifying or executing it."""

    requested_root = Path(os.path.abspath(os.path.expanduser(os.fspath(root_path))))
    if requested_root.is_symlink() or not requested_root.is_dir():
        raise UnsafeCheckoutPath(f"inventory root is not a real directory: {requested_root}")
    root = Path(os.path.realpath(requested_root))
    directories = _inventory_directories(root)
    if limit > 0:
        directories = directories[: int(limit)]
    result: dict[str, Any] = {
        "status": "ok",
        "root": str(root),
        "directories": len(directories),
        "verified": 0,
        "review": 0,
        "mention_created": 0,
        "mention_reused": 0,
        "checkout_created": 0,
        "checkout_reconciled": 0,
        "errors": [],
        "executed_repository_code": False,
    }
    for repo_path, relative in directories:
        candidate_url = f"https://github.com/{relative}"
        source_record = f"local:{relative.lower()}"
        observation: dict[str, Any] = {
            "relative_path": relative,
            "has_git_metadata": (repo_path / ".git").exists(),
            "root_label": root.name,
            "executed_repository_code": False,
        }
        raw_url = candidate_url
        force_review = ""
        scan: dict[str, Any] | None = None
        if not observation["has_git_metadata"]:
            force_review = "missing_git_metadata_unverified_candidate"
        else:
            try:
                scan = scan_git_checkout(repo_path, timeout_seconds=timeout_seconds)
                raw_url = str(scan["remote_url"])
                observed_identity = parse_repository_url(raw_url)
                path_identity = parse_repository_url(candidate_url)
                if observed_identity.full_name != path_identity.full_name:
                    force_review = "remote_path_identity_mismatch"
                observation.update(
                    remote_url=raw_url,
                    commit_sha=scan["commit_sha"],
                    tree_hash=scan["tree_hash"],
                )
            except (GitSafetyError, RepositoryReviewRequired) as exc:
                force_review = (
                    exc.reason if isinstance(exc, RepositoryReviewRequired) else "git_metadata_scan_failed"
                )
                observation["scan_error"] = str(exc)[:1000]

        source_father_id = ensure_inventory_source_father(
            connection,
            source_record_id=source_record,
            raw_url=raw_url,
            observation=observation,
        )
        mention, created = record_mention(
            connection,
            source_kind="local_inventory",
            source_record_id=source_record,
            source_palimpsest_id=source_father_id,
            raw_url=raw_url,
            candidate_text=relative,
            metadata={"inventory": observation},
            force_review_reason=force_review,
            resolved_url_status="verified",
        )
        result["mention_created" if created else "mention_reused"] += 1
        if mention["resolution"] != "linked" or scan is None:
            result["review"] += 1
            result["errors"].append(
                {"relative_path": relative, "reason": mention["review_reason"]}
            )
            continue
        checkout, checkout_created = record_inventory_checkout(
            connection,
            repo_id_value=mention["repo_id"],
            mention_id_value=mention["mention_id"],
            observed_remote_url=scan["remote_url"],
            commit_sha=scan["commit_sha"],
            tree_hash=scan["tree_hash"],
            size_bytes=scan["size_bytes"],
            file_count=scan["file_count"],
            scan={
                "branch": scan["branch"],
                "symlink_count": scan["symlink_count"],
                "scan_errors": scan["scan_errors"],
                "scan_version": scan["scan_version"],
                "executed_repository_code": False,
                "inventory_relative_path": relative,
            },
        )
        result["checkout_created" if checkout_created else "checkout_reconciled"] += 1
        result["verified"] += 1
    result["errors"] = result["errors"][:200]
    return result


def _read_checkout_context(connection: Any, checkout_id: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    from psycopg2.extras import RealDictCursor

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT * FROM repo_checkouts WHERE checkout_id = %s", (checkout_id,))
        checkout_raw = cursor.fetchone()
        if checkout_raw is None:
            connection.rollback()
            raise RepositoryConflictError(f"unknown checkout: {checkout_id}")
        checkout = dict(checkout_raw)
        cursor.execute("SELECT * FROM repos WHERE repo_id = %s", (checkout["repo_id"],))
        repo_raw = cursor.fetchone()
        if repo_raw is None:
            connection.rollback()
            raise RepositoryConflictError("checkout points to a missing repository")
        repo = dict(repo_raw)
    connection.rollback()
    return checkout, repo


def _local_fixture_source(
    source_url: str,
    allowed_root: Path | str | None,
) -> Path:
    if allowed_root is None:
        raise GitSafetyError("local source override requires an explicit allowed_local_source_root")
    parsed = urlparse(source_url)
    if parsed.scheme != "file" or parsed.netloc not in {"", "localhost"}:
        raise GitSafetyError("local source override must be a file:// URL")
    source = Path(os.path.realpath(unquote(parsed.path)))
    allowed = Path(os.path.realpath(os.path.abspath(os.path.expanduser(os.fspath(allowed_root)))))
    if allowed.is_symlink() or not allowed.is_dir():
        raise GitSafetyError("allowed local source root is not a real directory")
    try:
        source.relative_to(allowed)
    except ValueError as exc:
        raise GitSafetyError("local source override escapes its allowed root") from exc
    if source.is_symlink() or not source.exists():
        raise GitSafetyError("local source override does not exist or is a symlink")
    return source


def _verify_remote(observed: str, canonical_url: str, local_source: Path | None) -> None:
    if local_source is not None:
        parsed = urlparse(observed)
        if parsed.scheme == "file":
            observed_path = Path(os.path.realpath(unquote(parsed.path)))
        else:
            observed_path = Path(os.path.realpath(observed))
        if observed_path != local_source:
            raise GitSafetyError("checkout origin does not match the approved local fixture source")
        return
    try:
        if parse_repository_url(observed).canonical_url != parse_repository_url(canonical_url).canonical_url:
            raise GitSafetyError("checkout origin does not match canonical repository URL")
    except RepositoryReviewRequired as exc:
        raise GitSafetyError(f"checkout origin is not a valid repository URL: {exc.reason}") from exc


def _safe_parent_directories(root: Path, target: Path) -> None:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    current = root
    for part in target.relative_to(root).parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise UnsafeCheckoutPath(f"checkout parent is a symlink: {current}")
        current.mkdir(mode=0o700, exist_ok=True)


def run_checkout_worker(
    connection: Any,
    *,
    checkout_id_value: UUID | str,
    cache_root: Path | str,
    enable_checkout: bool = False,
    timeout_seconds: int = 120,
    source_url_override: str | None = None,
    allowed_local_source_root: Path | str | None = None,
) -> dict[str, Any]:
    """Run one checkout only after an explicit enable flag.

    The worker uses Git itself but never executes source-tree scripts, hooks,
    submodules, LFS filters, builds, installers, or package managers.
    """

    if not enable_checkout:
        raise GitSafetyError("checkout worker is disabled; pass the explicit enable flag")
    child_id = UUID(str(checkout_id_value))
    claimed, should_run = begin_checkout_attempt(connection, child_id)
    if not should_run:
        return {"status": "verified", "idempotent": True, "checkout": claimed}
    staging: Path | None = None
    try:
        checkout, repo = _read_checkout_context(connection, child_id)
        root, target = confined_checkout_path(cache_root, checkout["relative_path"])
        local_source: Path | None = None
        clone_source = str(repo["clone_url"])
        allow_file = False
        if source_url_override:
            local_source = _local_fixture_source(source_url_override, allowed_local_source_root)
            clone_source = local_source.as_uri()
            allow_file = True
        staging = target.parent / f".suite-staging-{child_id.hex}"
        _safe_parent_directories(root, target)
        _, target = confined_checkout_path(root, checkout["relative_path"])
        if target.exists():
            scan = scan_git_checkout(target, timeout_seconds=timeout_seconds)
        else:
            if staging.exists():
                if staging.is_symlink():
                    raise UnsafeCheckoutPath(f"checkout staging path is a symlink: {staging}")
                shutil.rmtree(staging)
            clone_arguments = [
                "--no-checkout",
                "--no-tags",
                "--no-recurse-submodules",
                "--config",
                "core.hooksPath=/dev/null",
                "--config",
                "submodule.recurse=false",
                "--config",
                "filter.lfs.required=false",
                clone_source,
                str(staging),
            ]
            _run_git(
                "clone",
                clone_arguments,
                timeout_seconds=timeout_seconds,
                allow_file_protocol=allow_file,
            )
            requested_ref = str(checkout["requested_ref"] or "HEAD")
            _run_git(
                "checkout",
                ["--detach", requested_ref],
                cwd=staging,
                timeout_seconds=timeout_seconds,
                allow_file_protocol=allow_file,
            )
            scan = scan_git_checkout(staging, timeout_seconds=timeout_seconds)
            _verify_remote(scan["remote_url"], repo["canonical_url"], local_source)
            expected = checkout.get("expected_commit_sha")
            if expected and scan["commit_sha"] != expected:
                raise GitSafetyError(
                    f"checked out commit {scan['commit_sha']} does not match expected {expected}"
                )
            if target.exists():
                raise GitSafetyError("checkout target appeared while the clone was in progress")
            os.replace(staging, target)
        _verify_remote(scan["remote_url"], repo["canonical_url"], local_source)
        expected = checkout.get("expected_commit_sha")
        if expected and scan["commit_sha"] != expected:
            raise GitSafetyError(
                f"checked out commit {scan['commit_sha']} does not match expected {expected}"
            )
        finished = finish_checkout_attempt(
            connection,
            checkout_id_value=child_id,
            status="verified",
            observed_remote_url=scan["remote_url"],
            commit_sha=scan["commit_sha"],
            tree_hash=scan["tree_hash"],
            size_bytes=scan["size_bytes"],
            file_count=scan["file_count"],
            scan={
                "branch": scan["branch"],
                "symlink_count": scan["symlink_count"],
                "scan_errors": scan["scan_errors"],
                "scan_version": scan["scan_version"],
                "executed_repository_code": False,
                "checkout_worker_enabled_explicitly": True,
                "submodules_initialized": False,
                "lfs_smudged": False,
            },
        )
        return {
            "status": "verified",
            "idempotent": False,
            "relative_path": checkout["relative_path"],
            "checkout": finished,
        }
    except Exception as exc:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)
        error = str(exc)[:4000]
        failed = finish_checkout_attempt(
            connection,
            checkout_id_value=child_id,
            status="failed",
            last_error=error,
            scan={
                "executed_repository_code": False,
                "checkout_worker_enabled_explicitly": True,
                "submodules_initialized": False,
                "lfs_smudged": False,
            },
        )
        return {"status": "failed", "error": error, "checkout": failed}
