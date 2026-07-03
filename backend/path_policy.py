"""Central local path policy for Suite.

Desktop is a transient human inbox. Suite code may reference it for explicit
operator-selected files, but durable source defaults live under Suite data,
main, or work roots.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = ROOT / "data"


def _path_from_env(name: str, default: Path) -> Path:
    return Path(os.environ.get(name, str(default))).expanduser()


DESKTOP_ROOT = _path_from_env("SUITE_DESKTOP_ROOT", Path.home() / "Desktop")
MAIN_ROOT = _path_from_env("SUITE_MAIN_ROOT", DESKTOP_ROOT / "main")
WORK_ROOT = _path_from_env("SUITE_WORK_ROOT", DESKTOP_ROOT / "work")
LIVE_DATA_ROOT = _path_from_env("SUITE_LIVE_DATA_ROOT", ROOT)

MEDIA_INBOX = _path_from_env("SUITE_MEDIA_INBOX", DATA_ROOT / "children" / "media" / "inbox")
MEETING_INBOX = _path_from_env("SUITE_MEETING_INBOX", DATA_ROOT / "children" / "meetings" / "inbox")

PRATIKR_FRONTEND_ROOT = _path_from_env("SUITE_PRATIKR_FRONTEND_ROOT", MAIN_ROOT / "pratikr" / "frontend")
FINANCE_PROVIDER_ROOT = _path_from_env("SUITE_FINANCE_PROVIDER_ROOT", MAIN_ROOT / "statements" / "unionbank_service")
TWIT_PROJECT_ROOT = _path_from_env("SUITE_TWIT_PROJECT_ROOT", MAIN_ROOT / "twit")
XSCRAPIN_ROOT = _path_from_env("SUITE_XSCRAPIN_ROOT", MAIN_ROOT / "xscrapin")
ZAPP_EXTRACTION_ROOT = _path_from_env("SUITE_ZAPP_EXTRACTION_ROOT", WORK_ROOT / "zappextraction")

SWITCHBOARD_TASK_LEDGER_ROOTS = (MAIN_ROOT, WORK_ROOT)


def ensure_inboxes() -> None:
    """Create Suite-owned transient inboxes used by explicit source actions."""
    MEDIA_INBOX.mkdir(parents=True, exist_ok=True)
    MEETING_INBOX.mkdir(parents=True, exist_ok=True)
