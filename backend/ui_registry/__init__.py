"""Enforced append-only UI servant registry."""

from .service import UiRegistryError, active_ui_registry, validate_ui_registry

__all__ = ["UiRegistryError", "active_ui_registry", "validate_ui_registry"]
