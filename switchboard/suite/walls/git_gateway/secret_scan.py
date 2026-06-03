"""Local secret scanner for pulled/imported code bundles.

The scanner is deterministic and read-only: it scans only caller-supplied bundle
paths, skips binary/oversized files, and returns redacted findings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping


DEFAULT_MAX_FILE_BYTES = 512_000
LANE = "pull_bundle_import"
TEXT_EXTENSIONS = frozenset(
    {
        ".cfg",
        ".conf",
        ".env",
        ".ini",
        ".js",
        ".json",
        ".md",
        ".py",
        ".rb",
        ".sh",
        ".toml",
        ".ts",
        ".txt",
        ".yaml",
        ".yml",
    }
)
RULES = (
    ("private_key_block", "critical", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("provider_token_prefix", "high", re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-|AKIA|AIza|xox[baprs]-)[A-Za-z0-9_=-]{12,}")),
    (
        "credential_assignment",
        "high",
        re.compile(
            r"(?i)\b[\w.-]*(?:api[_-]?key|secret|token|password|passwd|pwd|client[_-]?secret)\b"
            r"\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
        ),
    ),
)


@dataclass(frozen=True)
class SecretScanFinding:
    rule_id: str
    path: str
    line: int
    severity: str

    def to_mapping(self) -> dict[str, Any]:
        return {"rule_id": self.rule_id, "path": self.path, "line": self.line, "severity": self.severity}


@dataclass(frozen=True)
class SecretScanResult:
    schema_version: str
    lane: str
    status: str
    root: str
    findings: tuple[SecretScanFinding, ...] = ()
    scanned_files: int = 0
    skipped_files: int = 0
    skipped: Mapping[str, str] = field(default_factory=dict)
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    no_git_execution: bool = True
    no_network: bool = True
    redacted: bool = True

    def to_mapping(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "lane": self.lane,
            "status": self.status,
            "root": self.root,
            "findings": [finding.to_mapping() for finding in self.findings],
            "scanned_files": self.scanned_files,
            "skipped_files": self.skipped_files,
            "skipped": dict(self.skipped),
            "max_file_bytes": self.max_file_bytes,
            "no_git_execution": self.no_git_execution,
            "no_network": self.no_network,
            "redacted": self.redacted,
        }


def scan_pull_bundle_secrets(
    root: str | Path,
    *,
    file_paths: Iterable[str | Path] | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> SecretScanResult:
    """Scan caller-supplied pulled/imported files and return redacted findings."""

    root_path = Path(root).resolve()
    if max_file_bytes <= 0:
        raise ValueError("max_file_bytes must be positive")
    candidates = tuple(_candidate_paths(root_path, file_paths))
    findings: list[SecretScanFinding] = []
    skipped: dict[str, str] = {}
    scanned = 0

    for path in candidates:
        relative = _relative(path, root_path)
        reason = _skip_reason(path, max_file_bytes)
        if reason:
            skipped[relative] = reason
            continue
        text = path.read_text(encoding="utf-8", errors="strict")
        scanned += 1
        findings.extend(_findings(text, relative))

    status = "findings" if findings else "clean"
    return SecretScanResult(
        schema_version="pull-bundle-secret-scan-v0",
        lane=LANE,
        status=status,
        root=str(root_path),
        findings=tuple(findings),
        scanned_files=scanned,
        skipped_files=len(skipped),
        skipped=skipped,
        max_file_bytes=max_file_bytes,
    )


def validate_pull_bundle_secret_scan(result: SecretScanResult | Mapping[str, Any]) -> None:
    data = result.to_mapping() if isinstance(result, SecretScanResult) else dict(result)
    if data.get("lane") != LANE:
        raise ValueError("secret scan result must belong to pull_bundle_import lane")
    if data.get("status") not in {"clean", "findings"}:
        raise ValueError("secret scan result has invalid status")
    if data.get("status") == "clean" and data.get("findings"):
        raise ValueError("clean secret scan cannot contain findings")
    if not data.get("redacted") or not data.get("no_git_execution") or not data.get("no_network"):
        raise ValueError("secret scan result must be redacted and side-effect free")
    for finding in data.get("findings", ()):
        allowed = {"rule_id", "path", "line", "severity"}
        if set(finding) != allowed:
            raise ValueError("secret scan finding must contain only redacted metadata")


def _candidate_paths(root: Path, file_paths: Iterable[str | Path] | None) -> Iterable[Path]:
    if file_paths is None:
        yield from sorted(path for path in root.rglob("*") if path.is_file())
        return
    for item in file_paths:
        path = Path(item)
        resolved = (root / path).resolve() if not path.is_absolute() else path.resolve()
        if root not in (resolved, *resolved.parents):
            raise ValueError(f"scan path escapes bundle root: {item}")
        if resolved.is_file():
            yield resolved


def _skip_reason(path: Path, max_file_bytes: int) -> str:
    with path.open("rb") as handle:
        data = handle.read(max_file_bytes + 1)
    if len(data) > max_file_bytes:
        return "too_large"
    if b"\x00" in data:
        return "binary"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    if path.suffix and path.suffix.lower() not in TEXT_EXTENSIONS:
        return "unsupported_extension"
    return ""


def _findings(text: str, relative_path: str) -> list[SecretScanFinding]:
    findings: list[SecretScanFinding] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        for rule_id, severity, pattern in RULES:
            if pattern.search(line):
                findings.append(SecretScanFinding(rule_id=rule_id, path=relative_path, line=line_no, severity=severity))
                break
    return findings


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()
