"""Curated CDE designations of vocabulary declared by the reference catalogue."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from app.critical_data_elements.enums import CDEStatus, Criticality
from scripts.reference_catalog import CATALOG, COUNTRIES

REFERENCE_DATE = date(2026, 10, 24)


@dataclass(frozen=True)
class Designation:
    # These are source catalogue keys and participant slots, never generated database identities.
    domain: str
    term: str
    justification: str
    business_impact: str
    criticality: Criticality = Criticality.HIGH
    status: CDEStatus = CDEStatus.APPROVED
    enterprise: bool = False
    steward: int = 1
    review_days: int | None = 120
    ordinal: int = 0

    @property
    def glossary(self) -> str:
        # Glossary context disambiguates identically named Terms such as Account Balance.
        matches = [
            g.name
            for g in CATALOG[self.domain]
            if any(name == self.term for name, _ in g.terms)
        ]
        if len(matches) != 1:
            raise ValueError(
                f"CDE seed requires one declared Term: {self.domain}/{self.term}"
            )
        return matches[0]

    @property
    def created_at(self) -> datetime:
        # Stable whole-second history precedes the pinned governance review reference date.
        return datetime(2026, 8, 1, 9) + timedelta(days=self.ordinal)

    @property
    def review_date(self) -> date | None:
        # Relative schedules are deterministic and intentionally do not move on seed reruns.
        return (
            REFERENCE_DATE + timedelta(days=self.review_days)
            if self.review_days is not None
            else None
        )


# Four deliberate choices per domain leave 80% of the source Terms without a domain designation.
DOMAIN_CHOICES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "customer": (
        (
            "Customer Identifier",
            "Customer records must resolve to the same party across servicing channels.",
            "Incorrect identifiers can merge unrelated customers or disclose another customer's information.",
        ),
        (
            "Customer Consent",
            "Permitted uses of customer information depend on accurate, current consent evidence.",
            "Misstated consent can trigger unlawful outreach and undermine privacy controls.",
        ),
        (
            "Communication Preference",
            "Contact teams must use the customer's agreed channel when distributing regulated notices.",
            "Stale preferences can delay mandatory notices or expose information through an unwanted channel.",
        ),
        (
            "Customer Status",
            "The earlier servicing control relied on status classifications; this designation was superseded by identity and consent controls.",
            "Historical status misclassification could have led to inappropriate servicing; the retired designation retains that assessment.",
        ),
    ),
    "finance": (
        (
            "Account Balance",
            "Financial close and reconciliation require a reliable amount for each account and reporting cut-off.",
            "Incorrect balances can misstate financial statements and require costly reconciliation adjustments.",
        ),
        (
            "Ledger Account",
            "Transactions must be posted against the correct ledger classification for consistent statutory accounts.",
            "Misclassified accounts can distort reported positions and obscure reconciliation breaks.",
        ),
        (
            "Accounting Period",
            "Closing controls depend on allocating movements to the appropriate reporting period.",
            "Wrong periods shift profit or liabilities between reporting dates and compromise close sign-off.",
        ),
        (
            "Cost Centre",
            "The earlier management-reporting designation covered cost allocation; governance focus has moved to ledger reconciliation.",
            "Historical allocation errors could distort expense accountability; retirement preserves the original reporting assessment.",
        ),
    ),
    "hr": (
        (
            "Employment Contract",
            "Payroll and employment obligations depend on the applicable contractual arrangement.",
            "Incorrect contract data can cause wrong remuneration or breaches of employment obligations.",
        ),
        (
            "Employee",
            "Workforce administration must consistently distinguish employees from other workers.",
            "Incorrect employee classification can distort workforce reporting and eligibility decisions.",
        ),
        (
            "Working Hours",
            "Agreed working hours underpin remuneration and workforce capacity calculations.",
            "Incorrect hours can misstate pay and create unreliable staffing or employment reports.",
        ),
        (
            "Work Location",
            "A former office-reporting control designated location critical; it has been retired following a narrower payroll governance assessment.",
            "Historic location errors could have affected office-based reporting; the retained record explains the previous control scope.",
        ),
    ),
    "it": (
        (
            "IT Service",
            "Business continuity assessments need a reliable identity for the technology service supporting critical processes.",
            "Unclear service identities can delay incident escalation and recovery of customer-facing operations.",
        ),
        (
            "Application Owner",
            "Every supported application needs an accountable owner for control decisions and remediation.",
            "Missing ownership can leave security exceptions and restoration decisions unresolved.",
        ),
        (
            "Service Availability",
            "Service commitments require a consistently interpreted availability measure.",
            "Inaccurate availability evidence can conceal outages and misrepresent delivery of operational commitments.",
        ),
        (
            "Service Request",
            "An earlier support reporting designation covered request categories; critical governance now focuses on service accountability and availability.",
            "Historic request classification errors could distort support reporting; the retired assessment remains traceable.",
        ),
    ),
    "re": (
        (
            "Reinsurance Contract",
            "Recoveries and retained exposures depend on identifying the applicable contractual arrangement.",
            "Incorrect contract identification can lead to disputed recoveries and unexpected retained losses.",
        ),
        (
            "Reinsurance Recovery",
            "Finance and claims teams need defensible amounts recoverable from reinsurers.",
            "Misstated recoveries can overstate assets and delay collection from counterparties.",
        ),
        (
            "Counterparty Exposure",
            "Reinsurance credit oversight relies on a consistent assessment of exposure to each counterparty.",
            "Understated exposure can conceal concentration risk and weaken counterparty limit decisions.",
        ),
        (
            "Reinsurance Premium",
            "The proposed control would formalize premium reconciliation across ceded arrangements.",
            "Unreconciled premiums can cause settlement disputes and inaccurate treaty performance reporting.",
        ),
    ),
    "risk": (
        (
            "Risk Exposure",
            "Risk decisions require comparable measures of exposure for the assessed portfolio and reporting date.",
            "Understated exposure can drive inappropriate risk acceptance and inaccurate prudential reporting.",
        ),
        (
            "Risk Control",
            "Governance teams must identify the controls relied on to mitigate assessed risks.",
            "Unreliable control records can hide coverage gaps and weaken risk assurance.",
        ),
        (
            "Risk Limit",
            "Escalation and monitoring require an agreed limit against which exposure is assessed.",
            "Wrong limits can suppress required escalation or allow positions beyond agreed tolerance.",
        ),
        (
            "Risk Category",
            "The proposal would align reporting classifications without changing individual risk definitions.",
            "Inconsistent categories can aggregate unrelated risks and obscure management reporting trends.",
        ),
    ),
    "bank": (
        (
            "Account Balance",
            "Banking servicing and settlement depend on an accurate balance for the relevant account and cut-off.",
            "Wrong banking balances can misinform customers and cause incorrect payment or settlement decisions.",
        ),
        (
            "Interest Rate",
            "Loan and savings calculations must apply the contractually relevant rate.",
            "Incorrect rates can miscalculate customer charges or returns and require remediation.",
        ),
        (
            "Principal Amount",
            "Lending exposure and repayment calculations require a reliable outstanding principal basis.",
            "Incorrect principal amounts can distort credit exposure and produce incorrect repayment schedules.",
        ),
        (
            "Bank Account",
            "The proposal establishes account identity as a governed prerequisite for future cross-channel reconciliation.",
            "Unclear account identity can associate movements with the wrong banking relationship.",
        ),
    ),
    "life": (
        (
            "Sum Assured",
            "Claims and policy administration require the agreed amount of insurance cover.",
            "Incorrect sums assured can produce wrong benefits and material customer detriment.",
        ),
        (
            "Pension Entitlement",
            "Retirement administration must preserve the participant's accrued pension rights.",
            "Incorrect entitlement can underpay participants or misstate pension obligations.",
        ),
        (
            "Insurance Premium",
            "Policy servicing must reconcile the premium due under the applicable insurance arrangement.",
            "Incorrect premiums can cause billing disputes or inappropriate lapse decisions.",
        ),
        (
            "Retirement Date",
            "The proposal formalizes the date used to coordinate retirement administration and benefit commencement.",
            "An incorrect date can delay benefit processing or trigger administration at the wrong time.",
        ),
    ),
    "nonlife": (
        (
            "Claim Amount",
            "Claims reserving and settlement require the relevant assessed amount for each claim.",
            "Incorrect claim amounts can misstate reserves and produce inappropriate settlement payments.",
        ),
        (
            "Coverage Limit",
            "Claims decisions must apply the maximum cover specified for the insured event.",
            "Wrong coverage limits can lead to overpayment or failure to honor contractual protection.",
        ),
        (
            "Claim Status",
            "Claims operations need the current processing state to coordinate settlement and open-claim reporting.",
            "Incorrect status can close unresolved claims prematurely or duplicate settlement activity.",
        ),
        (
            "Loss Date",
            "The proposed control would standardize the occurrence date used to assess coverage and reporting periods.",
            "Incorrect loss dates can apply the wrong coverage period and distort claim development analysis.",
        ),
    ),
    "int": (
        (
            "Legal Entity",
            "International reporting must identify the legal entity accountable for each reported position.",
            "Incorrect legal-entity attribution can misstate statutory submissions and group consolidation.",
        ),
        (
            "Exchange Rate",
            "Cross-border reporting needs a consistent conversion rate and valuation context.",
            "Wrong exchange rates can materially distort consolidated amounts and comparisons between countries.",
        ),
        (
            "Country Reporting",
            "Group oversight requires consistent identification of the national reporting activity being consolidated.",
            "Unclear reporting scope can omit a country's submission or double-count local positions.",
        ),
        (
            "Reporting Unit",
            "The proposal formalizes the unit responsible for delivering a defined reporting submission.",
            "Misidentified units can leave reporting responsibilities uncovered or create duplicate submissions.",
        ),
    ),
}

# Anchor terms already exist in each country's ordinary vocabulary.
for country in COUNTRIES:
    DOMAIN_CHOICES[country.key] = tuple(
        (
            term,
            f"{country.name} {country.emphasis} requires a consistently governed interpretation of {term} before local reporting and servicing decisions.",
            f"An unreliable {term} can misdirect {country.name} servicing or reporting decisions and conceal exceptions in the fictional country portfolio.",
        )
        for term in country.anchors[:4]
    )

ENTERPRISE_CHOICES = (
    (
        "customer",
        "Customer Identifier",
        "Cross-domain customer servicing and analytics must reconcile the same customer identity.",
        "Inconsistent enterprise identifiers can join unrelated customer records across business lines.",
    ),
    (
        "finance",
        "Financial Transaction",
        "Group financial controls require a consistent interpretation of economic movements across entities.",
        "Incompatible transaction interpretation can conceal duplicate movements or omissions in consolidation.",
    ),
    (
        "finance",
        "Solvency Ratio",
        "Enterprise prudential oversight depends on a consistently governed solvency measure.",
        "An unreliable solvency ratio can misinform capital decisions and supervisory reporting.",
    ),
    (
        "int",
        "Legal Entity",
        "Enterprise consolidation requires a common legal-entity reference across country operations.",
        "Inconsistent entity references can misattribute group positions and statutory responsibilities.",
    ),
    (
        "risk",
        "Risk Appetite",
        "Enterprise risk oversight needs an agreed statement of the risk the organization is prepared to accept.",
        "Inconsistent appetite interpretation can produce incompatible risk-taking decisions across domains.",
    ),
    (
        "it",
        "Application",
        "Enterprise technology governance must consistently identify the applications supporting business operations.",
        "Duplicate or ambiguous application identities can fragment operational accountability and control evidence.",
    ),
    (
        "hr",
        "Worker",
        "Enterprise workforce reporting needs a consistent population covering employees and other workers.",
        "Inconsistent worker populations can distort group workforce and operational capacity reporting.",
    ),
    (
        "bank",
        "Account Holder",
        "Cross-domain customer and banking controls must distinguish ownership of an account from other party relationships.",
        "Incorrect account-holder attribution can compromise customer due diligence and authorized servicing.",
    ),
)


def designations() -> tuple[Designation, ...]:
    # Lifecycle and participant patterns are pinned to declared source order, with no runtime sampling.
    items: list[Designation] = []
    for domain_index, (domain, choices) in enumerate(DOMAIN_CHOICES.items()):
        if domain in {country.key for country in COUNTRIES}:
            continue
        for slot, (term, reason, impact) in enumerate(choices):
            status = CDEStatus.APPROVED
            if slot == 3:
                status = CDEStatus.RETIRED if domain_index < 4 else CDEStatus.PROPOSED
            elif slot == 2 and domain_index < 2:
                status = CDEStatus.PROPOSED
            items.append(
                Designation(
                    domain,
                    term,
                    reason,
                    impact,
                    (
                        Criticality.CRITICAL,
                        Criticality.HIGH,
                        Criticality.HIGH,
                        Criticality.MEDIUM,
                    )[slot],
                    status,
                    steward=1 + slot,
                )
            )
    for index, (domain, term, reason, impact) in enumerate(ENTERPRISE_CHOICES):
        items.append(
            Designation(
                domain,
                term,
                reason,
                impact,
                (
                    Criticality.CRITICAL,
                    Criticality.HIGH,
                    Criticality.HIGH,
                    Criticality.MEDIUM,
                )[index % 4],
                CDEStatus.PROPOSED if index >= 6 else CDEStatus.APPROVED,
                enterprise=True,
                steward=1 + index % 4,
            )
        )
    # Append countries after all original scopes so baseline timestamps and reviews remain immutable.
    for country in COUNTRIES:
        for slot, (term, reason, impact) in enumerate(DOMAIN_CHOICES[country.key]):
            items.append(
                Designation(
                    country.key,
                    term,
                    reason,
                    impact,
                    (
                        Criticality.CRITICAL,
                        Criticality.HIGH,
                        Criticality.HIGH,
                        Criticality.MEDIUM,
                    )[slot],
                    CDEStatus.PROPOSED if slot == 3 else CDEStatus.APPROVED,
                    steward=1 + slot,
                )
            )
    schedule = (-14, 14, 90, 180, 210, 120, 30, None)
    return tuple(
        replace(item, ordinal=index, review_days=schedule[index % len(schedule)])
        for index, item in enumerate(items)
    )


def validate_definitions() -> None:
    # A renamed source Term is a broken dependency, not permission to manufacture replacement vocabulary.
    plan = designations()
    identities = [
        (item.domain, item.glossary, item.term, item.enterprise) for item in plan
    ]
    if len(identities) != len(set(identities)) or set(DOMAIN_CHOICES) != set(CATALOG):
        raise ValueError(
            "CDE seed contains duplicate scopes or incomplete source-domain coverage"
        )
