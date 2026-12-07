"""Published existing glossary terms assigned to domain-aligned Data Products."""

from dataclasses import dataclass
from typing import Literal

from scripts.reference_catalog import CATALOG, COUNTRIES

MaturityTier = Literal["high", "medium_high", "medium", "low"]


@dataclass(frozen=True)
class ProductTermDefinition:
    product_key: str
    terms: tuple[str, ...]


DOMAIN_MATURITY: dict[str, MaturityTier] = {
    "customer": "medium",
    "finance": "high",
    "hr": "low",
    "it": "low",
    "re": "medium",
    "risk": "medium",
    "bank": "high",
    "life": "medium_high",
    "nonlife": "medium_high",
    "int": "low",
}

PRODUCT_TERMS = (
    ProductTermDefinition(
        "customer.profile",
        ("Person", "Prospect", "Organisation"),
    ),
    ProductTermDefinition(
        "customer.consent",
        ("Person", "Organisation"),
    ),
    ProductTermDefinition(
        "finance.performance",
        (
            "Financial Transaction",
            "Asset",
            "Liability",
            "Equity",
            "Reserve",
            "Investment",
            "Financial Position",
            "Solvency Ratio",
        ),
    ),
    ProductTermDefinition(
        "finance.ledger",
        (
            "Financial Transaction",
            "Asset",
            "Liability",
            "Equity",
        ),
    ),
    ProductTermDefinition(
        "hr.workforce",
        ("Employment Contract", "Work Assignment"),
    ),
    ProductTermDefinition(
        "hr.capacity",
        ("Absence", "Working Hours"),
    ),
    ProductTermDefinition(
        "it.portfolio",
        ("Technology Platform", "Infrastructure Component"),
    ),
    ProductTermDefinition("it.operations", ()),
    ProductTermDefinition(
        "re.treaty_portfolio",
        (
            "Reinsurance",
            "Ceding Company",
            "Retention",
            "Reinsurance Coverage",
            "Reinsurance Premium",
        ),
    ),
    ProductTermDefinition(
        "re.premiums_recoveries",
        (
            "Counterparty",
            "Counterparty Exposure",
            "Reinsurance Premium",
        ),
    ),
    ProductTermDefinition(
        "risk.exposure",
        ("Risk Event", "Risk Owner", "Operational Risk"),
    ),
    ProductTermDefinition(
        "risk.controls",
        ("Operational Risk", "Compliance Risk", "Fraud Risk", "Risk Event"),
    ),
    ProductTermDefinition(
        "bank.accounts",
        (
            "Bank Account",
            "Savings Account",
            "Account Holder",
            "Banking Transaction",
            "Deposit",
        ),
    ),
    ProductTermDefinition(
        "bank.lending_payments",
        (
            "Loan",
            "Principal Amount",
            "Bank Account",
            "Account Holder",
        ),
    ),
    ProductTermDefinition(
        "life.portfolio",
        (
            "Life Insurance Product",
            "Pension Product",
        ),
    ),
    ProductTermDefinition(
        "life.benefits",
        (
            "Sum Assured",
            "Life Insurance Product",
        ),
    ),
    ProductTermDefinition(
        "nonlife.coverage",
        (
            "Non-Life Insurance Product",
            "Non-Life Policy",
            "Property Insurance",
            "Motor Insurance",
            "Insured Object",
        ),
    ),
    ProductTermDefinition(
        "nonlife.claims",
        ("Coverage Limit", "Deductible", "Non-Life Policy", "Insured Object"),
    ),
    ProductTermDefinition(
        "int.enterprise_reference",
        (),
    ),
    ProductTermDefinition(
        "int.organization_legal",
        ("Legal Entity", "Operating Entity"),
    ),
)

for country in COUNTRIES:
    DOMAIN_MATURITY[country.key] = "medium"
    terms = tuple(
        name for glossary in CATALOG[country.key] for name, _ in glossary.terms
    )
    PRODUCT_TERMS += tuple(
        ProductTermDefinition(
            f"{country.key}.portfolio_{index + 1}", terms[index * 4 : index * 4 + 4]
        )
        for index in range(3)
    )
