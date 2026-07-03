from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "backend"
RUNTIME_ROOT = REPO_ROOT / "runtime"


def _repo_path(value: str | Path, root: Path = REPO_ROOT) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


@dataclass(frozen=True, init=False)
class TwitConfig:
    repo_root: Path
    backend_root: Path
    runtime_root: Path
    db_path: Path
    legacy_source_dir: Path
    export_dir: Path
    archive_dir: Path
    runs_dir: Path
    logs_dir: Path
    screenshots_dir: Path
    cdp_url: str
    profile_url: str
    chrome_profile: Path
    chrome_path: Path

    def __init__(self) -> None:
        runtime_root = _repo_path(os.getenv("TWIT_RUNTIME_DIR", RUNTIME_ROOT))
        object.__setattr__(self, "repo_root", REPO_ROOT)
        object.__setattr__(self, "backend_root", BACKEND_ROOT)
        object.__setattr__(self, "runtime_root", runtime_root)
        object.__setattr__(
            self,
            "db_path",
            _repo_path(os.getenv("TWIT_DB_PATH", runtime_root / "db" / "twit.db")),
        )
        object.__setattr__(
            self,
            "legacy_source_dir",
            _repo_path(
                os.getenv(
                    "TWIT_LEGACY_SOURCE_DIR",
                    str(runtime_root / "archive" / "legacy-xscrapin" / "manual-scroll"),
                )
            ),
        )
        object.__setattr__(
            self,
            "export_dir",
            _repo_path(
                os.getenv("TWIT_EXPORT_DIR", runtime_root / "exports" / "palimpsest")
            ),
        )
        object.__setattr__(
            self,
            "archive_dir",
            _repo_path(
                os.getenv("TWIT_ARCHIVE_DIR", runtime_root / "archive" / "legacy-xscrapin")
            ),
        )
        object.__setattr__(
            self, "runs_dir", _repo_path(os.getenv("TWIT_RUNS_DIR", runtime_root / "runs"))
        )
        object.__setattr__(
            self, "logs_dir", _repo_path(os.getenv("TWIT_LOGS_DIR", runtime_root / "logs"))
        )
        object.__setattr__(
            self,
            "screenshots_dir",
            _repo_path(os.getenv("TWIT_SCREENSHOTS_DIR", runtime_root / "screenshots")),
        )
        object.__setattr__(self, "cdp_url", os.getenv("TWIT_CDP_URL", "http://127.0.0.1:9222"))
        object.__setattr__(
            self, "profile_url", os.getenv("TWIT_PROFILE_URL", "https://x.com/pratikredy")
        )
        object.__setattr__(
            self,
            "chrome_profile",
            Path(os.getenv("TWIT_CHROME_PROFILE", str(Path.home() / "x_logged_browser_profile"))).expanduser(),
        )
        object.__setattr__(
            self,
            "chrome_path",
            Path(
                os.getenv(
                    "TWIT_CHROME_PATH",
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                )
            ).expanduser(),
        )


def resolve_path(value: str | Path | None, default: Path) -> Path:
    if value is None:
        return default
    return Path(value).expanduser()
