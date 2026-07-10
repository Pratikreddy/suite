"""Strict values and filesystem boundaries shared by generated integrations."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence


_SAFE_LABEL = re.compile(r"^[a-z][a-z0-9._-]{2,79}$")
_SAFE_KIND = re.compile(r"^[a-z][a-z0-9_.-]{1,119}$")
_IDEMPOTENCY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class IntegrationContractError(ValueError):
    """The request or generated payload violates a stable integration contract."""


class IntegrationConflict(RuntimeError):
    """A configured integration is unavailable or conflicts with durable state."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_bytes(canonical_json(value).encode("utf-8"))


def validate_sha256(value: str, field_name: str) -> str:
    if not _SHA256.fullmatch(value):
        raise IntegrationContractError(f"{field_name} must be lowercase SHA-256")
    return value


def validate_idempotency_key(value: str) -> str:
    if not _IDEMPOTENCY.fullmatch(str(value or "")):
        raise IntegrationContractError(
            "idempotency_key must be 8-200 safe letters, numbers, dots, colons, slashes, underscores, or dashes"
        )
    return value


def validate_relative_path(value: str) -> str:
    """Return a normalized relative POSIX path or fail closed."""

    raw = str(value or "").strip().replace(os.sep, "/")
    if not raw or raw.startswith(("/", "~", "file:")) or "\\" in raw:
        raise IntegrationContractError("generated path must be relative")
    parts = raw.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise IntegrationContractError("generated path contains an unsafe segment")
    if any("\x00" in part for part in parts):
        raise IntegrationContractError("generated path contains a NUL byte")
    return "/".join(parts)


def safe_join(root: Path, relative_path: str) -> Path:
    relative = validate_relative_path(relative_path)
    resolved_root = root.resolve(strict=False)
    candidate = (resolved_root / relative).resolve(strict=False)
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise IntegrationContractError("generated path escaped the managed root") from exc
    return candidate


def _resolved_directory(value: Path | str, field_name: str) -> Path:
    path = Path(value).expanduser().resolve(strict=False)
    if path == Path(path.anchor) or path == Path.home().resolve():
        raise IntegrationContractError(f"{field_name} is too broad")
    if len(path.parts) < 4:
        raise IntegrationContractError(f"{field_name} must be a specific managed subdirectory")
    if path.exists() and path.is_symlink():
        raise IntegrationContractError(f"{field_name} cannot be a symlink")
    return path


def _roots(values: Sequence[Path | str]) -> tuple[Path, ...]:
    result: list[Path] = []
    for value in values:
        root = Path(value).expanduser().resolve(strict=False)
        if not root.is_absolute():  # pragma: no cover - resolve always absolute
            raise IntegrationContractError("approved media root must be absolute")
        result.append(root)
    return tuple(result)


@dataclass(frozen=True)
class ObsidianVaultConfig:
    """Server-owned destination for Suite's generated sub-vault only."""

    managed_root: Path
    approved_media_roots: tuple[Path, ...] = field(default_factory=tuple)
    target_label: str = "managed_obsidian_vault"
    configured: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "managed_root", _resolved_directory(self.managed_root, "managed_root"))
        object.__setattr__(self, "approved_media_roots", _roots(self.approved_media_roots))
        if not _SAFE_LABEL.fullmatch(self.target_label):
            raise IntegrationContractError("invalid Obsidian target_label")

    @property
    def fingerprint(self) -> str:
        return sha256_json(
            {
                "schema": "suite-obsidian-config-v1",
                "managed_root_hash": sha256_bytes(str(self.managed_root).encode("utf-8")),
                "approved_media_root_hashes": [
                    sha256_bytes(str(root).encode("utf-8"))
                    for root in self.approved_media_roots
                ],
                "target_label": self.target_label,
            }
        )


@dataclass(frozen=True)
class PratikrBundleConfig:
    """Server-owned output folder for the site's immutable public bundle."""

    output_root: Path
    approved_media_roots: tuple[Path, ...] = field(default_factory=tuple)
    target_label: str = "pratikr_public_bundle"
    allowed_kinds: tuple[str, ...] = (
        "collector.articles",
        "collector.charts",
        "collector.maps",
        "collector.youtube",
    )
    configured: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "output_root", _resolved_directory(self.output_root, "output_root"))
        object.__setattr__(self, "approved_media_roots", _roots(self.approved_media_roots))
        kinds = tuple(sorted(dict.fromkeys(str(item) for item in self.allowed_kinds)))
        if not kinds or any(not _SAFE_KIND.fullmatch(item) for item in kinds):
            raise IntegrationContractError("invalid Pratikr allowed_kinds")
        object.__setattr__(self, "allowed_kinds", kinds)
        if not _SAFE_LABEL.fullmatch(self.target_label):
            raise IntegrationContractError("invalid Pratikr target_label")

    @property
    def fingerprint(self) -> str:
        return sha256_json(
            {
                "schema": "suite-pratikr-bundle-config-v1",
                "output_root_hash": sha256_bytes(str(self.output_root).encode("utf-8")),
                "approved_media_root_hashes": [
                    sha256_bytes(str(root).encode("utf-8"))
                    for root in self.approved_media_roots
                ],
                "target_label": self.target_label,
                "allowed_kinds": list(self.allowed_kinds),
            }
        )


def coerce_obsidian_config(value: Any) -> ObsidianVaultConfig:
    if isinstance(value, ObsidianVaultConfig):
        return value
    if not isinstance(value, Mapping) or not value.get("managed_root"):
        raise IntegrationConflict("obsidian_unconfigured", "Obsidian managed vault is not configured")
    return ObsidianVaultConfig(
        managed_root=Path(str(value["managed_root"])),
        approved_media_roots=tuple(Path(str(item)) for item in value.get("approved_media_roots", ())),
        target_label=str(value.get("target_label") or "managed_obsidian_vault"),
        configured=bool(value.get("configured", True)),
    )


def coerce_pratikr_bundle_config(value: Any) -> PratikrBundleConfig:
    if isinstance(value, PratikrBundleConfig):
        return value
    if not isinstance(value, Mapping) or not value.get("output_root"):
        raise IntegrationConflict("pratikr_bundle_unconfigured", "Pratikr public bundle is not configured")
    return PratikrBundleConfig(
        output_root=Path(str(value["output_root"])),
        approved_media_roots=tuple(Path(str(item)) for item in value.get("approved_media_roots", ())),
        target_label=str(value.get("target_label") or "pratikr_public_bundle"),
        allowed_kinds=tuple(value.get("allowed_kinds") or PratikrBundleConfig.allowed_kinds),
        configured=bool(value.get("configured", True)),
    )


def require_configured(config: ObsidianVaultConfig | PratikrBundleConfig, code: str) -> None:
    if not config.configured:
        raise IntegrationConflict(code, "integration is not configured")


@dataclass(frozen=True)
class ExportedFile:
    relative_path: str
    content: bytes
    item_kind: str
    palimpsest_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "relative_path", validate_relative_path(self.relative_path))
        if not isinstance(self.content, bytes):
            raise IntegrationContractError("generated file content must be bytes")

    @property
    def content_hash(self) -> str:
        return sha256_bytes(self.content)

    @property
    def byte_count(self) -> int:
        return len(self.content)
