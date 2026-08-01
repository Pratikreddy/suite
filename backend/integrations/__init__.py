"""Father-only generated consumption integrations.

Obsidian and pratikr.com are disposable read models.  Neither module reads a
typed Child table or writes business truth outside PostgreSQL/Palimpsest.
"""

from .contracts import (
    IntegrationConflict,
    IntegrationContractError,
    ObsidianVaultConfig,
    PratikrBundleConfig,
)

__all__ = [
    "IntegrationConflict",
    "IntegrationContractError",
    "ObsidianVaultConfig",
    "PratikrBundleConfig",
]
