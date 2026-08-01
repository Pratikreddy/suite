"""Isolated, default-deny Suite API v2."""

from .app import create_app
from .config import ApiConfig

__all__ = ["ApiConfig", "create_app"]
