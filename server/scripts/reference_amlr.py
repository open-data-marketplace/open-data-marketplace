"""Curated insurance AMLR examples with illustrative source provenance."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

SEED_KEY = "marketplace-amlr-demo-v1"
KEY_PROPERTY = "AMLR demonstration seed key"
DISCLAIMER = (
    "Synthetic AMLR demonstration based on selected AMLR and RTS datapoints and "
    "curated international definitions. It illustrates governance, localization, "
    "adoption, implementation traceability and lineage capabilities. "
    "It is not a legal interpretation or evidence of regulatory compliance."
)
DEMO_SOURCE = "Curated insurance AMLR demo definitions"
PDF = "251216_FINAL REPORT RTS 40(2) AMLD financial only_Final.pdf"
COLLECTION_MARKER = f"[{SEED_KEY}]"
Coverage = Literal["complete", "logical_only", "adopted_only"]


@dataclass(frozen=True)
class Concept:
    key: str
    name: str
    definition: str
    source: str
    parent: str | None = None
    data_type: str = "varchar"


# Objects deliberately describe synthetic modelling boundaries, not legal entity classifications.
OBJECTS = (
    Concept(
        "customer",
        "Customer",
        "A party represented in the synthetic customer due diligence portfolio.",
        f"{DEMO_SOURCE}: Customer",
    ),
    Concept(
        "legal_entity",
        "Legal Entity Customer",
        "An organisation represented as a customer in the synthetic due diligence portfolio.",
        f"{DEMO_SOURCE}: Legal Entity Customer",
    ),
    Concept(
        "beneficial_owner",
        "Beneficial Owner",
        "A natural person represented in the ownership or control information for a customer.",
        f"{DEMO_SOURCE}: Beneficial Owner",
    ),
    Concept(
        "identity_document",
        "Identity Document",
        "Evidence used to verify a person's identity in this demonstration.",
        f"{DEMO_SOURCE}: Identity Document",
    ),
    Concept(
        "address",
        "Address",
        "A structured location used to describe where a customer can be reached.",
        f"{DEMO_SOURCE}: Address",
    ),
    Concept(
        "representation",
        "Power of Representation",
        "The recorded authority for a representative to act on behalf of another party.",
        f"{DEMO_SOURCE}: Power of Representation",
    ),
    Concept(
        "business_relationship",
        "Business Relationship",
        "A customer relationship described by its purpose and intended use in this demonstration.",
        f"{DEMO_SOURCE}: Business Relationship",
    ),
    Concept(
        "transaction",
        "Transaction",
        "A customer activity described by its reason, expected amount and destination in this demonstration.",
        f"{DEMO_SOURCE}: Transaction",
    ),
    Concept(
        "business_activity",
        "Business Activity",
        "The economic activity used to describe a customer's business.",
        f"{DEMO_SOURCE}: Business Activity",
    ),
    Concept(
        "source_of_funds",
        "Source of Funds",
        "The recorded origin of funds associated with a customer relationship.",
        f"{DEMO_SOURCE}: Source of Funds",
    ),
    Concept(
        "destination_of_funds",
        "Destination of Funds",
        "The expected recipients and receiving jurisdictions of funds.",
        f"{DEMO_SOURCE}: Destination of Funds",
    ),
    Concept(
        "ownership_structure",
        "Ownership and Control Structure",
        "The recorded chain of legal entities and arrangements between a customer and its beneficial owners.",
        f"{DEMO_SOURCE}: Ownership and Control Structure",
    ),
    Concept(
        "beneficiary",
        "Beneficiary",
        "A party identified to receive a benefit at payout in the synthetic portfolio.",
        f"{DEMO_SOURCE}: Beneficiary",
    ),
    Concept(
        "risk_assessment",
        "Customer Risk Assessment",
        "A synthetic assessment context for customer, activity and geographic risk factors; no regulatory score is calculated.",
        f"{PDF}: pages 9-12, 20-21",
    ),
)


def _attribute(
    key: str,
    name: str,
    definition: str,
    parent: str,
    data_type: str = "varchar",
) -> Concept:
    return Concept(
        key,
        name,
        definition,
        f"{DEMO_SOURCE}: {name}",
        parent,
        data_type,
    )


# English definitions retain settled meaning while omitting country-specific legal requirements.
ATTRIBUTES = (
    _attribute(
        "last_name",
        "Last Name",
        "The official family names of a natural person as recorded on identification documents or in government registrations.",
        "customer",
    ),
    _attribute(
        "given_name",
        "Given Name",
        "All given names, excluding surnames, recorded in official identification documents, without abbreviation to initials.",
        "customer",
    ),
    _attribute(
        "date_of_birth",
        "Date of Birth",
        "The date on which a person was born, as recorded on a valid identification document or by local authorities.",
        "customer",
        "date",
    ),
    _attribute(
        "place_of_birth",
        "Place of Birth",
        "The country and, where available, additional location details where a person was born, as recorded on identity evidence.",
        "customer",
    ),
    _attribute(
        "verified_nationality",
        "Verified Nationality",
        "A person's verified status of belonging to a nation by birth or naturalisation.",
        "customer",
    ),
    _attribute(
        "other_nationalities",
        "Other Nationalities",
        "Additional declared nationalities of a person; more than one nationality may be recorded.",
        "customer",
    ),
    _attribute(
        "national_identification_number",
        "National Identification Number",
        "A unique identifier assigned by a national government authority to an individual for official identification within that country.",
        "customer",
    ),
    _attribute(
        "country_code",
        "Address Country Code",
        "The country code incorporated in an address.",
        "address",
    ),
    _attribute(
        "city",
        "Address City",
        "The administrative territorial unit, such as a municipality, city or village, incorporated in an address.",
        "address",
    ),
    _attribute(
        "state",
        "Address State",
        "A political and administrative division within a country.",
        "address",
    ),
    _attribute(
        "postal_code",
        "Postal Code",
        "A code assigned to a geographic area or address to support mail delivery and identify a location within a postal system.",
        "address",
    ),
    _attribute(
        "street_name",
        "Street Name",
        "The name of a street or other public space used to form an address.",
        "address",
    ),
    _attribute(
        "building_identifier",
        "Building Identifier",
        "The numeric or alphanumeric identifier of a building within an address, including a block or staircase designation where relevant.",
        "address",
    ),
    _attribute(
        "apartment_number",
        "Apartment Number",
        "An identifier that distinguishes a residential unit within a building or address.",
        "address",
    ),
    _attribute(
        "post_box",
        "Post Office Box Number",
        "The identifier of a post office box used as part of a postal address; only the box identifier is recorded.",
        "address",
    ),
    _attribute(
        "identity_document_number",
        "Identity Document Number",
        "The unique identifier assigned to an identity document by its issuing authority.",
        "identity_document",
    ),
    _attribute(
        "identity_document_expiry",
        "Identity Document Expiry Date",
        "The date on which an identity document ceases to be valid.",
        "identity_document",
        "date",
    ),
    _attribute(
        "tax_identification_number",
        "Tax Identification Number",
        "An identifier assigned by a national authority to a natural person or legal entity for tax identification.",
        "customer",
    ),
    _attribute(
        "occupation",
        "Customer Occupation",
        "The profession or type of work carried out by the customer.",
        "customer",
    ),
    _attribute(
        "pep_indicator",
        "PEP Indicator",
        "Indicates the PEP-related status recorded in the demo: the person is identified as a PEP, a PEP's family member, or a known close associate. This synthetic flag is not a regulatory determination.",
        "customer",
        "boolean",
    ),
    _attribute(
        "legal_name",
        "Legal Registered Name",
        "The statutory name of a legal entity as recorded in its trade register.",
        "legal_entity",
    ),
    _attribute(
        "trade_name",
        "Trade Name",
        "A name under which a company carries out business, which may differ from its statutory name.",
        "legal_entity",
    ),
    _attribute(
        "legal_form",
        "Legal Form",
        "The juridical form of an organisation as recorded by its responsible public authority.",
        "legal_entity",
    ),
    _attribute(
        "registration_number",
        "Registration Number",
        "A unique identifier assigned to a legal entity by an official national register or competent authority in its registration jurisdiction.",
        "legal_entity",
    ),
    _attribute(
        "lei",
        "Legal Entity Identifier",
        "A globally unique 20-character identification code for a legal entity.",
        "legal_entity",
    ),
    _attribute(
        "representation_indicator",
        "Representation Authority Indicator",
        "Indicates whether a representative has recorded authority to act on behalf of a person or legal entity.",
        "representation",
        "boolean",
    ),
    _attribute(
        "representation_scope",
        "Representation Scope",
        "The extent and limitations of a representative's authority to act on behalf of another party.",
        "representation",
    ),
    _attribute(
        "representation_document",
        "Representation Evidence",
        "A power of attorney or equivalent document evidencing authority to act on behalf of another party.",
        "representation",
    ),
    _attribute(
        "business_activity_code",
        "Business Activity Code",
        "Classification of the customer's business and economic activity using a NACE-based code for its primary economic activity.",
        "legal_entity",
    ),
    _attribute(
        "beneficiary_identifier",
        "Beneficiary Identifier",
        "Information enabling identification of a beneficiary at payout, including beneficiaries defined individually, by class or by characteristics.",
        "beneficiary",
    ),
    _attribute(
        "relationship_purpose",
        "Business Relationship Purpose",
        "The recorded reason for entering into the business relationship.",
        "business_relationship",
    ),
    _attribute(
        "intended_use",
        "Intended Product Use",
        "The intended use of products or services within a customer relationship.",
        "business_relationship",
    ),
    _attribute(
        "transaction_reason",
        "Transaction Reason",
        "The recorded reason for an occasional transaction.",
        "transaction",
    ),
    _attribute(
        "estimated_funds",
        "Estimated Funds Amount",
        "The estimated amount of funds to be used in connection with a product or service.",
        "transaction",
        "decimal",
    ),
    _attribute(
        "source_of_funds_category",
        "Source of Funds Category",
        "The recorded origin of funds, such as employment income, pensions, business revenue or savings.",
        "source_of_funds",
    ),
    _attribute(
        "destination_jurisdiction",
        "Destination Jurisdiction",
        "The jurisdiction in which transactions are expected to be received.",
        "destination_of_funds",
    ),
    _attribute(
        "industry_sector",
        "Customer Industry Sector",
        "The industry or economic sector in which the customer is active.",
        "business_activity",
    ),
    _attribute(
        "employment_status",
        "Employment Status",
        "The employment status recorded as part of the customer's occupation information.",
        "customer",
    ),
    _attribute(
        "ownership_layer_count",
        "Ownership Layer Count",
        "The number of ownership layers between a customer and its beneficial owner; no legal complexity threshold is inferred.",
        "ownership_structure",
        "integer",
    ),
    Concept(
        "fiu_request_indicator",
        "FIU Request Indicator",
        "Indicates whether a customer has a recorded request from a financial intelligence unit in this synthetic illustration of an aggregate supervisory datapoint.",
        f"{PDF}: page 21, Annex I, Customers",
        "customer",
        "boolean",
    ),
)
CONCEPTS = {c.key: c for c in (*OBJECTS, *ATTRIBUTES)}

# Every country adopts five common Attributes; additional concepts demonstrate differing reuse.
COMMON = (
    "customer",
    "legal_entity",
    "given_name",
    "last_name",
    "date_of_birth",
    "national_identification_number",
    "pep_indicator",
    "place_of_birth",
)
ADOPTIONS = {
    "ro": (*COMMON, "registration_number", "business_activity_code"),
    "gr": (*COMMON, "post_box", "country_code"),
    "hu": (*COMMON, "business_activity_code", "post_box"),
    "be": (
        *COMMON,
        "registration_number",
        "business_activity_code",
        "fiu_request_indicator",
    ),
    "pl": (*COMMON, "registration_number", "business_activity_code"),
    "es": (
        *COMMON,
        "registration_number",
        "business_activity_code",
        "fiu_request_indicator",
        "source_of_funds_category",
    ),
    "cz": (*COMMON, "registration_number", "business_activity_code"),
    "sk": (*COMMON, "post_box", "country_code"),
}

# These are fictional implementation labels. Local identifiers are included where the demo illustrates their use.
IMPLEMENTATION_KEYS = (
    "national_identification_number",
    "registration_number",
    "business_activity_code",
    "pep_indicator",
    "place_of_birth",
)
IMPLEMENTATION_NAMES = {
    "ro": (
        "person_identification_number",
        "company_register_number",
        "caen_activity_code",
        "politically_exposed_flag",
        "birth_location",
    ),
    "gr": (
        "national_person_id",
        "company_registration",
        "economic_activity",
        "pep_screening_flag",
        "birthplace_details",
    ),
    "hu": (
        "national_person_number",
        "registered_company_number",
        "nace_activity",
        "pep_related_status",
        "birth_municipality",
    ),
    "be": (
        "national_identity_number",
        "kbo_number",
        "nace_activity_code",
        "pep_screening_result",
        "geboorteplaats",
    ),
    "pl": (
        "national_person_identifier",
        "legal_registration_id",
        "nace_business_activity",
        "pep_status_flag",
        "birthplace_record",
    ),
    "es": ("dni_nie", "cif", "cnae", "indicador_pep", "lugar_nacimiento"),
    "cz": ("rodne_cislo", "ico", "nace_obor", "pep_indicator", "misto_narozeni"),
    "sk": (
        "person_national_identifier",
        "entity_registration",
        "economic_activity_code",
        "pep_result",
        "birth_place_details",
    ),
}


def implementation_name(country: str, key: str) -> str:
    if key in IMPLEMENTATION_KEYS:
        return IMPLEMENTATION_NAMES[country][IMPLEMENTATION_KEYS.index(key)]
    return f"{country}_{key}"


def coverage(country: str, key: str) -> Coverage:
    if key in {"date_of_birth", "country_code"} or (
        key == "post_box" and country != "hu"
    ):
        return "adopted_only"
    if (
        key == "last_name"
        or (key == "given_name" and country != "es")
        or (key == "fiu_request_indicator" and country == "be")
    ):
        return "logical_only"
    return "complete"


# The seed loads bundled localized definitions without needing input files.
LOCALIZATIONS = TypeAdapter(dict[str, dict[str, dict[str, str]]]).validate_json(
    Path(__file__)
    .with_name("reference_amlr_localizations.json")
    .read_text(encoding="utf-8")
)
