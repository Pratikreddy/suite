"""PostgreSQL-first Agent Ops domain and reproducible consumption builds.

Agent Ops durable truth lives in the singular ``agentops`` table.  Files made
by this package are disposable consumption artifacts and must never be read
back as source data.
"""

from .models import AgentOpsCreateRequest, AgentOpsEntry, BuildResult, OutputSpec

__all__ = ["AgentOpsCreateRequest", "AgentOpsEntry", "BuildResult", "OutputSpec"]
