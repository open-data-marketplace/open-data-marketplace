"""Deterministic composition and business context for the Data Issue demo."""

from collections import Counter
from dataclasses import dataclass
from random import Random

from scripts.reference_catalog import COUNTRIES

SEED_MARKER = "marketplace-data-issues-v1"
MANIFEST_EVENT = "DEMO_SEED_MANIFEST"
# Retain the established sixty-record scale, with all six stages well represented.
EXPECTED_STATUS = {
    "NEW": 10,
    "TRIAGE": 10,
    "PLANNED": 10,
    "IN_PROGRESS": 12,
    "VERIFICATION": 8,
    "CLOSED": 10,
}
EXPECTED_CATEGORY = {"QUALITY": 60}
EXPECTED_SEVERITY = {"critical": 5, "high": 18, "medium": 25, "low": 12}
EXPECTED_SUBJECT = {
    "data_product": 18,
    "asset": 18,
    "business_term": 12,
    "glossary": 4,
    "data_domain": 4,
    "source_system": 2,
    "use_case": 2,
}
EXPECTED_OUTCOME = {"REMEDIATED": 10}
BASELINE_DISTRIBUTIONS = {
    "status": EXPECTED_STATUS,
    "category": EXPECTED_CATEGORY,
    "severity": EXPECTED_SEVERITY,
    "subject_type": EXPECTED_SUBJECT,
    "outcome": EXPECTED_OUTCOME,
}
DEVIATIONS = [
    "The original sixty-issue cohort is retained unchanged; six issues are appended for each declared country.",
    "Incompatible older cohorts are rejected without rewriting immutable history; use a fresh isolated database for the revised seed.",
    "Ready-for-review imports leave the final resolution summary empty; the legacy submission command still requires a handoff summary.",
    "Discussion uses the supported Data Issue comment target; older catalogue-linked conversations remain untouched.",
]

# These synthetic concerns describe the existing canonical Domains, never operational findings or personal records.
BUSINESS_CONTEXT: dict[str, tuple[str, str, str, str, str, str]] = {
    "customer": (
        "customer servicing",
        "contact preferences",
        "party identifiers",
        "consent decisions",
        "household relationships",
        "customer segments",
    ),
    "finance": (
        "period-end reporting",
        "cost centre coverage",
        "ledger identifiers",
        "reporting periods",
        "trial balance reconciliation",
        "budget comparisons",
    ),
    "hr": (
        "workforce planning",
        "organisation coverage",
        "position identifiers",
        "headcount definitions",
        "organisational changes",
        "workforce movements",
    ),
    "it": (
        "application portfolio planning",
        "component coverage",
        "application identifiers",
        "service ownership",
        "technology lifecycle changes",
        "capability mappings",
    ),
    "re": (
        "reinsurance recovery analysis",
        "treaty coverage",
        "treaty identifiers",
        "cession definitions",
        "recovery allocation",
        "counterparty mappings",
    ),
    "risk": (
        "risk exposure review",
        "exposure coverage",
        "risk identifiers",
        "assessment boundaries",
        "risk aggregation",
        "limit monitoring",
    ),
    "bank": (
        "banking product analysis",
        "account coverage",
        "account identifiers",
        "balance definitions",
        "interest calculation inputs",
        "product mappings",
    ),
    "life": (
        "pension administration analysis",
        "benefit coverage",
        "arrangement identifiers",
        "benefit definitions",
        "contribution reconciliation",
        "retirement projections",
    ),
    "nonlife": (
        "claims portfolio analysis",
        "claim coverage",
        "claim identifiers",
        "incident definitions",
        "claim development",
        "coverage mappings",
    ),
    "int": (
        "cross-country reporting",
        "country coverage",
        "reporting-unit identifiers",
        "local-to-group definitions",
        "country submissions",
        "currency mappings",
    ),
}
BASELINE_DOMAIN_KEYS = tuple(BUSINESS_CONTEXT)

# Concerns use the vocabulary of the canonical Products and their physical tables.
SCENARIOS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    "customer": (
        (
            "Missing party identifiers",
            "COMPLETENESS",
            "migrated party records lack the identifier needed to join customer profiles",
            "restore the authoritative party identifier mapping",
        ),
        (
            "Duplicate household relationships",
            "UNIQUENESS",
            "the same household membership is published more than once after an incremental refresh",
            "deduplicate household membership using the agreed business key",
        ),
        (
            "Conflicting contact preferences",
            "CONSISTENCY",
            "the latest contact preference differs from the retained consent decision",
            "align preference selection with the effective consent decision",
        ),
        (
            "Invalid customer segment values",
            "VALIDITY",
            "retired segment values remain in the current customer classification",
            "replace retired values using the current segment reference",
        ),
        (
            "Delayed consent publication",
            "TIMELINESS",
            "consent changes arrive after the daily permission-aware engagement cut-off",
            "correct incremental extraction and monitor the publication deadline",
        ),
        (
            "Orphaned party roles",
            "INTEGRITY",
            "party roles cannot be matched to an existing customer profile",
            "repair the parent-party lookup before publishing roles",
        ),
    ),
    "finance": (
        (
            "Unreconciled journal balances",
            "ACCURACY",
            "journal totals differ from the retained trial balance for reopened periods",
            "reprocess reopened periods using the authoritative ledger totals",
        ),
        (
            "Missing cost centre assignments",
            "COMPLETENESS",
            "posted journal lines have no cost centre for management reporting",
            "restore cost centre assignments from the approved account mapping",
        ),
        (
            "Duplicate payment instructions",
            "UNIQUENESS",
            "replayed extracts repeat payment instructions in the reporting population",
            "make payment ingestion idempotent by instruction identity",
        ),
        (
            "Inconsistent reporting periods",
            "CONSISTENCY",
            "period boundaries differ between budget and actual reporting",
            "align both calculations with the approved financial calendar",
        ),
        (
            "Late reconciliation refresh",
            "TIMELINESS",
            "reconciliation data is published after the period-end review window",
            "reschedule reconciliation dependencies and monitor completion",
        ),
        (
            "Invalid ledger classifications",
            "VALIDITY",
            "retired ledger classifications remain in reporting records",
            "update the effective-dated ledger classification mapping",
        ),
    ),
    "hr": (
        (
            "Missing position identifiers",
            "COMPLETENESS",
            "employment records cannot be linked to their assigned workforce position",
            "restore position identifiers from the employment source",
        ),
        (
            "Duplicate workforce movements",
            "UNIQUENESS",
            "a replayed movement feed counts transfers more than once",
            "deduplicate workforce movements by effective event identity",
        ),
        (
            "Inconsistent headcount definitions",
            "CONSISTENCY",
            "headcount calculations treat future starters differently across reports",
            "align calculations with the approved effective-date definition",
        ),
        (
            "Stale organisation assignments",
            "TIMELINESS",
            "organisation changes are absent from the latest workforce planning view",
            "refresh organisation dependencies before workforce publication",
        ),
        (
            "Invalid capacity allocations",
            "VALIDITY",
            "capacity allocations exceed the permitted reporting range",
            "validate allocation units before aggregating workforce capacity",
        ),
        (
            "Orphaned employment contracts",
            "INTEGRITY",
            "employment contracts reference positions missing from the workforce view",
            "repair position lookup ordering in the publication pipeline",
        ),
    ),
    "it": (
        (
            "Missing application identifiers",
            "COMPLETENESS",
            "portfolio components lack stable application identifiers",
            "restore identifiers from the authoritative application register",
        ),
        (
            "Duplicate capability mappings",
            "UNIQUENESS",
            "repeated component associations inflate capability coverage",
            "deduplicate component-to-capability associations",
        ),
        (
            "Inconsistent service ownership",
            "CONSISTENCY",
            "service ownership differs between portfolio and service records",
            "align effective service ownership with the agreed source",
        ),
        (
            "Stale technology lifecycle values",
            "TIMELINESS",
            "retirement decisions are absent from the current technology view",
            "refresh lifecycle changes before portfolio publication",
        ),
        (
            "Invalid component classifications",
            "VALIDITY",
            "component classifications contain retired reference values",
            "replace retired values with approved component classifications",
        ),
        (
            "Orphaned application components",
            "INTEGRITY",
            "components refer to applications absent from the portfolio",
            "repair application lookups before publishing components",
        ),
    ),
    "re": (
        (
            "Missing treaty identifiers",
            "COMPLETENESS",
            "recovery allocations lack the agreed treaty reference",
            "restore authoritative treaty mapping in recovery transformations",
        ),
        (
            "Duplicate recovery allocations",
            "UNIQUENESS",
            "replayed recovery entries are counted twice in allocation totals",
            "deduplicate recovery entries using the source allocation key",
        ),
        (
            "Unreconciled cession amounts",
            "ACCURACY",
            "cession totals differ from the treaty administration extract",
            "correct cession aggregation and reprocess the affected periods",
        ),
        (
            "Inconsistent treaty definitions",
            "CONSISTENCY",
            "treaty boundaries are interpreted differently in recovery calculations",
            "align recovery calculations with the agreed treaty scope",
        ),
        (
            "Late recovery publication",
            "TIMELINESS",
            "recovery allocations miss the monthly analyst review window",
            "correct recovery load dependencies and monitor publication",
        ),
        (
            "Orphaned counterparty mappings",
            "INTEGRITY",
            "recovery entries refer to counterparties absent from treaty reference data",
            "repair effective counterparty lookup before recovery publication",
        ),
    ),
    "risk": (
        (
            "Missing exposure identifiers",
            "COMPLETENESS",
            "exposure records cannot be traced to their source risk identity",
            "restore source risk identifiers in exposure transformations",
        ),
        (
            "Duplicate risk assessments",
            "UNIQUENESS",
            "replayed assessments inflate the represented risk population",
            "deduplicate assessments by risk identity and assessment date",
        ),
        (
            "Inconsistent assessment boundaries",
            "CONSISTENCY",
            "risk aggregation includes different assessment periods across outputs",
            "align aggregation with the approved assessment boundary",
        ),
        (
            "Stale limit observations",
            "TIMELINESS",
            "limit monitoring uses observations from the preceding reporting cycle",
            "refresh limit inputs before publishing monitoring results",
        ),
        (
            "Invalid risk classifications",
            "VALIDITY",
            "risk records retain classifications withdrawn from the current taxonomy",
            "update risk classification against the approved taxonomy",
        ),
        (
            "Unreconciled exposure totals",
            "ACCURACY",
            "aggregated exposure differs from the retained source population",
            "correct exposure aggregation and reconcile the affected scope",
        ),
    ),
    "bank": (
        (
            "Missing account identifiers",
            "COMPLETENESS",
            "balance records lack the account identifier required for reconciliation",
            "restore the authoritative account identity mapping",
        ),
        (
            "Duplicate interest entries",
            "UNIQUENESS",
            "replayed interest entries inflate account-level reporting",
            "deduplicate interest entries by source posting identity",
        ),
        (
            "Inconsistent balance definitions",
            "CONSISTENCY",
            "account balances use different treatment of pending postings",
            "align balance calculations with the approved posting definition",
        ),
        (
            "Late account balance refresh",
            "TIMELINESS",
            "the balance view misses the daily banking analysis cut-off",
            "repair balance load ordering and monitor freshness",
        ),
        (
            "Invalid banking product mappings",
            "VALIDITY",
            "account records use retired banking product codes",
            "replace retired codes using effective product reference data",
        ),
        (
            "Unreconciled interest amounts",
            "ACCURACY",
            "reported interest differs from the approved calculation inputs",
            "correct interest calculation units and reprocess affected entries",
        ),
    ),
    "life": (
        (
            "Missing arrangement identifiers",
            "COMPLETENESS",
            "contribution records cannot be linked to a pension arrangement",
            "restore arrangement mapping in contribution transformations",
        ),
        (
            "Duplicate benefit records",
            "UNIQUENESS",
            "replayed benefit changes repeat entries in the pension view",
            "deduplicate benefit changes by source event identity",
        ),
        (
            "Inconsistent benefit definitions",
            "CONSISTENCY",
            "benefit calculations apply different effective-date boundaries",
            "align calculations with the agreed benefit definition",
        ),
        (
            "Late contribution refresh",
            "TIMELINESS",
            "contribution updates miss the pension analysis review window",
            "repair contribution load dependencies and monitor freshness",
        ),
        (
            "Invalid arrangement classifications",
            "VALIDITY",
            "arrangements retain classifications absent from current reference data",
            "correct effective arrangement classification mapping",
        ),
        (
            "Unreconciled contribution totals",
            "ACCURACY",
            "aggregated contributions differ from administration totals",
            "correct contribution aggregation and reconcile affected periods",
        ),
    ),
    "nonlife": (
        (
            "Missing claim identifiers",
            "COMPLETENESS",
            "claim development entries cannot be traced to their originating claim",
            "restore source claim identity in development transformations",
        ),
        (
            "Duplicate claim payments",
            "UNIQUENESS",
            "replayed payment events inflate claim settlement totals",
            "deduplicate claim payments by source payment identity",
        ),
        (
            "Inconsistent incident definitions",
            "CONSISTENCY",
            "incident dates are interpreted differently in claims development",
            "align development calculations with the agreed incident date rule",
        ),
        (
            "Late claims development refresh",
            "TIMELINESS",
            "claim development updates miss the portfolio review cut-off",
            "repair claims load dependencies and monitor publication",
        ),
        (
            "Invalid claim settlement sequencing",
            "VALIDITY",
            "settlement dates precede the recorded incident date",
            "validate settlement sequencing before publishing claim records",
        ),
        (
            "Orphaned coverage mappings",
            "INTEGRITY",
            "claims refer to coverage entries absent from the current coverage view",
            "repair effective coverage lookup in claims transformations",
        ),
    ),
    "int": (
        (
            "Missing reporting-unit identifiers",
            "COMPLETENESS",
            "country submissions lack the group reporting-unit reference",
            "restore authoritative reporting-unit mapping",
        ),
        (
            "Duplicate country submissions",
            "UNIQUENESS",
            "replayed country extracts repeat reporting submissions",
            "deduplicate country submissions by period and submission identity",
        ),
        (
            "Inconsistent local-to-group definitions",
            "CONSISTENCY",
            "local submissions apply different group reporting boundaries",
            "align transformations with the agreed group reporting definition",
        ),
        (
            "Late country reporting refresh",
            "TIMELINESS",
            "country submissions arrive after the group consolidation cut-off",
            "correct submission scheduling and monitor publication deadlines",
        ),
        (
            "Invalid currency classifications",
            "VALIDITY",
            "country reports include currency values outside the approved reference",
            "validate currency mapping against current group reference data",
        ),
        (
            "Unreconciled currency conversions",
            "ACCURACY",
            "converted totals differ from the approved period exchange rates",
            "correct effective exchange-rate selection and reprocess totals",
        ),
    ),
}

# Local concerns use only the six implemented subjects and shared country emphasis.
for country in COUNTRIES:
    BUSINESS_CONTEXT[country.key] = (
        country.emphasis,
        f"{country.anchors[0]} coverage",
        f"{country.anchors[1]} identifiers",
        country.anchors[2],
        f"{country.anchors[3]} reconciliation",
        f"{country.anchors[4]} mappings",
    )
    SCENARIOS[country.key] = tuple(
        (
            f"{country.name} {anchor} {label}",
            dimension,
            f"{anchor} records contain {concern} affecting fictional {country.emphasis}",
            f"{correction} for the affected {anchor} population",
        )
        for anchor, (label, dimension, concern, correction) in zip(
            country.anchors,
            (
                (
                    "completeness exceptions",
                    "COMPLETENESS",
                    "missing governed characteristics",
                    "restore authoritative source values",
                ),
                (
                    "identity exceptions",
                    "UNIQUENESS",
                    "repeated source identifiers",
                    "deduplicate against the agreed source identity",
                ),
                (
                    "mapping exceptions",
                    "VALIDITY",
                    "unresolved source classifications",
                    "review the governed value mapping",
                ),
                (
                    "reconciliation exceptions",
                    "CONSISTENCY",
                    "differences from retained source values",
                    "reconcile the retained evidence and repair the transformation",
                ),
                (
                    "publication delays",
                    "TIMELINESS",
                    "late observations after the reporting cut-off",
                    "repair incremental delivery and verify its timeliness",
                ),
                (
                    "relationship exceptions",
                    "INTEGRITY",
                    "unresolved references to the related business population",
                    "restore the reviewed relationship mapping",
                ),
            ),
            strict=True,
        )
    )


@dataclass(frozen=True)
class IssuePlan:
    index: int
    domain_key: str
    slot: int
    subject_type: str
    category: str
    status: str
    severity: str
    priority: str
    assigned: bool
    suggested: bool
    automated: bool
    blocked: bool
    target: str
    outcome: str | None
    actions: int
    comments: int
    age_days: int
    retry: bool = False

    @property
    def key(self) -> str:
        # Stable technical keys live in manifests; normal human-readable references remain random.
        return f"{self.domain_key}.{self.slot + 1:02d}"


def _pool(counts: dict[str, int], random: Random) -> list[str]:
    # Independent shuffled dimensions keep domains from receiving identical issue templates.
    values = [value for value, count in counts.items() for _ in range(count)]
    random.shuffle(values)
    return values


def _baseline_plan(domain_keys: tuple[str, ...]) -> tuple[IssuePlan, ...]:
    """Keep the original random stream and sixty issue histories unchanged."""
    random = Random(20261028)
    statuses = _pool(BASELINE_DISTRIBUTIONS["status"], random)
    severities = _pool(BASELINE_DISTRIBUTIONS["severity"], random)
    # Reserve Critical for reconciliation or claims-sequencing risks, not routine metadata.
    critical = {1, 24, 48, 57, 55}
    for desired, previous in zip(
        sorted(
            critical - {i for i, value in enumerate(severities) if value == "critical"}
        ),
        sorted(
            {i for i, value in enumerate(severities) if value == "critical"} - critical
        ),
        strict=True,
    ):
        severities[desired], severities[previous] = (
            severities[previous],
            severities[desired],
        )
    # Each Domain gets a monitoring example; two Domains also demonstrate an independent second condition.
    automated: set[int] = set()
    preferred = {
        "IN_PROGRESS": 0,
        "VERIFICATION": 1,
        "PLANNED": 2,
        "TRIAGE": 3,
        "NEW": 4,
    }
    for domain in range(10):
        choices = [i for i in range(domain, 60, 10) if statuses[i] != "CLOSED"]
        automated.add(min(choices, key=lambda i: (preferred[statuses[i]], i)))
    for domain in (0, 5):
        automated.add(
            next(
                i
                for i in range(domain, 60, 10)
                if i not in automated and statuses[i] != "CLOSED"
            )
        )
    remaining_subjects = _pool(
        {**BASELINE_DISTRIBUTIONS["subject_type"], "asset": 6}, random
    )
    outcomes = iter(_pool(BASELINE_DISTRIBUTIONS["outcome"], random))
    new_indices = [i for i, status in enumerate(statuses) if status == "NEW"]
    suggested = set(new_indices[3:8])
    active = [i for i, status in enumerate(statuses) if status == "IN_PROGRESS"]
    blocked = set(active[::3])
    talkative = set(active[:6])
    result = []
    for i, status in enumerate(statuses):
        kind = "asset" if i in automated else remaining_subjects.pop()
        category = "QUALITY"
        outcome = next(outcomes) if status == "CLOSED" else None
        actionable = (
            status in {"PLANNED", "IN_PROGRESS", "VERIFICATION"}
            or outcome == "REMEDIATED"
        )
        actions = 2 + i % 3 if actionable else 0
        comments = (
            0
            if i in new_indices[:3]
            else 1
            if status == "NEW"
            else 2 + 3 * int(i in talkative) + int(status == "VERIFICATION")
        )
        severity = severities[i]
        result.append(
            IssuePlan(
                index=i,
                domain_key=domain_keys[i % 10],
                slot=i // 10,
                subject_type=kind,
                category=category,
                status=status,
                severity=severity,
                priority={
                    "critical": "high",
                    "high": "medium",
                    "medium": "high",
                    "low": "medium",
                }[severity]
                if i % 3 == 0
                else severity,
                assigned=status not in {"NEW", "TRIAGE"},
                suggested=i in suggested,
                automated=i in automated,
                blocked=i in blocked,
                target="none"
                if status in {"NEW", "TRIAGE"}
                else "closed"
                if status == "CLOSED"
                else "overdue"
                if i % 3 == 0
                else "future",
                outcome=outcome,
                actions=actions,
                comments=comments,
                age_days=1 + i % 7 if status == "NEW" else 3 + (i * 17) % 86,
                retry=i == statuses.index("CLOSED"),
            )
        )
    return tuple(result)


def _country_plan(domain_keys: tuple[str, ...]) -> tuple[IssuePlan, ...]:
    """Give every country one deterministic concern in each supported lifecycle stage."""
    result = []
    for domain_index, key in enumerate(domain_keys):
        for slot, status in enumerate(
            ("NEW", "TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION", "CLOSED")
        ):
            result.append(
                IssuePlan(
                    index=60 + domain_index * 6 + slot,
                    domain_key=key,
                    slot=slot,
                    subject_type=(
                        "data_product",
                        "business_term",
                        "glossary",
                        "asset",
                        "use_case",
                        "source_system",
                    )[slot],
                    category="QUALITY",
                    status=status,
                    severity=("medium", "low", "high", "high", "medium", "medium")[
                        slot
                    ],
                    priority=("medium", "low", "high", "high", "medium", "medium")[
                        slot
                    ],
                    assigned=slot >= 2,
                    suggested=slot == 0,
                    automated=slot == 3,
                    blocked=slot == 3 and domain_index % 3 == 0,
                    target="none"
                    if slot < 2
                    else "closed"
                    if slot == 5
                    else "overdue"
                    if slot == 3
                    else "future",
                    outcome="REMEDIATED" if slot == 5 else None,
                    actions=2 + slot % 3 if slot >= 2 else 0,
                    comments=1 if slot == 0 else 3 if slot == 4 else 2,
                    age_days=(3, 10, 21, 45, 55, 70)[slot],
                )
            )
    return tuple(result)


_COUNTRY_PLAN = _country_plan(tuple(country.key for country in COUNTRIES))
EXPECTED_STATUS = dict(
    Counter(BASELINE_DISTRIBUTIONS["status"])
    + Counter(item.status for item in _COUNTRY_PLAN)
)
EXPECTED_CATEGORY = dict(
    Counter(BASELINE_DISTRIBUTIONS["category"])
    + Counter(item.category for item in _COUNTRY_PLAN)
)
EXPECTED_SEVERITY = dict(
    Counter(BASELINE_DISTRIBUTIONS["severity"])
    + Counter(item.severity for item in _COUNTRY_PLAN)
)
EXPECTED_SUBJECT = dict(
    Counter(BASELINE_DISTRIBUTIONS["subject_type"])
    + Counter(item.subject_type for item in _COUNTRY_PLAN)
)
EXPECTED_OUTCOME = dict(
    Counter(BASELINE_DISTRIBUTIONS["outcome"])
    + Counter(item.outcome for item in _COUNTRY_PLAN if item.outcome)
)


def build_plan(domain_keys: tuple[str, ...]) -> tuple[IssuePlan, ...]:
    """Extend the established cohort without resampling any original issue."""
    expected = (*BASELINE_DOMAIN_KEYS, *(country.key for country in COUNTRIES))
    if len(set(domain_keys)) != len(domain_keys) or set(domain_keys) != set(expected):
        raise ValueError(
            "All ten distinct canonical Data Domains and declared countries are required"
        )
    result = (*_baseline_plan(BASELINE_DOMAIN_KEYS), *_COUNTRY_PLAN)
    validate_plan(result)
    return result


def validate_plan(plan: tuple[IssuePlan, ...]) -> None:
    """Fail before database access if composition, routing or lifecycle constraints drift."""
    for field, counts in (
        ("status", EXPECTED_STATUS),
        ("severity", EXPECTED_SEVERITY),
        ("category", EXPECTED_CATEGORY),
        ("subject_type", EXPECTED_SUBJECT),
    ):
        if Counter(getattr(item, field) for item in plan) != counts:
            raise ValueError(f"Incorrect demo {field} distribution")
    if Counter(item.outcome for item in plan if item.outcome) != EXPECTED_OUTCOME:
        raise ValueError("Incorrect demo closure outcomes")
    if len({item.key for item in plan}) != 6 * len(BUSINESS_CONTEXT) or Counter(
        item.domain_key for item in plan
    ) != dict.fromkeys(BUSINESS_CONTEXT, 6):
        raise ValueError("Each canonical Domain must receive six distinct issues")
    if sum(item.assigned for item in plan) != 40 + sum(
        item.assigned for item in _COUNTRY_PLAN
    ) or sum(item.suggested for item in plan) != 5 + sum(
        item.suggested for item in _COUNTRY_PLAN
    ):
        raise ValueError("Incorrect confirmed ownership or suggestion composition")
    if sum(item.automated for item in plan) != 12 + sum(
        item.automated for item in _COUNTRY_PLAN
    ) or sum(item.blocked for item in plan) != 4 + sum(
        item.blocked for item in _COUNTRY_PLAN
    ):
        raise ValueError("Incorrect monitoring or blocking composition")
    if not all(
        2 <= item.actions <= 4 for item in plan if item.status not in {"NEW", "TRIAGE"}
    ) or sum(item.comments for item in plan) != 133 + sum(
        item.comments for item in _COUNTRY_PLAN
    ):
        raise ValueError("Remediation and discussion coverage is incomplete")

    if any(
        item.assigned != (item.status not in {"NEW", "TRIAGE"})
        or item.suggested
        and item.assigned
        for item in plan
    ):
        raise ValueError("Unassigned intake cannot bypass owner-required planning")
    if any(
        item.automated
        and (
            item.subject_type != "asset"
            or item.category != "QUALITY"
            or item.status == "CLOSED"
        )
        for item in plan
    ):
        raise ValueError(
            "Monitoring examples must retain open physical-Asset quality conditions"
        )
    if any(item.target != "none" for item in plan if item.status in {"NEW", "TRIAGE"}):
        raise ValueError("Early-stage issues cannot have an agreed target date")
