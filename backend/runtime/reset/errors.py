"""Reset-specific failures that are safe to show to an operator."""


class ResetError(RuntimeError):
    """Raised when a reset safety invariant is not satisfied."""
