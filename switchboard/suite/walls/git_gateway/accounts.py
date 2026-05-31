"""Git Gateway account routing contract for Suite Phase 2.

The module validates supplied identity evidence only. It never calls git, gh,
the network, or the filesystem.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse


PROVIDERS = frozenset({"github"})
PERMISSION_MODES = frozenset({"read", "commit", "push", "archive", "admin"})
WRITE_PERMISSION_MODES = frozenset({"commit", "push", "archive", "admin"})
IDENTITY_CHECKS = frozenset({"verified", "unverified", "stale_config", "mismatch"})
PREFLIGHT_STATUSES = frozenset({"pending", "passed", "failed", "blocked"})
WRITE_LANES = frozenset({"commit", "archive"})
WRITE_OPERATIONS = frozenset({"prepare_commit", "commit", "push", "prepare_archive", "archive"})
ROUTE_FIELDS = frozenset(
    {
        "account_id",
        "provider",
        "repo_allowlist",
        "permission_mode",
        "identity_check",
        "identity",
        "human_selected",
        "preflight_status",
        "approval_ref",
        "source_ref",
        "created_at",
        "metadata",
    }
)
SECRET_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


class GitAccountRouteError(ValueError):
    """Raised when a Git Gateway account route violates the contract."""


@dataclass(frozen=True)
class GitAccountRoute:
    account_id: str
    provider: str
    repo_allowlist: tuple[str, ...]
    permission_mode: str
    identity_check: str
    identity: Mapping[str, Any]
    human_selected: bool
    preflight_status: str
    approval_ref: str | None = None
    source_ref: str | None = None
    created_at: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "GitAccountRoute":
        unknown = sorted(set(data) - ROUTE_FIELDS)
        if unknown:
            raise GitAccountRouteError(f"git account route has unknown fields: {', '.join(unknown)}")
        metadata = data.get("metadata", {})
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, Mapping):
            raise GitAccountRouteError("git account route metadata must be an object")
        identity = data.get("identity", {})
        if not isinstance(identity, Mapping):
            raise GitAccountRouteError("git account route identity must be an object")
        human_selected = data.get("human_selected", False)
        if not isinstance(human_selected, bool):
            raise GitAccountRouteError("git account route human_selected must be a boolean")
        return cls(
            account_id=str(data.get("account_id", "")),
            provider=str(data.get("provider", "")),
            repo_allowlist=tuple(str(item) for item in data.get("repo_allowlist", ()) or ()),
            permission_mode=str(data.get("permission_mode", "")),
            identity_check=str(data.get("identity_check", "")),
            identity=identity,
            human_selected=human_selected,
            preflight_status=str(data.get("preflight_status", "")),
            approval_ref=_optional_str(data.get("approval_ref")),
            source_ref=_optional_str(data.get("source_ref")),
            created_at=str(data.get("created_at", "")),
            metadata=metadata,
        )

    def to_mapping(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "account_id": self.account_id,
            "provider": self.provider,
            "repo_allowlist": list(self.repo_allowlist),
            "permission_mode": self.permission_mode,
            "identity_check": self.identity_check,
            "identity": dict(self.identity),
            "human_selected": self.human_selected,
            "preflight_status": self.preflight_status,
            "approval_ref": self.approval_ref,
            "source_ref": self.source_ref,
            "created_at": self.created_at,
        }
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        return data


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _secret_like(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(_secret_like(item) or _secret_like(key) for key, item in value.items())
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_secret_like(item) for item in value)
    if isinstance(value, str):
        return any(pattern.search(value) for pattern in SECRET_PATTERNS)
    return False


def github_repo_from_remote(remote_url: str) -> str:
    text = remote_url.strip()
    if _secret_like(text):
        raise GitAccountRouteError("secret-like value rejected in account route remote")
    if "?" in text or "#" in text:
        raise GitAccountRouteError("credential-bearing git remote rejected")
    if text.startswith("git@github.com:"):
        path = text.removeprefix("git@github.com:")
    else:
        parsed = urlparse(text)
        if parsed.scheme not in {"https", "ssh"} or parsed.hostname != "github.com":
            raise GitAccountRouteError("unsupported git remote host")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise GitAccountRouteError("credential-bearing git remote rejected")
        path = parsed.path.lstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = path.split("/")
    if len(parts) != 2 or not all(parts):
        raise GitAccountRouteError("git remote does not identify owner/repo")
    return f"{parts[0]}/{parts[1]}"


def validate_git_account_route(
    route: GitAccountRoute,
    *,
    repo: str,
    known_account_ids: Iterable[str],
) -> None:
    if _secret_like(route.to_mapping()):
        raise GitAccountRouteError("secret-like value rejected in account route")
    required = {
        "account_id": route.account_id,
        "provider": route.provider,
        "permission_mode": route.permission_mode,
        "identity_check": route.identity_check,
        "preflight_status": route.preflight_status,
        "created_at": route.created_at,
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        raise GitAccountRouteError(f"git account route missing required fields: {', '.join(missing)}")
    if not route.repo_allowlist:
        raise GitAccountRouteError("git account route requires repo_allowlist")
    if route.account_id not in {str(account_id) for account_id in known_account_ids}:
        raise GitAccountRouteError(f"unknown git account_id: {route.account_id}")
    if route.provider not in PROVIDERS:
        raise GitAccountRouteError(f"invalid provider: {route.provider}")
    if route.permission_mode not in PERMISSION_MODES:
        raise GitAccountRouteError(f"invalid permission_mode: {route.permission_mode}")
    if route.identity_check not in IDENTITY_CHECKS:
        raise GitAccountRouteError(f"invalid identity_check: {route.identity_check}")
    if route.preflight_status not in PREFLIGHT_STATUSES:
        raise GitAccountRouteError(f"invalid preflight_status: {route.preflight_status}")
    if repo not in route.repo_allowlist:
        raise GitAccountRouteError(f"repo {repo} is not allowed for account {route.account_id}")
    if not isinstance(route.identity, Mapping):
        raise GitAccountRouteError("git account route identity must be an object")
    if _secret_like(route.identity) or _secret_like(route.metadata):
        raise GitAccountRouteError("secret-like value rejected in account route")
    _validate_identity(route, repo)
    if route.preflight_status == "passed" and (route.identity_check != "verified" or not route.human_selected):
        raise GitAccountRouteError("passed account preflight requires verified identity")
    if route.permission_mode in WRITE_PERMISSION_MODES and (not route.human_selected or route.identity_check != "verified"):
        raise GitAccountRouteError("write-capable account route requires human-selected verified identity")


def _validate_identity(route: GitAccountRoute, repo: str) -> None:
    selected = str(route.identity.get("selected_account_id", "")).strip()
    if selected != route.account_id:
        raise GitAccountRouteError("identity selected_account_id must match route account_id")
    remote_repo = str(route.identity.get("remote_repo", "")).strip()
    remote_url = str(route.identity.get("remote_url", "")).strip()
    if remote_url:
        parsed_repo = github_repo_from_remote(remote_url)
        if remote_repo and parsed_repo != remote_repo:
            raise GitAccountRouteError("identity remote_url must match remote_repo")
        remote_repo = parsed_repo
    if remote_repo != repo:
        raise GitAccountRouteError("identity remote repo must match requested repo")
    authed = {str(item) for item in route.identity.get("authenticated_account_ids", ()) or ()}
    if route.preflight_status == "passed" and route.account_id not in authed:
        raise GitAccountRouteError("passed account preflight requires authenticated account evidence")


def validate_transaction_account_route(transaction: Any, routes: Mapping[str, GitAccountRoute]) -> None:
    account_id = str(getattr(transaction, "account_id", ""))
    route = routes.get(account_id)
    if route is None:
        raise GitAccountRouteError(f"unknown git account_id: {account_id}")
    if route.account_id != account_id:
        raise GitAccountRouteError(f"git account route key mismatch: {account_id}")
    validate_git_account_route(route, repo=str(getattr(transaction, "repo", "")), known_account_ids=routes.keys())
    lane = str(getattr(transaction, "lane", ""))
    operation = str(getattr(transaction, "operation", ""))
    if lane in WRITE_LANES or operation in WRITE_OPERATIONS:
        _require_write_preflight(route)
        require_permission(route, operation)


def _require_write_preflight(route: GitAccountRoute) -> None:
    if route.permission_mode not in WRITE_PERMISSION_MODES:
        raise GitAccountRouteError("write path requires write-capable account route")
    if not route.human_selected:
        raise GitAccountRouteError("write path requires human_selected account route")
    if route.identity_check != "verified":
        raise GitAccountRouteError("write path requires verified account identity")
    if route.preflight_status != "passed":
        raise GitAccountRouteError("write path requires passed account preflight")


def require_permission(route: GitAccountRoute, operation: str) -> None:
    allowed = {
        "prepare_commit": {"commit", "push", "admin"},
        "commit": {"commit", "push", "admin"},
        "push": {"push", "admin"},
        "prepare_archive": {"archive", "admin"},
        "archive": {"archive", "admin"},
    }.get(operation)
    if allowed and route.permission_mode not in allowed:
        raise GitAccountRouteError(f"{operation} requires one of: {', '.join(sorted(allowed))}")
