"""Independent agent identity opting into the explicitly granted Issue API policy."""

from dataclasses import dataclass

from app.authorization.principal import AgentPrincipal


@dataclass(frozen=True)
class IssueAgentPrincipal(AgentPrincipal):
    """Keep agent attribution while separating new API-policy operations from legacy Issue grants."""
