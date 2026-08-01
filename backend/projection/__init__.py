"""Mother -> typed Child -> Father projection and relationship contracts."""

from .contracts import (
    AdminChildRead,
    AdminReadContext,
    ChildIdentity,
    DeterminismError,
    FatherProjection,
    PrivacyBoundaryError,
    ProjectResult,
    ProjectionContractError,
    RelationshipCandidate,
    RelationshipResult,
    StaleVersionError,
)
from .service import (
    insert_relationship,
    project_child,
    read_child_admin,
    read_father,
    read_relationships,
)

__all__ = [
    "AdminChildRead",
    "AdminReadContext",
    "ChildIdentity",
    "DeterminismError",
    "FatherProjection",
    "PrivacyBoundaryError",
    "ProjectResult",
    "ProjectionContractError",
    "RelationshipCandidate",
    "RelationshipResult",
    "StaleVersionError",
    "insert_relationship",
    "project_child",
    "read_child_admin",
    "read_father",
    "read_relationships",
]
