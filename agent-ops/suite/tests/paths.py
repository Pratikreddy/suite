from __future__ import annotations

from pathlib import Path


def contract_path(name: str) -> Path:
    root = Path(__file__).resolve().parents[3]
    for folder in ("agent-ops", "switchboard", "palimpsest"):
        candidate = root / folder / "suite" / "core" / "contracts" / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(name)
