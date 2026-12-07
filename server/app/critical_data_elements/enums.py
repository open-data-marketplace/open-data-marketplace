"""Governance vocabulary shared by CDE persistence and API contracts."""

from enum import StrEnum


class Criticality(StrEnum):
    # Criticality records the assessed importance rather than duplicating term meaning.
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class CDEStatus(StrEnum):
    # Reactivation starts a new proposal; it never reinstates an earlier approval.
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    RETIRED = "RETIRED"
