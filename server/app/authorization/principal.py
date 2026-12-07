"""Authenticated callers carry their own authority independently of credential issuers."""

from dataclasses import dataclass
from typing import Literal

from app.users.model import User

AgentRole = Literal["reader", "steward", "lead_data_steward"]


@dataclass(frozen=True)
class AgentPrincipal:
    # Agents never acquire a User identity, administrator role or personal ownership rights.
    agent_id: int
    credential_id: int
    name: str
    domain_id: int
    domain_role: AgentRole
    permissions: frozenset[str]


Principal = User | AgentPrincipal


@dataclass(frozen=True)
class ApplicationPrincipal:
    # Applications carry only explicit application-operation grants; they are neither people nor MCP agents.
    application_id: int
    credential_id: int
    name: str
    domain_id: int
    permissions: frozenset[str]


PublicationPrincipal = Principal | ApplicationPrincipal
