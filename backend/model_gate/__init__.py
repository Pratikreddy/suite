"""Production model-output gate.

Model calls create immutable PostgreSQL receipts.  Review transitions are
append-only, and only an accepted receipt may be projected into Palimpsest.
"""

from .contracts import ModelGateRunRequest, ModelGateValidationError
from .providers import FakeProvider, ModelProvider, ProviderResult

__all__ = [
    "FakeProvider",
    "ModelGateRunRequest",
    "ModelGateValidationError",
    "ModelProvider",
    "ProviderResult",
]
