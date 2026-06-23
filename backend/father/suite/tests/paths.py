from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
CONTRACT_DIRS = (
    ROOT / "backend" / "father" / "suite" / "core" / "contracts",
    ROOT / "switchboard" / "suite" / "core" / "contracts",
)


def contract_path(name: str) -> Path:
    for directory in CONTRACT_DIRS:
        path = directory / name
        if path.exists():
            return path
    raise FileNotFoundError(f"unknown contract: {name}")
