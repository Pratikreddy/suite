"""Switchboard framework package."""

from pathlib import Path

__all__ = ["__version__"]

__version__ = "1.12.9"

_suite_namespace_root = str(Path(__file__).resolve().parents[1])
if _suite_namespace_root not in __path__:
    __path__.append(_suite_namespace_root)
