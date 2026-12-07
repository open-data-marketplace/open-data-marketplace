"""Manual strategic assessments are independent of individual Business Value benefits."""

from enum import StrEnum
from typing import Literal


class StrategicImportance(StrEnum):
    # Importance describes business criticality, never a calculation from financial estimates.
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class StrategicDriverCode(StrEnum):
    # These controlled motivations are not free-form Tags or Business Value categories.
    REGULATORY_COMPLIANCE = "regulatory_compliance"
    OPERATIONAL_RESILIENCE = "operational_resilience"
    FINANCIAL_PERFORMANCE = "financial_performance"
    CUSTOMER_EXPERIENCE = "customer_experience"
    RISK_MANAGEMENT = "risk_management"
    STRATEGIC_TRANSFORMATION = "strategic_transformation"
    COMPETITIVE_ADVANTAGE = "competitive_advantage"


StrategicImportanceFilter = Literal["critical", "high", "medium", "low", "unclassified"]
STRATEGIC_FIELDS = frozenset(
    {"strategic_importance", "strategic_drivers", "strategic_justification"}
)
DRIVERS = (
    (StrategicDriverCode.REGULATORY_COMPLIANCE, "Regulatory & Compliance"),
    (StrategicDriverCode.OPERATIONAL_RESILIENCE, "Operational Resilience"),
    (StrategicDriverCode.FINANCIAL_PERFORMANCE, "Financial Performance"),
    (StrategicDriverCode.CUSTOMER_EXPERIENCE, "Customer Experience"),
    (StrategicDriverCode.RISK_MANAGEMENT, "Risk Management"),
    (StrategicDriverCode.STRATEGIC_TRANSFORMATION, "Strategic Transformation"),
    (StrategicDriverCode.COMPETITIVE_ADVANTAGE, "Competitive Advantage"),
)
JUSTIFICATION_CHECK = "strategic_importance NOT IN ('critical', 'high') OR (strategic_justification IS NOT NULL AND REGEXP_LIKE(strategic_justification COLLATE \"C\", '[^[:space:]]'))"
DRIVER_CODE_CHECK = (
    "code IN (" + ",".join(f"'{code.value}'" for code in StrategicDriverCode) + ")"
)
