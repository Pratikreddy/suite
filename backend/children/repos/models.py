"""Validated values and deterministic identities for the repositories lane."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import UUID

from backend.db.ids import stable_uuid


SUPPORTED_SOURCE_KINDS = frozenset(
    {"tweet", "comment", "manual", "github_star", "github_follow", "local_inventory"}
)
SOURCE_LANES = {
    "tweet": "tweet",
    "comment": "comment",
    "manual": "manual",
    "github_star": "github_star",
    "github_follow": "github_follow",
    "local_inventory": "local_inventory",
}

_GITHUB_SEGMENT_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9_-])?$")
_GITHUB_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_SAFE_PATTERN_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,119}$")
_SCP_GITHUB_RE = re.compile(
    r"^git@(?:www[.])?github[.]com:(?P<owner>[^/]+)/(?P<name>[^/]+?)(?:[.]git)?$",
    re.IGNORECASE,
)


class RepositoryValidationError(ValueError):
    """A caller supplied an invalid repository value."""


class RepositoryReviewRequired(RepositoryValidationError):
    """A repository candidate is ambiguous and must not be checked out."""

    def __init__(self, reason: str, message: str | None = None):
        self.reason = reason
        super().__init__(message or reason)


class UnsafeCheckoutPath(RepositoryValidationError):
    """A checkout path is absolute, escaping, or crosses a symlink."""


@dataclass(frozen=True)
class RepositoryURL:
    host: str
    owner: str
    name: str
    canonical_url: str
    clone_url: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def relative_checkout_path(self) -> str:
        return f"{self.host}/{self.owner}/{self.name}"


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_payload(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _candidate_text(raw_url: Any) -> str:
    text = str(raw_url or "")
    if "\x00" in text:
        raise RepositoryReviewRequired("nul_byte", "repository URL contains a NUL byte")
    if len(text) > 2048:
        raise RepositoryReviewRequired("url_too_long", "repository URL exceeds 2048 characters")
    stripped = text.strip()
    if not stripped:
        raise RepositoryReviewRequired("empty_url", "repository URL is empty")
    if any(character.isspace() for character in stripped):
        raise RepositoryReviewRequired(
            "line_wrapped_or_spaced_url",
            "repository URL contains internal whitespace and requires explicit correction",
        )
    if "…" in stripped or "..." in stripped:
        raise RepositoryReviewRequired(
            "truncated_url",
            "repository URL contains an ellipsis and requires explicit correction",
        )
    return stripped


def _validated_parts(owner: str, name: str) -> tuple[str, str]:
    owner = unquote(owner).strip()
    name = unquote(name).strip().removesuffix(".git")
    if not owner or not name:
        raise RepositoryReviewRequired("missing_owner_or_name")
    if "%" in owner or "%" in name:
        raise RepositoryReviewRequired("encoded_or_invalid_name")
    if not _GITHUB_OWNER_RE.fullmatch(owner):
        raise RepositoryReviewRequired("invalid_owner", f"invalid GitHub owner: {owner!r}")
    if not _GITHUB_SEGMENT_RE.fullmatch(name):
        raise RepositoryReviewRequired("invalid_repo_name", f"invalid GitHub repository name: {name!r}")
    return owner.lower(), name.lower()


def parse_repository_url(raw_url: Any) -> RepositoryURL:
    """Normalize an unambiguous GitHub repository URL.

    Web-page subpaths, whitespace, and truncation markers deliberately enter
    review.  Guessing around those inputs caused the broken local clone names
    this pipeline replaces.
    """

    raw = _candidate_text(raw_url)
    scp_match = _SCP_GITHUB_RE.fullmatch(raw)
    if scp_match:
        owner, name = _validated_parts(scp_match.group("owner"), scp_match.group("name"))
    else:
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in {"http", "https", "ssh"}:
            raise RepositoryReviewRequired("unsupported_or_missing_scheme")
        host = (parsed.hostname or "").lower()
        if host == "www.github.com":
            host = "github.com"
        if host != "github.com":
            raise RepositoryReviewRequired("unsupported_host", f"unsupported repository host: {host!r}")
        if parsed.query or parsed.fragment or parsed.params:
            raise RepositoryReviewRequired("url_has_query_or_fragment")
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 2:
            raise RepositoryReviewRequired(
                "ambiguous_repository_path",
                "repository URL must contain exactly owner/repository",
            )
        owner, name = _validated_parts(parts[0], parts[1])
    canonical = f"https://github.com/{owner}/{name}"
    return RepositoryURL(
        host="github.com",
        owner=owner,
        name=name,
        canonical_url=canonical,
        clone_url=f"{canonical}.git",
    )


def repository_id(repository: RepositoryURL) -> UUID:
    return stable_uuid("repos.repo", repository.host, repository.owner, repository.name)


def mention_id(source_kind: str, source_record_id: str, raw_url: str) -> UUID:
    if source_kind not in SUPPORTED_SOURCE_KINDS:
        raise RepositoryValidationError(f"unsupported source kind: {source_kind!r}")
    record_id = str(source_record_id or "").strip()
    if not record_id:
        raise RepositoryValidationError("source_record_id is required")
    raw = str(raw_url or "").strip()
    if not raw:
        raise RepositoryValidationError("raw_url is required")
    return stable_uuid("repos.mention", source_kind, record_id, raw)


def mention_dedupe_key(source_kind: str, source_record_id: str, raw_url: str) -> str:
    return sha256_payload(
        {
            "source_kind": source_kind,
            "source_record_id": str(source_record_id).strip(),
            "raw_url": str(raw_url).strip(),
        }
    )


def checkout_id(repo_id: UUID | str, relative_path: str) -> UUID:
    return stable_uuid("repos.checkout", UUID(str(repo_id)), validate_relative_checkout_path(relative_path))


def pattern_id(repo_id: UUID | str, pattern_key: str, source_commit_sha: str) -> UUID:
    key = str(pattern_key or "").strip().lower()
    if not _SAFE_PATTERN_KEY_RE.fullmatch(key):
        raise RepositoryValidationError(f"invalid pattern_key: {pattern_key!r}")
    commit = validate_git_hash(source_commit_sha, "source_commit_sha")
    return stable_uuid("repos.pattern", UUID(str(repo_id)), key, commit)


def validate_git_hash(value: Any, field_name: str) -> str:
    text = str(value or "").strip().lower()
    if not _SHA_RE.fullmatch(text):
        raise RepositoryValidationError(f"{field_name} must be a full 40- or 64-character Git hash")
    return text


def validate_relative_checkout_path(value: Any) -> str:
    text = str(value or "")
    if "\x00" in text or "\\" in text:
        raise UnsafeCheckoutPath("checkout path must use safe POSIX separators")
    relative = PurePosixPath(text)
    if relative.is_absolute() or len(relative.parts) != 3:
        raise UnsafeCheckoutPath("checkout path must be host/owner/repository")
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise UnsafeCheckoutPath("checkout path contains an unsafe component")
    host, owner, name = relative.parts
    expected = parse_repository_url(f"https://{host}/{owner}/{name}").relative_checkout_path
    if text != expected:
        raise UnsafeCheckoutPath(f"checkout path is not canonical: {text!r}")
    return text


def _reject_symlink_descendants(root: Path, target: Path) -> None:
    relative = target.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise UnsafeCheckoutPath(f"checkout path crosses a symlink: {current}")
        if not current.exists():
            break


def confined_checkout_path(cache_root: Path | str, relative_path: str) -> tuple[Path, Path]:
    """Return canonical root/target paths without permitting a symlink escape."""

    raw_root = Path(os.path.abspath(os.path.expanduser(os.fspath(cache_root))))
    if raw_root.is_symlink():
        raise UnsafeCheckoutPath(f"checkout root cannot be a symlink: {raw_root}")
    if raw_root.exists() and not raw_root.is_dir():
        raise UnsafeCheckoutPath(f"checkout root is not a directory: {raw_root}")
    root = Path(os.path.realpath(raw_root))
    if root == Path(root.anchor):
        raise UnsafeCheckoutPath("filesystem root cannot be a checkout cache")
    relative = validate_relative_checkout_path(relative_path)
    target = root.joinpath(*PurePosixPath(relative).parts)
    try:
        target.relative_to(root)
    except ValueError as exc:  # pragma: no cover - defensive
        raise UnsafeCheckoutPath("checkout path escapes its cache root") from exc
    _reject_symlink_descendants(root, target)
    return root, target
