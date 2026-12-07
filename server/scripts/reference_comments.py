"""Deterministic, source-defined conversations for the existing demo catalogue."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256

from app.comments.schemas import CommentCreate
from app.tags.entity_types import TagEntityType
from scripts.reference_catalog import CATALOG
from scripts.reference_data_products import PRODUCTS
from scripts.reference_use_cases import USE_CASES
from scripts.seed_unity_catalog_demo import SCHEMAS


@dataclass(frozen=True)
class Message:
    # Author/moderator slots refer to the existing owner, lead and four Stewards, never database IDs.
    key: str
    author: int
    body: str
    parent: str | None = None
    minutes: int = 0
    previous_body: str | None = None
    moderator: int | None = None


@dataclass(frozen=True)
class Conversation:
    # Scope and name match the natural identifiers already used by the shared Tag seed resolver.
    key: str
    entity_type: TagEntityType
    scope: tuple[str, ...]
    name: str
    author_domain: str
    messages: tuple[Message, ...]

    def created_at(self, message: Message) -> datetime:
        # Stable whole-second anchors do not shift when new targets are added.
        minute = int(
            sha256(("marketplace-comments-v1:" + self.key).encode()).hexdigest()[:12],
            16,
        ) % (12 * 24 * 60)
        return datetime(2026, 10, 1, 8) + timedelta(minutes=minute + message.minutes)


PRODUCT_DIALOGUES = {
    "customer.customer_profile": (
        "Which customer identifier should a new consumer use when combining this profile with interactions?",
        "Use Customer Identifier as the business join concept. Confirm the supplied identifier mapping during onboarding; names and email addresses are not stable keys.",
    ),
    "customer.customer_interactions": (
        "Does this product distinguish a servicing contact from permission to send a marketing message?",
        "Yes. Interpret an interaction separately from Customer Consent and Communication Preference; a past contact alone does not establish marketing permission.",
    ),
    "finance.financial_accounting": (
        "Which accounting period should consumers use when reconciling balances to the general ledger?",
        "Reconcile by the agreed Accounting Period and Ledger Account. Confirm the close-calendar cut-off before comparing preliminary and closed-period totals.",
    ),
    "risk.enterprise_risk": (
        "Can consumers compare risk indicators across reporting periods without retaining the assessment context?",
        "Keep the assessment date, measure definition and applicable Risk Appetite alongside each indicator. A changed measure definition can make a trend misleading.",
    ),
    "life.pension_participants": (
        "What should an onboarding team check before using participant information in retirement-planning analytics?",
        "Agree the intended use and minimum participant attributes with the domain owner. Review access and handling of Pension Entitlement information before distributing extracts.",
    ),
    "nonlife.claims": (
        "What quality expectations should we agree before using claim amounts for settlement analysis?",
        "Check completeness of Claim Amount and Claim Status, and separate open estimates from settled amounts. Record the reconciliation rule in the consumer agreement.",
    ),
}
CASE_DIALOGUES = {
    "Customer 360 View": (
        "Which data dependency should we confirm before presenting a single customer view?",
        "Confirm the Customer Identifier mapping and document how conflicting source records are resolved. A consolidated view must still retain its source context.",
    ),
    "Customer Consent Monitoring": (
        "What evidence would show that consent monitoring is working?",
        "Track uses inconsistent with recorded choices and review exceptions with the owner. Agree the observation window before interpreting a reduction as an improvement.",
    ),
    "Group Financial Reporting": (
        "How should the reporting team agree success criteria for the first delivery?",
        "Start with reconciled financial results for a defined Accounting Period, plus an agreed exception list. Timeliness and financial accuracy need separate acceptance checks.",
    ),
    "Financial Close Control": (
        "Which implementation dependency could delay close-control checks?",
        "The agreed close calendar and ledger reconciliation rules must be available first. Keep unresolved control exceptions visible rather than treating missing inputs as a pass.",
    ),
    "Strategic Workforce Planning": (
        "Can we start workforce planning with aggregated positions rather than employee-level details?",
        "Use the least detailed information that answers the planning question. Confirm which comparisons actually require Employment Contract or Work Assignment context.",
    ),
    "IT Service Reliability": (
        "What should the service team measure before claiming improved reliability?",
        "Agree the Service Availability definition and observation period, then retain incident context. A lower incident count alone does not establish better availability.",
    ),
    "Counterparty Exposure Monitoring": (
        "Which reference must remain consistent when combining counterparty exposures?",
        "Agree the Counterparty identity and exposure date across inputs. Document which positions are included before escalating a threshold breach.",
    ),
    "Predictive Risk Analytics": (
        "What business success criterion should accompany the predictive model evaluation?",
        "Agree how risk reviewers will use an alert and measure false positives alongside missed events. Keep historical assessment context separate from future outcomes.",
    ),
    "Mortgage Credit Risk Monitoring": (
        "Which mortgage data needs validation before the monitoring rules can be assessed?",
        "Confirm the Credit Assessment date and the meaning of Loan-to-Value Ratio. A refreshed collateral value should not silently change the interpretation of an older assessment.",
    ),
    "Pension Participant Insights": (
        "How do we distinguish useful participant insights from unnecessary collection of personal detail?",
        "Tie each requested attribute to a documented planning question and review aggregated alternatives with the domain owner.",
    ),
    "Claims Triage": (
        "What outcome should operations use to evaluate triage improvements?",
        "Agree a review interval and compare routing accuracy with handling effort. Keep claim complexity visible so a changing case mix does not distort the result.",
    ),
    "Claims Fraud Detection": (
        "Who should review an alert before a claim is treated differently?",
        "A qualified claims reviewer should assess the supporting evidence. The alert is a prioritisation signal, not a conclusion about the claimant.",
    ),
    "Country Regulatory Reporting": (
        "Which country-level dependency must be agreed before reporting can be compared?",
        "Confirm Local Regulation, the reporting calendar and the relevant Local Currency rules. Record country-specific exceptions instead of assuming one group definition fits every filing.",
    ),
    "International Data Governance Monitoring": (
        "What evidence should count as a resolved governance exception?",
        "Agree the responsible Local Data Domain and retain the decision and supporting definition. Closing a task without resolving the meaning of the data is insufficient.",
    ),
}

# Five named concepts in each source-defined domain keep most vocabulary discussions empty.
TERM_DIALOGUES = {
    "customer": (
        (
            "Customer",
            "Does Customer include a prospect who has not taken a product?",
            "Customer denotes a party holding or receiving a product or service. Keep Prospect separate until that relationship exists.",
        ),
        (
            "Customer Identifier",
            "Should a technical source key automatically be called the Customer Identifier?",
            "Document its scope first. A source-local key may identify a record without being the business identifier used across customer processes.",
        ),
        (
            "Customer Consent",
            "Is Customer Consent interchangeable with Communication Preference?",
            "No. Consent records an expressed permission; a communication preference describes a choice of channel or treatment. Check the purpose before combining them.",
        ),
        (
            "Customer Segment",
            "Should the segment definition include the criteria and effective period?",
            "Keep the segment meaning stable and record the assignment criteria and effective period with its use. Segment membership may change over time.",
        ),
        (
            "Customer Journey",
            "How is a Customer Journey different from an individual interaction?",
            "A journey describes a sequence or experience across contacts. A single Customer Interaction can contribute to more than one journey.",
        ),
    ),
    "finance": (
        (
            "Accounting Period",
            "Can an accounting period be assumed to match a calendar month?",
            "Use the agreed financial calendar. Period boundaries and adjustments need explicit interpretation rather than a calendar-month assumption.",
        ),
        (
            "Account Balance",
            "Which date should accompany an Account Balance in reporting?",
            "State the balance date and the applicable Ledger Account context. A balance without its point in time cannot be reconciled reliably.",
        ),
        (
            "Solvency Ratio",
            "Should the ratio definition identify the regulatory basis?",
            "Yes. Retain the applicable basis and assessment date so readers do not compare ratios calculated under different requirements.",
        ),
        (
            "Reserve",
            "Should an estimate be labelled a Reserve before its financial treatment is agreed?",
            "Clarify the financial purpose and recognition basis with the owner. Keep the estimate and its accepted accounting treatment distinguishable.",
        ),
        (
            "Financial Result",
            "How should consumers distinguish a forecast from the Financial Result?",
            "Label Forecast separately and state the reporting period. The Financial Result describes the recognised outcome under the agreed reporting basis.",
        ),
    ),
    "hr": (
        (
            "Worker",
            "Does Worker cover people outside an employment contract?",
            "Worker is the broader concept. Use Employee when the employment relationship is specifically intended and retain the relevant contract context.",
        ),
        (
            "Employee",
            "Should a person with several assignments appear as several Employees?",
            "Keep the person identity separate from Work Assignment. Counting assignments as employees can distort workforce measures.",
        ),
        (
            "Employment Contract",
            "Where should the effective period of an Employment Contract be interpreted?",
            "Retain the contract effective dates and distinguish them from the dates of individual Work Assignments.",
        ),
        (
            "Absence",
            "Is every non-working hour an Absence under this definition?",
            "Confirm the applicable workforce policy before aggregating. Absence and planned Working Hours are related but not interchangeable.",
        ),
        (
            "Reward",
            "Should Reward be used as a synonym for salary?",
            "Reward is broader than one pay component. State the included components and use the minimum personal detail required for the analysis.",
        ),
    ),
    "it": (
        (
            "Application",
            "Does Application refer to the business-facing solution or every deployed component?",
            "Keep Application separate from Application Component. Describe the business-facing boundary before counting technical deployments.",
        ),
        (
            "IT Service",
            "How is an IT Service different from a Service Offering?",
            "The service describes the capability provided; an offering specifies a particular way consumers receive it.",
        ),
        (
            "Service Availability",
            "Should planned maintenance be excluded from Service Availability automatically?",
            "Agree the measurement window and exclusions explicitly. Different maintenance treatment makes availability figures incomparable.",
        ),
        (
            "IT Incident",
            "When should a recurring incident become an IT Problem?",
            "An incident describes a disruption; a problem concerns the underlying cause. Repetition alone does not replace investigation of that cause.",
        ),
        (
            "Configuration Item",
            "Does every discovered technical asset need to be treated as a Configuration Item?",
            "Confirm the operational management boundary first. Discovery alone does not establish that the item is managed under configuration control.",
        ),
    ),
    "re": (
        (
            "Reinsurance Treaty",
            "How should a treaty be distinguished from a single reinsurance placement?",
            "State the contractual coverage arrangement and keep Facultative Reinsurance separate where the agreement applies to an individual risk.",
        ),
        (
            "Cession",
            "Does Cession represent the transfer or the retained part of a risk?",
            "Cession concerns the portion passed to the reinsurer. Retention describes the portion kept by the ceding company.",
        ),
        (
            "Reinsurance Recovery",
            "Should an expected recovery be treated as a received payment?",
            "Keep the entitlement or expected recovery separate from cash receipt. Record the claim and settlement context used in reporting.",
        ),
        (
            "Counterparty Exposure",
            "Which counterparty relationship should be included in an exposure total?",
            "Agree the contractual scope, valuation basis and assessment date before aggregating. A shared name is insufficient evidence of a common exposure.",
        ),
        (
            "Reinsurance Reserve",
            "Can reserve estimates be compared without an assessment date?",
            "Retain the assessment date and calculation basis. Changes in the estimate should remain distinguishable from changes in underlying coverage.",
        ),
    ),
    "risk": (
        (
            "Risk Appetite",
            "How is Risk Appetite different from Risk Tolerance?",
            "Appetite describes the level of risk the organisation is willing to accept; tolerance describes acceptable variation or limits around that position.",
        ),
        (
            "Risk Control",
            "Should a documented control be assumed effective?",
            "Keep the control definition separate from the result of a Control Assessment. Existence alone does not demonstrate effectiveness.",
        ),
        (
            "Risk Indicator",
            "Does an indicator threshold establish that a risk event occurred?",
            "A threshold is a signal for assessment. Record the measure, period and review decision before treating it as evidence of an event.",
        ),
        (
            "Residual Risk",
            "What context must accompany a Residual Risk assessment?",
            "State the assessed controls and the assessment date. Residual risk cannot be interpreted independently of the controls taken into account.",
        ),
        (
            "Fraud Risk",
            "Should a suspicious pattern be described as confirmed fraud?",
            "No. Keep the possibility of fraud distinct from a concluded investigation and retain the basis for review.",
        ),
    ),
    "bank": (
        (
            "Borrower",
            "Can a borrower be assumed to be the only account holder?",
            "Use the contractual borrowing relationship. Account Holder describes a different relationship and may involve other parties.",
        ),
        (
            "Mortgage Loan",
            "Should the mortgage loan and its contract use the same business concept?",
            "Keep the loan obligation distinct from the Mortgage Contract that records its terms.",
        ),
        (
            "Credit Assessment",
            "Should an older Credit Assessment be interpreted using current inputs?",
            "Retain the assessment date and the information used at that time. A new assessment is a separate decision context.",
        ),
        (
            "Loan-to-Value Ratio",
            "Which collateral value should be used when interpreting this ratio?",
            "State the valuation date and accepted collateral basis. A ratio without that context may not support a meaningful comparison.",
        ),
        (
            "Payment Instruction",
            "Does a Payment Instruction mean a Payment was completed?",
            "An instruction requests an action. Completion and settlement need separate evidence in the Payment context.",
        ),
    ),
    "life": (
        (
            "Policyholder",
            "Is the Policyholder always the Insured Person?",
            "No. Keep the contractual holder separate from the person whose life is insured.",
        ),
        (
            "Beneficiary",
            "Should the beneficiary be assumed to remain unchanged throughout a policy?",
            "Retain the applicable nomination and effective period rather than treating the relationship as timeless.",
        ),
        (
            "Pension Participant",
            "Can participant counts be compared without the scheme context?",
            "State the Pension Scheme and relevant membership status when comparing participant measures.",
        ),
        (
            "Pension Entitlement",
            "How does Pension Entitlement differ from a paid Pension Benefit?",
            "Entitlement describes the accrued or expected right; a benefit describes the payment or provision under the scheme rules.",
        ),
        (
            "Retirement Date",
            "Should a planned retirement date be reported as an actual event?",
            "Label planned and actual dates distinctly and retain the scheme context used to interpret the date.",
        ),
    ),
    "nonlife": (
        (
            "Claim",
            "Should a notification and an accepted Claim be counted identically?",
            "State the relevant Claim Status and processing stage before aggregating notifications and accepted claims.",
        ),
        (
            "Claimant",
            "Can the Claimant be assumed to be the Policyholder?",
            "No. Keep the claimant relationship separate and resolve the person or organisation involved in the claim.",
        ),
        (
            "Claim Amount",
            "Should the claimed amount be used as the final settled amount?",
            "Separate requested, assessed and settled values. Use Claim Settlement context for final settlement analysis.",
        ),
        (
            "Deductible",
            "Is a Deductible interchangeable with a Coverage Limit?",
            "A deductible is the portion borne before cover applies; a coverage limit constrains the maximum applicable cover.",
        ),
        (
            "Loss Date",
            "Should Loss Date be populated with the date the claim was reported?",
            "Keep the occurrence date distinct from the notification date. Preserve uncertainty explicitly if the loss date is not yet known.",
        ),
    ),
    "int": (
        (
            "Country",
            "Can Country alone determine the reporting entity?",
            "Country provides geographical context. Keep Legal Entity and Reporting Unit relationships explicit.",
        ),
        (
            "Legal Entity",
            "Should a local operating unit automatically be treated as a Legal Entity?",
            "Confirm legal identity separately from the operational organisation structure.",
        ),
        (
            "Local Regulation",
            "Can a group interpretation replace review of the local requirement?",
            "Record the applicable local requirement and responsible reviewer. A group definition does not remove country-specific obligations.",
        ),
        (
            "Local Currency",
            "Which context should accompany a local-currency value?",
            "State the currency and reporting date, and retain the Exchange Rate basis when converting it.",
        ),
        (
            "Country Reporting",
            "How should readers interpret country totals with different local definitions?",
            "Keep the Reporting Unit, reporting period and documented local exceptions with the totals.",
        ),
    ),
}
ASSET_TABLES = {
    ("bronze_crm", "customers"),
    ("silver_crm", "customers"),
    ("silver_crm", "customer_preferences"),
    ("gold_marketing", "dim_customer"),
    ("gold_marketing", "fact_campaign_interaction"),
}
EDITED_TERMS = {
    "Customer Consent",
    "Solvency Ratio",
    "Absence",
    "Credit Assessment",
    "Local Regulation",
}


def conversations() -> tuple[Conversation, ...]:
    # All targets and participants derive from the declared seed catalogues, never a database inventory.
    result: list[Conversation] = []
    for product in PRODUCTS:
        dialogue = PRODUCT_DIALOGUES.get(product.key)
        if dialogue is None:
            continue
        question, answer = dialogue
        result.append(
            Conversation(
                "product:" + product.key,
                TagEntityType.DATA_PRODUCT,
                (product.domain_key,),
                product.name,
                product.domain_key,
                (
                    Message(
                        "question",
                        2,
                        question + " Please include the intended consumer context.",
                        previous_body=question,
                    ),
                    Message("owner-response", 0, answer, "question", 12),
                    Message(
                        "follow-up",
                        3,
                        f"For {product.name}, I will record those checks in the onboarding notes. Should consumers treat the refresh schedule as a contractual SLA?",
                        "owner-response",
                        29,
                    ),
                    Message(
                        "clarification",
                        1,
                        "No SLA is established by this demonstration catalogue. Confirm the source schedule and agree service expectations with the responsible owner before relying on a delivery interval.",
                        "follow-up",
                        48,
                    ),
                ),
            )
        )
        if product.key == "customer.customer_profile":
            result.append(
                Conversation(
                    "product:profile-withdrawn-note",
                    TagEntityType.DATA_PRODUCT,
                    ("customer",),
                    product.name,
                    "customer",
                    (
                        Message(
                            "old-note",
                            3,
                            "The old onboarding note directs consumers to connect to the source database without an access review.",
                            moderator=1,
                        ),
                        Message(
                            "replacement",
                            0,
                            "That instruction is superseded. Use the approved consumer onboarding path and review access and intended use with the owner.",
                            "old-note",
                            18,
                        ),
                    ),
                )
            )
        if product.key == "finance.financial_accounting":
            result.append(
                Conversation(
                    "product:accounting-quality",
                    TagEntityType.DATA_PRODUCT,
                    ("finance",),
                    product.name,
                    "finance",
                    (
                        Message(
                            "reconciliation",
                            4,
                            "Which reconciliation exceptions should a consumer review before treating the accounting output as complete for a closed period?",
                        ),
                    ),
                )
            )
    for domain, cases in USE_CASES.items():
        for case in cases:
            dialogue = CASE_DIALOGUES.get(case.name)
            if dialogue is None:
                continue
            question, answer = dialogue
            edited = case.name in {
                "Customer Consent Monitoring",
                "Predictive Risk Analytics",
            }
            messages = [
                Message(
                    "question",
                    3,
                    question
                    + (" Please retain the decision context." if edited else ""),
                    previous_body=question if edited else None,
                ),
                Message("response", 0, answer, "question", 16),
            ]
            if case.name in {"Customer 360 View", "Predictive Risk Analytics"}:
                messages += [
                    Message(
                        "dependency",
                        4,
                        "I will document the input assumptions and the owner responsible for reviewing exceptions. Should the first demonstration be treated as an approved operational decision process?",
                        "response",
                        32,
                    ),
                    Message(
                        "scope",
                        1,
                        "Treat it as a demonstration until the acceptance criteria and governance review are completed. Record unresolved dependencies rather than assuming production readiness.",
                        "dependency",
                        51,
                    ),
                ]
            result.append(
                Conversation(
                    "case:" + domain + ":" + case.name,
                    TagEntityType.USE_CASE,
                    (domain,),
                    case.name,
                    domain,
                    tuple(messages),
                )
            )
            if case.name == "Country Regulatory Reporting":
                result.append(
                    Conversation(
                        "case:country-withdrawn-note",
                        TagEntityType.USE_CASE,
                        (domain,),
                        case.name,
                        domain,
                        (
                            Message(
                                "old-note",
                                5,
                                "The earlier draft assumes the group reporting calendar can replace the local filing review.",
                                moderator=0,
                            ),
                            Message(
                                "replacement",
                                1,
                                "The local filing review is still required. Confirm the applicable calendar and Local Regulation with the responsible country reviewer.",
                                "old-note",
                                20,
                            ),
                        ),
                    )
                )
    for domain, items in TERM_DIALOGUES.items():
        for index, (name, question, answer) in enumerate(items):
            glossary = next(
                g.name
                for g in CATALOG[domain]
                if any(term == name for term, _ in g.terms)
            )
            edited = name in EDITED_TERMS
            messages = [
                Message(
                    "question",
                    2 + index % 4,
                    question
                    + (
                        " Please keep the distinction explicit in examples."
                        if edited
                        else ""
                    ),
                    previous_body=question if edited else None,
                )
            ]
            if index % 2 == 0:
                messages.append(Message("definition-owner", 1, answer, "question", 23))
            result.append(
                Conversation(
                    "term:" + domain + ":" + name,
                    TagEntityType.BUSINESS_TERM,
                    (domain, glossary),
                    name,
                    domain,
                    tuple(messages),
                )
            )
    for schema in SCHEMAS:
        for table in schema.tables:
            if (schema.name, table.name) not in ASSET_TABLES:
                continue
            result.append(
                Conversation(
                    "table:" + schema.name + ":" + table.name,
                    TagEntityType.DATA_ASSET,
                    (schema.name,),
                    table.name,
                    "customer",
                    (
                        Message(
                            "schedule",
                            2,
                            f"For {schema.name}.{table.name}, where should a consumer confirm the refresh schedule and handling of upstream schema changes? This question concerns metadata, not access to source records.",
                            previous_body=f"For {schema.name}.{table.name}, where should a consumer confirm the refresh schedule and handling of upstream schema changes?",
                        ),
                        Message(
                            "context",
                            5,
                            "The synthetic hierarchy describes technical structure, not a configured refresh SLA. Confirm the schedule with the source-system owner and review the relevant containment and Data Flow relationships before changing an integration.",
                            "schedule",
                            19,
                        ),
                    ),
                )
            )
            for column in table.columns:
                # Questions distinguish consent, identities, timestamps and declared types using actual column definitions.
                name = column.name
                if "consent" in name:
                    slot, question, answer = (
                        4,
                        f"Does {schema.name}.{table.name}.{name} distinguish the permission purpose from the contact channel?",
                        "Keep the consent purpose and applicable choice explicit. A channel preference or a historic interaction should not be treated as proof of permission.",
                    )
                elif name.endswith(("_at", "_date", "_timestamp")) or name in {
                    "birth_date",
                    "date_of_birth",
                }:
                    slot, question, answer = (
                        5,
                        f"For {schema.name}.{table.name}.{name}, is the time interpretation documented alongside the source type {column.type_text}?",
                        "The seed preserves the declared technical type. Confirm the source time zone or date-only meaning before comparing values across systems; the catalogue does not establish a freshness guarantee.",
                    )
                elif name.endswith(("_id", "_key", "_number")):
                    slot, question, answer = (
                        2,
                        f"What scope should consumers assume for {schema.name}.{table.name}.{name} when joining customer data?",
                        "Treat the identifier as source-scoped unless an agreed business mapping establishes otherwise. A matching field name alone is not evidence that identifiers are interchangeable.",
                    )
                else:
                    slot, question, answer = (
                        3 if len(name) % 2 else 4,
                        f"For {schema.name}.{table.name}.{name}, should consumers preserve the declared {column.type_text} representation and its nullable={str(column.nullable).lower()} contract?",
                        "Use the declared source contract as the technical starting point. Review the business meaning and allowed values before introducing a conversion or treating a missing value as a valid business state.",
                    )
                messages = [Message("question", slot, question)]
                if not column.nullable or "consent" in name or slot == 5:
                    messages.append(
                        Message(
                            "source-context",
                            2 + ((slot - 2 + 1) % 4),
                            answer,
                            "question",
                            17,
                        )
                    )
                result.append(
                    Conversation(
                        "column:" + schema.name + ":" + table.name + ":" + name,
                        TagEntityType.DATA_ASSET,
                        (schema.name, table.name),
                        name,
                        "customer",
                        tuple(messages),
                    )
                )
    return tuple(result)


def validate_conversations() -> None:
    # Validate topology and author slots before any persistence or partial conversation creation.
    if set(PRODUCT_DIALOGUES) - {product.key for product in PRODUCTS}:
        raise ValueError("Unknown Product in demo discussion definitions")
    if set(CASE_DIALOGUES) - {
        case.name for cases in USE_CASES.values() for case in cases
    }:
        raise ValueError("Unknown Use Case in demo discussion definitions")
    if ASSET_TABLES - {
        (schema.name, table.name) for schema in SCHEMAS for table in schema.tables
    }:
        raise ValueError("Unknown Asset table in demo discussion definitions")
    for domain, items in TERM_DIALOGUES.items():
        names = {name for glossary in CATALOG[domain] for name, _ in glossary.terms}
        if {name for name, _, _ in items} - names:
            raise ValueError(f"Unknown Business Term in {domain} demo discussions")
    seen_keys: set[str] = set()
    anchors: set[tuple[TagEntityType, tuple[str, ...], str, int, datetime]] = set()
    for conversation in conversations():
        if conversation.key in seen_keys:
            raise ValueError(f"Duplicate demo conversation key: {conversation.key}")
        seen_keys.add(conversation.key)
        parents: dict[str, Message] = {}
        depths: dict[str, int] = {}
        for message in conversation.messages:
            CommentCreate(body=message.body)
            if message.previous_body is not None:
                CommentCreate(body=message.previous_body)
            if not 0 <= message.author < 6 or (
                message.moderator is not None and message.moderator not in {0, 1}
            ):
                raise ValueError(f"Invalid seeded participant in {conversation.key}")
            if message.key in parents or (
                message.parent is not None and message.parent not in parents
            ):
                raise ValueError(f"Invalid demo reply order in {conversation.key}")
            if message.parent and conversation.created_at(
                parents[message.parent]
            ) >= conversation.created_at(message):
                raise ValueError(f"Non-chronological reply in {conversation.key}")
            anchor = (
                conversation.entity_type,
                conversation.scope,
                conversation.name,
                message.author,
                conversation.created_at(message),
            )
            if anchor in anchors:
                raise ValueError(f"Colliding demo comment anchor in {conversation.key}")
            anchors.add(anchor)
            depths[message.key] = depths[message.parent] + 1 if message.parent else 0
            if depths[message.key] > 3:
                raise ValueError(
                    f"Demo conversation exceeds three reply levels: {conversation.key}"
                )
            parents[message.key] = message
