"""Synthetic monitoring profiles and evidence, not organizational assessments."""

from dataclasses import dataclass
from decimal import Decimal

from app.data_quality.model import (
    DataQualityCheckSeverity,
    DataQualityCheckStatus,
    DataQualityResultOutcome,
)
from scripts.reference_catalog import COUNTRIES
from scripts.seed_dap_technical_assets import ColumnDefinition


@dataclass(frozen=True)
class DomainQualityProfile:
    tier: str
    check_counts: tuple[int, ...]
    scenarios: tuple[str, ...]
    history_steps: tuple[int, ...]


MATURE_HISTORY = tuple(range(10))
MEDIUM_HISTORY = (0, 2, 4, 6, 8, 9)
SPARSE_HISTORY = (0, 3, 6, 9)
HISTORY_OFFSETS = (0, 14, 28, 42, 56, 70, 77, 84, 87, 89)
HIGH_SCENARIOS = (
    "stable_high",
    "improving",
    "stable_high",
    "amber",
    "stable_high",
    "stable_high",
    "amber",
    "stable_high",
    "improving",
    "stable_high",
    "stable_high",
)
MEDIUM_SCENARIOS = (
    "improving",
    "amber",
    "declining",
    "critical_failure",
    "coverage_improving",
    "unknown",
    "volatile",
)
DOMAIN_DQ_PROFILES = {
    "finance": DomainQualityProfile(
        "high",
        (10, 9, 8, 7, 6, 5, 4, 8, 7, 6, 5),
        HIGH_SCENARIOS,
        MATURE_HISTORY,
    ),
    "bank": DomainQualityProfile(
        "high",
        (10, 8, 7, 6, 5, 4, 6),
        HIGH_SCENARIOS[:7],
        MATURE_HISTORY,
    ),
    "life": DomainQualityProfile(
        "medium_high",
        (8, 7, 6, 5, 4, 6, 5, 7, 4),
        HIGH_SCENARIOS[:9],
        MATURE_HISTORY,
    ),
    "nonlife": DomainQualityProfile(
        "medium_high",
        (8, 7, 6, 5, 4, 6, 5, 7, 4),
        HIGH_SCENARIOS[:9],
        MATURE_HISTORY,
    ),
    "customer": DomainQualityProfile(
        "medium",
        (6, 5, 4, 3, 2, 4, 3),
        MEDIUM_SCENARIOS,
        MEDIUM_HISTORY,
    ),
    "risk": DomainQualityProfile(
        "medium",
        (6, 5, 4, 3, 2, 4, 3),
        MEDIUM_SCENARIOS,
        MEDIUM_HISTORY,
    ),
    "re": DomainQualityProfile(
        "medium",
        (6, 5, 4, 3, 2, 4),
        MEDIUM_SCENARIOS[:6],
        MEDIUM_HISTORY,
    ),
    "hr": DomainQualityProfile(
        "low",
        (3, 2, 1),
        ("poor", "unknown", "execution_error"),
        SPARSE_HISTORY,
    ),
    "it": DomainQualityProfile(
        "low",
        (3, 2, 2, 1),
        ("poor", "stale", "cancelled", "critical_failure"),
        SPARSE_HISTORY,
    ),
    "int": DomainQualityProfile(
        "low",
        (3, 2, 1, 2),
        ("unknown", "execution_error", "declining", "critical_failure"),
        SPARSE_HISTORY,
    ),
}

# Country profiles are fictional operational demonstrations, never country assessments.
_COUNTRY_SCENARIOS = {
    "be": (
        "stable_high",
        "stable_high",
        "stable_high",
        "stable_high",
        "improving",
        "stable_high",
    ),
    "cz": (
        "stable_high",
        "improving",
        "amber",
        "stable_high",
        "coverage_improving",
        "stable_high",
    ),
    "gr": ("declining", "unknown", "coverage_improving", "unknown", "stale", "amber"),
    "hu": (
        "recovering",
        "recovering",
        "coverage_improving",
        "stable_high",
        "amber",
        "stable_high",
    ),
    "pl": ("volatile", "amber", "amber", "volatile", "stable_high", "declining"),
    "ro": (
        "remediated",
        "remediated",
        "improving",
        "amber",
        "coverage_improving",
        "stable_high",
    ),
    "sk": (
        "stable_high",
        "stable_high",
        "match_exceptions",
        "stable_high",
        "amber",
        "stable_high",
    ),
    "es": (
        "stable_high",
        "stable_high",
        "stable_high",
        "stable_high",
        "stable_high",
        "ingestion_gaps",
    ),
}
for country in COUNTRIES:
    DOMAIN_DQ_PROFILES[country.key] = DomainQualityProfile(
        "high" if country.key in {"be", "sk", "es"} else "medium_high",
        (4,) * 6,
        _COUNTRY_SCENARIOS[country.key],
        MATURE_HISTORY,
    )


@dataclass(frozen=True)
class RuleSpec:
    key: str
    name: str
    check_type: str
    definition: str
    severity: DataQualityCheckSeverity
    weight: Decimal
    status: DataQualityCheckStatus = "active"


def selected_indices(total: int, monitored: int) -> tuple[int, ...]:
    """Spread monitoring across the table inventory rather than just one Product."""
    if not 1 < monitored < total:
        raise ValueError("Monitoring must cover multiple tables and leave gaps.")
    return tuple(
        round(index * (total - 1) / (monitored - 1)) for index in range(monitored)
    )


def _label(name: str) -> str:
    """Use recognizable technical subject names in business-readable rule labels."""
    return name.replace("_id", "_identifier").replace("_", " ").title()


def rule_specs(
    table_name: str,
    columns: tuple[ColumnDefinition, ...],
    count: int,
    scenario: str,
) -> tuple[RuleSpec, ...]:
    """Build controls only for actual seeded fields, with stable rule identities."""
    identifier = columns[0].name
    rules = [
        RuleSpec(
            "identifier_present",
            f"{_label(identifier)} Must Be Present",
            "completeness",
            f"{identifier} must be present on every {table_name} record.",
            "critical" if scenario == "critical_failure" else "high",
            # A modest weight lets the demo expose the critical-failure RAG override.
            Decimal("0.25") if scenario == "critical_failure" else Decimal("2.00"),
        ),
        RuleSpec(
            "identifier_unique",
            f"{_label(identifier)} Must Be Unique",
            "uniqueness",
            f"No duplicate {identifier} values may occur in {table_name}.",
            "high",
            Decimal("1.50"),
        ),
    ]
    for index, column in enumerate(columns[1:7]):
        rules.append(
            RuleSpec(
                f"{column.name}_present",
                f"{_label(table_name)} {_label(column.name)} Must Be Present",
                "completeness",
                f"{column.name} must be populated for monitored {table_name} records.",
                "medium" if index % 2 == 0 else "low",
                Decimal("1.00") if index % 2 == 0 else Decimal("1.25"),
            )
        )
    rules.extend(
        (
            RuleSpec(
                "observation_freshness",
                f"{_label(table_name)} Observation Must Be Timely",
                "freshness",
                f"The latest {table_name} observation must be no more than 24 hours old.",
                "medium",
                Decimal("1.00"),
            ),
            RuleSpec(
                "identifier_positive",
                f"{_label(identifier)} Must Be Positive",
                "range",
                f"{identifier} must be a positive technical identifier.",
                "low",
                Decimal("0.75"),
            ),
        )
    )
    if not 1 <= count <= len(rules):
        raise ValueError("The requested check count exceeds the supported field rules.")
    return tuple(rules[:count])


def history_outcome(scenario: str, step: int, rule: int) -> DataQualityResultOutcome:
    """Supply changing evidence; production policy, not this plan, computes scores."""
    if scenario == "recovering":
        return "fail" if step < 4 and rule % 2 == 0 else "pass"
    if scenario == "remediated":
        return "fail" if 3 <= step < 8 and rule % 2 == 0 else "pass"
    if scenario == "match_exceptions":
        return "fail" if step >= 6 and rule == 1 else "pass"
    if scenario == "ingestion_gaps":
        return "fail" if step in {3, 7} and rule == 0 else "pass"
    if scenario == "execution_error":
        return "error" if step == 9 else "pass"
    if scenario in {"unknown", "stale", "cancelled", "stable_high"}:
        return "pass"
    if scenario == "critical_failure":
        return "fail" if step >= 6 and rule == 0 else "pass"
    if scenario == "poor":
        return "fail" if rule % 2 == 0 else "warn"
    if scenario == "improving":
        return "fail" if step < 3 and rule % 2 == 0 else "warn" if step < 6 else "pass"
    if scenario == "declining":
        return "pass" if step < 4 else "warn" if step < 7 or rule % 2 else "fail"
    if scenario == "amber":
        return "warn" if rule == 0 else "pass"
    if scenario == "volatile":
        return ("pass", "fail", "pass", "warn", "pass")[step % 5]
    if scenario == "coverage_improving":
        return "pass"
    raise ValueError(f"Unknown demo history scenario {scenario!r}.")


def has_evidence(scenario: str, step: int, rule: int, count: int) -> bool:
    """Keep absent and stale observations distinct from poor-quality observations."""
    if scenario == "ingestion_gaps":
        return step not in {2, 5, 8}
    if scenario == "unknown":
        return rule != count - 1 and step < 9
    if scenario == "stale":
        return step < 8
    if scenario == "coverage_improving" and step < 4:
        return rule < max(1, count // 2)
    return True
