"""Production PostgreSQL collector framework for Suite source lanes."""

from .contracts import (
    CollectorBatch,
    CollectorContractError,
    CollectorResult,
    NormalizedRecord,
    ProviderError,
)
from .providers import FakeProvider, FixtureProvider, LocalJsonProvider, UnconfiguredProvider
from .service import preflight_collector, run_collector

__all__ = [
    "CollectorBatch",
    "CollectorContractError",
    "CollectorResult",
    "FakeProvider",
    "FixtureProvider",
    "LocalJsonProvider",
    "NormalizedRecord",
    "ProviderError",
    "UnconfiguredProvider",
    "preflight_collector",
    "run_collector",
]
