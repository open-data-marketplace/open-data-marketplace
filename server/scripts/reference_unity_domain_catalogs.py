"""Stable offline Unity Catalog identities for the eighteen domain demo inventories."""

from uuid import NAMESPACE_URL, uuid5

SOURCE_CODE = "unity_catalog_domain_demo"
SOURCE_NAME = "Enterprise Unity Catalog demo"
# One logical Banking inclusion covers the retained catalogues and leaves quarantine separate.
BANKING_CATALOGS = (
    "banking_data",
    "banking_data_reference",
    "banking_payments",
    "banking_lending",
    "banking_sandbox",
)
BANKING_QUARANTINE = "banking_quarantine"
DOMAIN_PREFIXES = {
    "bank": "banking",
    "customer": "customer",
    "finance": "finance",
    "hr": "hr",
    "it": "it",
    "re": "reinsurance",
    "risk": "risk",
    "life": "life",
    "nonlife": "nonlife",
    "int": "international",
    **{key: key for key in ("be", "cz", "gr", "hu", "pl", "ro", "sk", "es")},
}


def rule_key(domain_key: str) -> str:
    """Retain a logical inclusion identity across repeat seed runs and policy versions."""
    return str(uuid5(NAMESPACE_URL, f"marketplace:unity-domain-demo:{domain_key}"))
