"""Deterministic definitions for the Logical Data Model demo portfolio."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from scripts.reference_business_layer import MODELS as BUSINESS_MODELS
from scripts.reference_domain_architecture import (
    CORE_SUBJECTS,
    FOREIGN_REFERENCES,
    MODEL_TITLES,
    OBJECT_BLUEPRINTS,
    PHYSICAL_FIELDS,
    REFERENCE_KEYS,
    SECONDARY_SUBJECTS,
    SOURCE_CODES,
)


@dataclass(frozen=True)
class LogicalDataTypeDefinition:
    code: str
    name: str
    description: str
    base_data_type: str
    default_length: int | None = None
    default_precision: int | None = None
    default_scale: int | None = None
    format_pattern: str | None = None


@dataclass(frozen=True)
class LogicalAttributeDefinition:
    name: str
    code: str
    definition: str
    type_code: str
    is_mandatory: bool = False
    is_primary_identifier: bool = False
    is_foreign_identifier: bool = False
    is_functionally_mandatory: bool = False
    is_personal_data: bool = False
    gdpr_rating: str | None = None


@dataclass(frozen=True)
class LogicalEntityDefinition:
    name: str
    code: str
    definition: str
    attributes: tuple[LogicalAttributeDefinition, ...]


@dataclass(frozen=True)
class LogicalDataModelDefinition:
    name: str
    code: str
    description: str
    version: str
    types: tuple[LogicalDataTypeDefinition, ...]
    entities: tuple[LogicalEntityDefinition, ...]


@dataclass(frozen=True)
class LogicalRelationshipDefinition:
    model_code: str
    source_entity_code: str
    target_model_code: str
    target_entity_code: str
    name: str
    inverse_name: str
    definition: str
    is_identifying: bool = False
    source_cardinality: str = "UNSPECIFIED"
    target_cardinality: str = "UNSPECIFIED"
    source_attribute_code: str | None = None
    target_attribute_code: str | None = None


@dataclass(frozen=True)
class LogicalDataModelRelationshipDefinition:
    source_model_code: str
    target_model_code: str
    relationship_type: str
    description: str


@dataclass(frozen=True)
class PhysicalAttributeMappingDefinition:
    logical_attribute_code: str
    physical_attribute_name: str


@dataclass(frozen=True)
class PhysicalEntityMappingDefinition:
    model_code: str
    entity_code: str
    source_system_code: str
    table_name: str
    mapping_type: str
    attributes: tuple[PhysicalAttributeMappingDefinition, ...] = ()
    domain_key: str = ""


def _attribute(
    name: str,
    code: str,
    definition: str,
    type_code: str,
    *,
    mandatory: bool = False,
    primary: bool = False,
    foreign: bool = False,
    functional: bool = False,
    personal: bool = False,
    gdpr_rating: str | None = None,
) -> LogicalAttributeDefinition:
    """Keep the business flags explicit while avoiding repeated dataclass boilerplate."""
    return LogicalAttributeDefinition(
        name=name,
        code=code,
        definition=definition,
        type_code=type_code,
        is_mandatory=mandatory,
        is_primary_identifier=primary,
        is_foreign_identifier=foreign,
        is_functionally_mandatory=functional,
        is_personal_data=personal,
        gdpr_rating=gdpr_rating,
    )


COMMON_TYPES = (
    LogicalDataTypeDefinition(
        "GENERIC_IDENTIFIER",
        "Generic Identifier",
        "A stable string identity used to distinguish one catalogue concept from another.",
        "string",
        64,
    ),
    LogicalDataTypeDefinition(
        "PARTY_IDENTIFIER",
        "Party Identifier",
        "A stable identity used to refer to a Party across customer and insurance processes.",
        "string",
        64,
    ),
    LogicalDataTypeDefinition(
        "POLICY_IDENTIFIER",
        "Policy Identifier",
        "A stable identity for an insurance policy independently of its display number.",
        "string",
        64,
    ),
    LogicalDataTypeDefinition(
        "CLAIM_IDENTIFIER",
        "Claim Identifier",
        "A stable identity for a claim throughout assessment and settlement.",
        "string",
        64,
    ),
    LogicalDataTypeDefinition(
        "ACCOUNTING_IDENTIFIER",
        "Accounting Identifier",
        "A stable identity for a financial accounting record.",
        "string",
        64,
    ),
    LogicalDataTypeDefinition(
        "CODE",
        "Code",
        "A compact, stable code used to classify or reference a business concept.",
        "string",
        64,
    ),
    LogicalDataTypeDefinition(
        "STATUS_CODE",
        "Status Code",
        "A code describing the current lifecycle state of a record.",
        "string",
        40,
    ),
    LogicalDataTypeDefinition(
        "NAME",
        "Name",
        "A human-readable name used to identify a person, organisation or catalogue concept.",
        "string",
        255,
    ),
    LogicalDataTypeDefinition(
        "SHORT_TEXT",
        "Short Text",
        "A bounded descriptive value used for names, reasons and concise business notes.",
        "string",
        255,
    ),
    LogicalDataTypeDefinition(
        "DESCRIPTION",
        "Description",
        "A longer narrative that explains the business meaning or circumstances of a record.",
        "string",
        1000,
    ),
    LogicalDataTypeDefinition(
        "DATE",
        "Date",
        "A calendar date used for effective periods and business events.",
        "date",
        format_pattern="YYYY-MM-DD",
    ),
    LogicalDataTypeDefinition(
        "DATE_TIME",
        "Date Time",
        "A timestamp used when event ordering within a calendar day matters.",
        "datetime",
        format_pattern="ISO-8601",
    ),
    LogicalDataTypeDefinition(
        "YES_NO_INDICATOR",
        "Yes No Indicator",
        "A Boolean value recording whether a business condition is true.",
        "boolean",
    ),
    LogicalDataTypeDefinition(
        "CURRENCY_CODE",
        "Currency Code",
        "A three-letter currency identifier used to interpret monetary amounts.",
        "string",
        3,
        format_pattern="ISO-4217",
    ),
    LogicalDataTypeDefinition(
        "COUNTRY_CODE",
        "Country Code",
        "A two-letter country identifier used for jurisdiction and residency context.",
        "string",
        2,
        format_pattern="ISO-3166-1 alpha-2",
    ),
    LogicalDataTypeDefinition(
        "LANGUAGE_CODE",
        "Language Code",
        "A two-letter language identifier used for customer communication preferences.",
        "string",
        2,
        format_pattern="ISO-639-1",
    ),
    LogicalDataTypeDefinition(
        "EMAIL_ADDRESS",
        "Email Address",
        "An electronic mail address used to contact an individual or organisation.",
        "string",
        254,
    ),
    LogicalDataTypeDefinition(
        "PHONE_NUMBER",
        "Phone Number",
        "A telephone number retained with enough context for reliable contact.",
        "string",
        40,
    ),
    LogicalDataTypeDefinition(
        "POSTAL_CODE",
        "Postal Code",
        "A postal routing code interpreted within its associated country.",
        "string",
        20,
    ),
    LogicalDataTypeDefinition(
        "CURRENCY_AMOUNT",
        "Currency Amount",
        "A monetary amount whose interpretation requires an associated currency code.",
        "decimal",
        default_precision=20,
        default_scale=2,
    ),
    LogicalDataTypeDefinition(
        "PERCENTAGE",
        "Percentage",
        "A proportion expressed as a percentage for allocations and participation shares.",
        "decimal",
        default_precision=9,
        default_scale=4,
    ),
    LogicalDataTypeDefinition(
        "RATE",
        "Rate",
        "A decimal rate used for pricing, interest or actuarial calculations.",
        "decimal",
        default_precision=12,
        default_scale=6,
    ),
    LogicalDataTypeDefinition(
        "QUANTITY",
        "Quantity",
        "A measured count or quantity that may require fractional precision.",
        "decimal",
        default_precision=18,
        default_scale=4,
    ),
    LogicalDataTypeDefinition(
        "INTEGER",
        "Integer",
        "A whole-number value used for sequence numbers and counts.",
        "integer",
    ),
)


CUSTOMER_PARTY = LogicalDataModelDefinition(
    name="Customer & Party Logical Data Model",
    code="CUSTOMER_PARTY_LDM",
    description=(
        "Defines the identities, legal forms, contact details and relationships "
        "used to represent parties and their customer relationships."
    ),
    version="1.0",
    types=COMMON_TYPES,
    entities=(
        LogicalEntityDefinition(
            "Party",
            "PARTY",
            "A person or organisation recognised as a participant in customer, policy or claims activity.",
            (
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "A stable identity for a party across customer and insurance processes.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Party Type Code",
                    "PARTY_TYPE_CODE",
                    "Distinguishes an individual, legal organisation or other recognised party form.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Party Status Code",
                    "PARTY_STATUS_CODE",
                    "Records whether the party identity is active, merged or otherwise restricted.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Legal Name",
                    "LEGAL_NAME",
                    "The registered or formally recognised name used to identify the party.",
                    "NAME",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Display Name",
                    "DISPLAY_NAME",
                    "The preferred label shown when the party is presented in a business process.",
                    "NAME",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Country Code",
                    "COUNTRY_CODE",
                    "Identifies the primary country associated with the party record.",
                    "COUNTRY_CODE",
                ),
                _attribute(
                    "Record Created Date",
                    "RECORD_CREATED_DATE",
                    "The date on which the party identity first became known to the enterprise.",
                    "DATE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Natural Person",
            "NATURAL_PERSON",
            "Describes an individual Party using personal characteristics required for identity and servicing.",
            (
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Party identity represented by this person record.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                    foreign=True,
                ),
                _attribute(
                    "Given Name",
                    "GIVEN_NAME",
                    "The person's given name as recorded for identification and communication.",
                    "NAME",
                    mandatory=True,
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Family Name",
                    "FAMILY_NAME",
                    "The person's family name used to distinguish and address the individual.",
                    "NAME",
                    mandatory=True,
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Date of Birth",
                    "DATE_OF_BIRTH",
                    "The person's birth date used for identity verification and age-dependent eligibility.",
                    "DATE",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Birth Country Code",
                    "BIRTH_COUNTRY_CODE",
                    "Identifies the country in which the person was born when collected for a defined purpose.",
                    "COUNTRY_CODE",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Nationality Country Code",
                    "NATIONALITY_COUNTRY_CODE",
                    "Identifies a recorded nationality used for legal and policy administration.",
                    "COUNTRY_CODE",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Deceased Indicator",
                    "DECEASED_INDICATOR",
                    "Indicates whether the person is recorded as deceased for servicing and claims decisions.",
                    "YES_NO_INDICATOR",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Legal Entity",
            "LEGAL_ENTITY",
            "Records the legal identity and registration context of an organisation represented as a Party.",
            (
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Party identity represented by this legal entity record.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                    foreign=True,
                ),
                _attribute(
                    "Registered Name",
                    "REGISTERED_NAME",
                    "The name recorded by the jurisdiction in which the organisation is legally constituted.",
                    "NAME",
                    mandatory=True,
                ),
                _attribute(
                    "Registration Country Code",
                    "REGISTRATION_COUNTRY_CODE",
                    "Identifies the jurisdiction responsible for the organisation's legal registration.",
                    "COUNTRY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Registration Identifier",
                    "REGISTRATION_IDENTIFIER",
                    "The official registration reference assigned by the organisation's jurisdiction.",
                    "GENERIC_IDENTIFIER",
                ),
                _attribute(
                    "Legal Form Code",
                    "LEGAL_FORM_CODE",
                    "Classifies the organisation's legal form, such as a limited company or partnership.",
                    "CODE",
                ),
                _attribute(
                    "Incorporation Date",
                    "INCORPORATION_DATE",
                    "The date on which the organisation became legally constituted.",
                    "DATE",
                ),
                _attribute(
                    "Legal Status Code",
                    "LEGAL_STATUS_CODE",
                    "Records whether the organisation is active, dissolved or under another legal state.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Customer",
            "CUSTOMER",
            "Represents a commercial or service relationship through which a Party holds or receives an enterprise product.",
            (
                _attribute(
                    "Customer Identifier",
                    "CUSTOMER_ID",
                    "A stable identifier assigned to a customer relationship across operational processes.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Party that holds the customer relationship.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Customer Since Date",
                    "CUSTOMER_SINCE_DATE",
                    "The date on which the customer relationship first became effective.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Customer Status Code",
                    "CUSTOMER_STATUS_CODE",
                    "Describes the current servicing state of the customer relationship.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Customer Segment Code",
                    "CUSTOMER_SEGMENT_CODE",
                    "Groups the customer according to an approved servicing or analytical segmentation.",
                    "CODE",
                ),
                _attribute(
                    "Servicing Country Code",
                    "SERVICING_COUNTRY_CODE",
                    "Identifies the country organisation primarily responsible for servicing the customer.",
                    "COUNTRY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Preferred Language Code",
                    "PREFERRED_LANGUAGE_CODE",
                    "Records the language selected for customer communications.",
                    "LANGUAGE_CODE",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Termination Date",
                    "TERMINATION_DATE",
                    "The date on which the customer relationship ended, when applicable.",
                    "DATE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Party Identifier",
            "PARTY_IDENTIFIER",
            "Stores an issued identifier that helps establish, verify or match a Party in a defined jurisdiction.",
            (
                _attribute(
                    "Party Identifier Record ID",
                    "PARTY_IDENTIFIER_RECORD_ID",
                    "A stable identity for one issued or assigned party identifier record.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Party ID",
                    "PARTY_ID",
                    "References the Party to which the identifier has been assigned.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Identifier Type Code",
                    "IDENTIFIER_TYPE_CODE",
                    "Classifies the identifier, such as a customer reference or government-issued number.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Identifier Value",
                    "IDENTIFIER_VALUE",
                    "The value assigned by the issuer and used to recognise the Party.",
                    "SHORT_TEXT",
                    mandatory=True,
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Issuer Country Code",
                    "ISSUER_COUNTRY_CODE",
                    "Identifies the country or jurisdiction whose authority issued the identifier.",
                    "COUNTRY_CODE",
                ),
                _attribute(
                    "Valid From Date",
                    "VALID_FROM_DATE",
                    "The first date on which the identifier is valid for identity matching.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Valid To Date",
                    "VALID_TO_DATE",
                    "The final date on which the identifier may be used, when it has expired or been withdrawn.",
                    "DATE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Contact Point",
            "CONTACT_POINT",
            "Represents a channel-specific address or number through which a Party may be contacted.",
            (
                _attribute(
                    "Contact Point Identifier",
                    "CONTACT_POINT_ID",
                    "A stable identity for one contact route associated with a Party.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Party reachable through this contact point.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Channel Code",
                    "CHANNEL_CODE",
                    "Identifies the communication channel, such as email, telephone or postal delivery.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Contact Value",
                    "CONTACT_VALUE",
                    "The email address, telephone number or channel value used to reach the Party.",
                    "SHORT_TEXT",
                    mandatory=True,
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Verified Indicator",
                    "VERIFIED_INDICATOR",
                    "Indicates whether the contact value has been confirmed as usable by the Party.",
                    "YES_NO_INDICATOR",
                    mandatory=True,
                ),
                _attribute(
                    "Preferred Indicator",
                    "PREFERRED_INDICATOR",
                    "Indicates whether this is the Party's preferred route for the associated channel.",
                    "YES_NO_INDICATOR",
                    mandatory=True,
                ),
                _attribute(
                    "Valid From Date",
                    "VALID_FROM_DATE",
                    "The date from which the contact point may be used for servicing.",
                    "DATE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Address",
            "ADDRESS",
            "Captures a geographically meaningful postal or residential location associated with a Party.",
            (
                _attribute(
                    "Address Identifier",
                    "ADDRESS_ID",
                    "A stable identity for an address record used in servicing or correspondence.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Party associated with the address.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Address Type Code",
                    "ADDRESS_TYPE_CODE",
                    "Distinguishes residential, correspondence and other address purposes.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Address Line",
                    "ADDRESS_LINE",
                    "Contains the street and building information needed to locate the address.",
                    "SHORT_TEXT",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Municipality Name",
                    "MUNICIPALITY_NAME",
                    "Names the town or municipality used to route correspondence and determine jurisdiction.",
                    "NAME",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Postal Code",
                    "POSTAL_CODE",
                    "Identifies the postal delivery area within the recorded country.",
                    "POSTAL_CODE",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Country Code",
                    "COUNTRY_CODE",
                    "Identifies the country in which the address is located.",
                    "COUNTRY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Valid From Date",
                    "VALID_FROM_DATE",
                    "The date from which the address is treated as current for its stated purpose.",
                    "DATE",
                ),
                _attribute(
                    "Valid To Date",
                    "VALID_TO_DATE",
                    "The final date on which the address is considered current, when known.",
                    "DATE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Party Relationship",
            "PARTY_RELATIONSHIP",
            "Records a time-bounded association between two parties, such as household membership or legal representation.",
            (
                _attribute(
                    "Party Relationship Identifier",
                    "PARTY_RELATIONSHIP_ID",
                    "A stable identity for the association between two Party records.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Source Party Identifier",
                    "SOURCE_PARTY_ID",
                    "References the Party whose role or relationship is being described.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Target Party Identifier",
                    "TARGET_PARTY_ID",
                    "References the related Party participating on the other side of the association.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Relationship Type Code",
                    "RELATIONSHIP_TYPE_CODE",
                    "Classifies the association, for example household member, representative or guardian.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The first date on which the Party relationship is recognised.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective To Date",
                    "EFFECTIVE_TO_DATE",
                    "The final date on which the Party relationship remains effective, when applicable.",
                    "DATE",
                ),
                _attribute(
                    "Primary Relationship Indicator",
                    "PRIMARY_RELATIONSHIP_INDICATOR",
                    "Indicates whether this is the principal association of its type for the source Party.",
                    "YES_NO_INDICATOR",
                    mandatory=True,
                ),
            ),
        ),
    ),
)


POLICY_CONTRACT = LogicalDataModelDefinition(
    name="Policy & Insurance Contract Logical Data Model",
    code="POLICY_CONTRACT_LDM",
    description=(
        "Describes insurance contracts, their participants, coverages, insured "
        "objects, premiums and policy lifecycle events."
    ),
    version="1.0",
    types=COMMON_TYPES,
    entities=(
        LogicalEntityDefinition(
            "Insurance Policy",
            "INSURANCE_POLICY",
            "Defines the contractual arrangement under which an insurer provides specified cover for an agreed period.",
            (
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "A stable identity for the policy independent of numbering conventions and renewals.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Number",
                    "POLICY_NUMBER",
                    "The human-readable contract number communicated to policy participants.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                ),
                _attribute(
                    "Product Offering Code",
                    "PRODUCT_OFFERING_CODE",
                    "Identifies the insurance product and coverage package selected for the contract.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Policyholder Party Identifier",
                    "POLICYHOLDER_PARTY_ID",
                    "References the Party responsible for holding the insurance contract.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Effective Date",
                    "EFFECTIVE_DATE",
                    "The date on which contractual cover begins.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Expiration Date",
                    "EXPIRATION_DATE",
                    "The date on which the current policy term ends unless renewed.",
                    "DATE",
                ),
                _attribute(
                    "Policy Status Code",
                    "POLICY_STATUS_CODE",
                    "Describes the current contractual state, such as quoted, in force or cancelled.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Contract Currency Code",
                    "CONTRACT_CURRENCY_CODE",
                    "Identifies the currency used for policy-level monetary values.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Written Premium Amount",
                    "WRITTEN_PREMIUM_AMOUNT",
                    "The premium recorded for the policy term before later adjustments or settlements.",
                    "CURRENCY_AMOUNT",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Policyholder",
            "POLICYHOLDER",
            "Associates a Party with a policy in the contractual role of policyholder for an effective period.",
            (
                _attribute(
                    "Policyholder Role Identifier",
                    "POLICYHOLDER_ROLE_ID",
                    "A stable identity for one policyholder role assignment.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the insurance contract governed by this role assignment.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Party holding rights and obligations under the policy.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Role Code",
                    "ROLE_CODE",
                    "Clarifies the contractual capacity in which the Party holds the policy.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The date on which the Party became policyholder.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective To Date",
                    "EFFECTIVE_TO_DATE",
                    "The date on which the policyholder role ceased, when applicable.",
                    "DATE",
                ),
                _attribute(
                    "Role Status Code",
                    "ROLE_STATUS_CODE",
                    "Records whether the policyholder assignment is current, superseded or ended.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Insured Party",
            "INSURED_PARTY",
            "Associates a Party with an insurance policy as a person or organisation whose risk is covered.",
            (
                _attribute(
                    "Insured Party Role Identifier",
                    "INSURED_PARTY_ROLE_ID",
                    "A stable identity for one insured-party assignment on a policy.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the policy under which the Party receives protection.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the person or organisation whose exposure is insured.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Insured Role Code",
                    "INSURED_ROLE_CODE",
                    "Distinguishes the insured Party's role, such as principal insured or dependent.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Coverage Share Percentage",
                    "COVERAGE_SHARE_PERCENTAGE",
                    "Records the insured Party's allocated share where cover is divided among participants.",
                    "PERCENTAGE",
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The first date on which this Party is included as insured.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective To Date",
                    "EFFECTIVE_TO_DATE",
                    "The final date on which the Party remains insured, when applicable.",
                    "DATE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Coverage",
            "COVERAGE",
            "Specifies an insured peril or benefit and its applicable financial limits and conditions.",
            (
                _attribute(
                    "Coverage Identifier",
                    "COVERAGE_ID",
                    "A stable identity for an individual coverage provision within a policy.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the insurance policy that grants this coverage.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Coverage Code",
                    "COVERAGE_CODE",
                    "Identifies the named coverage provision within the product or contract.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Coverage Limit Amount",
                    "COVERAGE_LIMIT_AMOUNT",
                    "The maximum amount payable under the coverage before other contract terms are applied.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Deductible Amount",
                    "DEDUCTIBLE_AMOUNT",
                    "The amount retained by the insured before the coverage responds to a loss.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Coverage Currency Code",
                    "COVERAGE_CURRENCY_CODE",
                    "Identifies the currency in which coverage limits and deductibles are stated.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective Date",
                    "EFFECTIVE_DATE",
                    "The date on which this coverage provision begins to apply.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Expiration Date",
                    "EXPIRATION_DATE",
                    "The date on which the coverage provision ceases to apply.",
                    "DATE",
                ),
                _attribute(
                    "Coverage Status Code",
                    "COVERAGE_STATUS_CODE",
                    "Indicates whether the coverage is active, suspended or terminated.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Insured Object",
            "INSURED_OBJECT",
            "Represents a tangible or otherwise identifiable object whose exposure is included in a policy.",
            (
                _attribute(
                    "Insured Object Identifier",
                    "INSURED_OBJECT_ID",
                    "A stable identity for an item or location included in the policy's risk scope.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the policy under which the object is insured.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Object Type Code",
                    "OBJECT_TYPE_CODE",
                    "Classifies the insured subject, such as a dwelling, vehicle or equipment item.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Object Reference",
                    "OBJECT_REFERENCE",
                    "A source-recognised reference used to distinguish the insured object.",
                    "GENERIC_IDENTIFIER",
                ),
                _attribute(
                    "Object Description",
                    "OBJECT_DESCRIPTION",
                    "Summarises the characteristics that identify the object for underwriting and claims.",
                    "DESCRIPTION",
                ),
                _attribute(
                    "Risk Country Code",
                    "RISK_COUNTRY_CODE",
                    "Identifies the country in which the insured risk is primarily situated.",
                    "COUNTRY_CODE",
                ),
                _attribute(
                    "Insured Value Amount",
                    "INSURED_VALUE_AMOUNT",
                    "The declared or assessed value used to determine cover for the object.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Object Status Code",
                    "OBJECT_STATUS_CODE",
                    "Records whether the object remains included in the policy's current risk scope.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Premium",
            "PREMIUM",
            "Records an amount due or paid for a policy term, including its currency and collection schedule.",
            (
                _attribute(
                    "Premium Identifier",
                    "PREMIUM_ID",
                    "A stable identity for one premium charge or scheduled installment.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the policy for which the premium is charged.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Premium Amount",
                    "PREMIUM_AMOUNT",
                    "The amount charged for the applicable policy period or installment.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
                _attribute(
                    "Premium Currency Code",
                    "PREMIUM_CURRENCY_CODE",
                    "Identifies the currency in which the premium is payable.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Payment Frequency Code",
                    "PAYMENT_FREQUENCY_CODE",
                    "Describes how often the premium is scheduled for collection.",
                    "CODE",
                ),
                _attribute(
                    "Due Date",
                    "DUE_DATE",
                    "The date on which the premium installment is contractually due.",
                    "DATE",
                ),
                _attribute(
                    "Payment Status Code",
                    "PAYMENT_STATUS_CODE",
                    "Indicates whether the premium is pending, collected, overdue or reversed.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Premium Tax Amount",
                    "PREMIUM_TAX_AMOUNT",
                    "The tax component included in the premium where it is separately represented.",
                    "CURRENCY_AMOUNT",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Policy Transaction",
            "POLICY_TRANSACTION",
            "Captures a request or completed change that alters policy terms, participants or lifecycle state.",
            (
                _attribute(
                    "Policy Transaction Identifier",
                    "POLICY_TRANSACTION_ID",
                    "A stable identity for one policy change or servicing event.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the policy affected by the transaction.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Transaction Type Code",
                    "TRANSACTION_TYPE_CODE",
                    "Classifies the change, such as issue, endorsement, renewal or cancellation.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Received Date Time",
                    "RECEIVED_DATE_TIME",
                    "The timestamp at which the transaction entered the policy administration process.",
                    "DATE_TIME",
                    mandatory=True,
                ),
                _attribute(
                    "Effective Date",
                    "EFFECTIVE_DATE",
                    "The business date from which the requested policy change takes effect.",
                    "DATE",
                ),
                _attribute(
                    "Processing Status Code",
                    "PROCESSING_STATUS_CODE",
                    "Indicates whether the transaction is received, under review, completed or rejected.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Source Reference",
                    "SOURCE_REFERENCE",
                    "A reference that connects the transaction to its originating request or channel.",
                    "GENERIC_IDENTIFIER",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Policy Status History",
            "POLICY_STATUS_HISTORY",
            "Preserves the ordered policy states and reasons needed to explain contractual lifecycle decisions.",
            (
                _attribute(
                    "Policy Status History Identifier",
                    "POLICY_STATUS_HISTORY_ID",
                    "A stable identity for one recorded policy status interval.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the policy whose status history is recorded.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Policy Status Code",
                    "POLICY_STATUS_CODE",
                    "Records the policy lifecycle state that applied during this interval.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective Date Time",
                    "EFFECTIVE_DATE_TIME",
                    "The timestamp at which the recorded policy status became effective.",
                    "DATE_TIME",
                    mandatory=True,
                ),
                _attribute(
                    "End Date Time",
                    "END_DATE_TIME",
                    "The timestamp at which the policy moved to another status, when known.",
                    "DATE_TIME",
                ),
                _attribute(
                    "Change Reason Code",
                    "CHANGE_REASON_CODE",
                    "Classifies the business reason for entering or leaving the recorded status.",
                    "CODE",
                ),
                _attribute(
                    "Changed By Reference",
                    "CHANGED_BY_REFERENCE",
                    "Identifies the responsible process or authorised actor that recorded the transition.",
                    "GENERIC_IDENTIFIER",
                ),
            ),
        ),
    ),
)


CLAIMS = LogicalDataModelDefinition(
    name="Claims Logical Data Model",
    code="CLAIMS_LDM",
    description=(
        "Represents reported losses, claim participants, assessments, exposures, "
        "reserves, payments and claim lifecycle history."
    ),
    version="1.0",
    types=COMMON_TYPES,
    entities=(
        LogicalEntityDefinition(
            "Claim",
            "CLAIM",
            "Represents a request for insurance benefits arising from a reported event and assessed against policy cover.",
            (
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "A stable identity for the claim across notification, assessment and settlement.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Number",
                    "CLAIM_NUMBER",
                    "The reference communicated to claim participants and used in operational correspondence.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                ),
                _attribute(
                    "Policy Identifier",
                    "POLICY_ID",
                    "References the insurance policy against which the reported loss is considered.",
                    "POLICY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Claim Event Identifier",
                    "CLAIM_EVENT_ID",
                    "References the reported event that gave rise to the claim.",
                    "GENERIC_IDENTIFIER",
                    foreign=True,
                ),
                _attribute(
                    "Notification Date",
                    "NOTIFICATION_DATE",
                    "The date on which the insurer was notified of the potential loss.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Loss Date",
                    "LOSS_DATE",
                    "The date on which the insured event or damage is understood to have occurred.",
                    "DATE",
                ),
                _attribute(
                    "Claim Status Code",
                    "CLAIM_STATUS_CODE",
                    "Describes the current claim state, such as notified, assessed or settled.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Reported Loss Amount",
                    "REPORTED_LOSS_AMOUNT",
                    "The initial monetary estimate of the loss stated at claim notification.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Settlement Currency Code",
                    "SETTLEMENT_CURRENCY_CODE",
                    "Identifies the currency in which claim amounts are evaluated and settled.",
                    "CURRENCY_CODE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claimant",
            "CLAIMANT",
            "Associates a Party with a claim as the person or organisation seeking a benefit or settlement.",
            (
                _attribute(
                    "Claimant Role Identifier",
                    "CLAIMANT_ROLE_ID",
                    "A stable identity for one claimant's role on a claim.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "References the claim for which the Party is making or supporting a request.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the claimant Party whose loss or entitlement is being considered.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Claimant Role Code",
                    "CLAIMANT_ROLE_CODE",
                    "Distinguishes the claimant's capacity, such as policyholder, insured or representative.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Notification Date",
                    "NOTIFICATION_DATE",
                    "The date on which this Party first submitted or was associated with the claim.",
                    "DATE",
                ),
                _attribute(
                    "Claimant Status Code",
                    "CLAIMANT_STATUS_CODE",
                    "Indicates whether the claimant's identity and entitlement are under review or confirmed.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Contact Point Reference",
                    "CONTACT_POINT_REFERENCE",
                    "References an approved contact route used for claim communications.",
                    "GENERIC_IDENTIFIER",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claim Event",
            "CLAIM_EVENT",
            "Describes the incident or loss occurrence that is the factual basis for one or more claims.",
            (
                _attribute(
                    "Claim Event Identifier",
                    "CLAIM_EVENT_ID",
                    "A stable identity for the incident shared by its related claim records.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "References the claim associated with this reported incident.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Event Type Code",
                    "EVENT_TYPE_CODE",
                    "Classifies the occurrence, such as accidental damage, illness or property loss.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Occurred Date",
                    "OCCURRED_DATE",
                    "The calendar date on which the incident took place, as established from the available evidence.",
                    "DATE",
                ),
                _attribute(
                    "Reported Date Time",
                    "REPORTED_DATE_TIME",
                    "The time at which the incident information was recorded by the claims process.",
                    "DATE_TIME",
                    mandatory=True,
                ),
                _attribute(
                    "Loss Location Description",
                    "LOSS_LOCATION_DESCRIPTION",
                    "Describes the location relevant to investigation, jurisdiction and loss adjustment.",
                    "DESCRIPTION",
                    personal=True,
                    gdpr_rating="PERSONAL",
                ),
                _attribute(
                    "Cause Code",
                    "CAUSE_CODE",
                    "Classifies the reported cause used to route investigation and coverage assessment.",
                    "CODE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claim Exposure",
            "CLAIM_EXPOSURE",
            "Represents a distinct financial or coverage exposure evaluated within a claim.",
            (
                _attribute(
                    "Claim Exposure Identifier",
                    "CLAIM_EXPOSURE_ID",
                    "A stable identity for one exposure component within a claim.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "References the claim that contains this exposure.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Coverage Identifier",
                    "COVERAGE_ID",
                    "References the policy coverage considered for the exposure.",
                    "GENERIC_IDENTIFIER",
                    foreign=True,
                ),
                _attribute(
                    "Exposure Type Code",
                    "EXPOSURE_TYPE_CODE",
                    "Classifies the exposure, such as indemnity, expense or legal cost.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Initial Exposure Amount",
                    "INITIAL_EXPOSURE_AMOUNT",
                    "The first recorded estimate of the financial amount at risk.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Exposure Currency Code",
                    "EXPOSURE_CURRENCY_CODE",
                    "Identifies the currency used for exposure estimates.",
                    "CURRENCY_CODE",
                ),
                _attribute(
                    "Exposure Status Code",
                    "EXPOSURE_STATUS_CODE",
                    "Indicates whether the exposure is open, adjusted or closed.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claim Assessment",
            "CLAIM_ASSESSMENT",
            "Records a professional evaluation of claim evidence, liability, coverage or settlement value.",
            (
                _attribute(
                    "Claim Assessment Identifier",
                    "CLAIM_ASSESSMENT_ID",
                    "A stable identity for one documented assessment decision.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Exposure Identifier",
                    "CLAIM_EXPOSURE_ID",
                    "References the exposure component evaluated by this assessment.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Assessment Type Code",
                    "ASSESSMENT_TYPE_CODE",
                    "Classifies the review, such as liability, damage valuation or medical assessment.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Assessed Date Time",
                    "ASSESSED_DATE_TIME",
                    "The timestamp at which the assessment findings were recorded.",
                    "DATE_TIME",
                    mandatory=True,
                ),
                _attribute(
                    "Assessed Value Amount",
                    "ASSESSED_VALUE_AMOUNT",
                    "The monetary value supported by the assessment evidence.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Assessment Outcome Code",
                    "ASSESSMENT_OUTCOME_CODE",
                    "Records the decision or recommendation resulting from the assessment.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Assessor Reference",
                    "ASSESSOR_REFERENCE",
                    "Identifies the authorised role or service provider responsible for the assessment.",
                    "GENERIC_IDENTIFIER",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claim Payment",
            "CLAIM_PAYMENT",
            "Records an authorised payment or recovery settlement made in response to a claim.",
            (
                _attribute(
                    "Claim Payment Identifier",
                    "CLAIM_PAYMENT_ID",
                    "A stable identity for a claim disbursement or settlement.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "References the claim whose financial obligation is being settled.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Payee Party Identifier",
                    "PAYEE_PARTY_ID",
                    "References the Party receiving the payment.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Payment Amount",
                    "PAYMENT_AMOUNT",
                    "The amount authorised for transfer to the payee.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
                _attribute(
                    "Payment Currency Code",
                    "PAYMENT_CURRENCY_CODE",
                    "Identifies the currency in which the payment is made.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Payment Date",
                    "PAYMENT_DATE",
                    "The date on which the payment was released or settled.",
                    "DATE",
                ),
                _attribute(
                    "Payment Status Code",
                    "PAYMENT_STATUS_CODE",
                    "Indicates whether the payment is pending, released, settled or returned.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Accounting Entry Identifier",
                    "ACCOUNTING_ENTRY_ID",
                    "References the finance record generated when the payment is posted.",
                    "ACCOUNTING_IDENTIFIER",
                    foreign=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claim Reserve",
            "CLAIM_RESERVE",
            "Tracks an expected claim cost recognised for outstanding indemnity and expense obligations.",
            (
                _attribute(
                    "Claim Reserve Identifier",
                    "CLAIM_RESERVE_ID",
                    "A stable identity for one reserve measurement or adjustment.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "References the claim against which the reserve is held.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Claim Exposure Identifier",
                    "CLAIM_EXPOSURE_ID",
                    "References the exposure component to which the reserve applies.",
                    "GENERIC_IDENTIFIER",
                    foreign=True,
                ),
                _attribute(
                    "Reserve Type Code",
                    "RESERVE_TYPE_CODE",
                    "Distinguishes case indemnity, expense and other reserve categories.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Reserve Amount",
                    "RESERVE_AMOUNT",
                    "The current expected amount set aside for the covered obligation.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
                _attribute(
                    "Reserve Currency Code",
                    "RESERVE_CURRENCY_CODE",
                    "Identifies the currency in which the reserve is maintained.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective Date",
                    "EFFECTIVE_DATE",
                    "The date from which the reserve measurement is recognised.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Reserve Status Code",
                    "RESERVE_STATUS_CODE",
                    "Indicates whether the reserve remains open, adjusted or released.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Claim Status History",
            "CLAIM_STATUS_HISTORY",
            "Preserves the sequence of claim states and their effective times for audit and operational review.",
            (
                _attribute(
                    "Claim Status History Identifier",
                    "CLAIM_STATUS_HISTORY_ID",
                    "A stable identity for one recorded claim status interval.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Claim Identifier",
                    "CLAIM_ID",
                    "References the claim whose lifecycle state is recorded.",
                    "CLAIM_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Status Code",
                    "STATUS_CODE",
                    "Records the claim state that applied during this interval.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Status Effective Date Time",
                    "STATUS_EFFECTIVE_DATE_TIME",
                    "The timestamp at which the claim entered the recorded state.",
                    "DATE_TIME",
                    mandatory=True,
                ),
                _attribute(
                    "Status Reason",
                    "STATUS_REASON",
                    "Explains the business circumstance that caused the claim state to change.",
                    "SHORT_TEXT",
                ),
                _attribute(
                    "Status Changed By Reference",
                    "STATUS_CHANGED_BY_REFERENCE",
                    "Identifies the process or authorised role that recorded the transition.",
                    "GENERIC_IDENTIFIER",
                ),
                _attribute(
                    "Current Status Indicator",
                    "CURRENT_STATUS_INDICATOR",
                    "Indicates whether the interval represents the latest known claim state.",
                    "YES_NO_INDICATOR",
                    mandatory=True,
                ),
            ),
        ),
    ),
)


FINANCE_ACCOUNTING = LogicalDataModelDefinition(
    name="Finance & Accounting Logical Data Model",
    code="FINANCE_ACCOUNTING_LDM",
    description=(
        "Defines accounting entries, ledger structures, financial periods, "
        "organisational allocations, balances and currency references."
    ),
    version="1.0",
    types=COMMON_TYPES,
    entities=(
        LogicalEntityDefinition(
            "Accounting Entry",
            "ACCOUNTING_ENTRY",
            "Represents a financial event recorded in a journal and controlled by an accounting period.",
            (
                _attribute(
                    "Accounting Entry Identifier",
                    "ACCOUNTING_ENTRY_ID",
                    "A stable identity for one journal entry throughout posting and reconciliation.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Entry Number",
                    "ENTRY_NUMBER",
                    "The journal reference used by accounting staff to identify the recorded event.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                ),
                _attribute(
                    "Accounting Period Identifier",
                    "ACCOUNTING_PERIOD_ID",
                    "References the fiscal period in which the entry is recorded.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Legal Entity Account Identifier",
                    "LEGAL_ENTITY_ACCOUNT_ID",
                    "References the legal ledger context that owns the accounting entry.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Posting Date",
                    "POSTING_DATE",
                    "The date on which the entry affects the general ledger.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Document Date",
                    "DOCUMENT_DATE",
                    "The date shown by the underlying invoice, settlement or business document.",
                    "DATE",
                ),
                _attribute(
                    "Transaction Currency Code",
                    "TRANSACTION_CURRENCY_CODE",
                    "Identifies the currency in which the originating financial event was stated.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Entry Description",
                    "ENTRY_DESCRIPTION",
                    "Summarises the economic event represented by the journal entry.",
                    "DESCRIPTION",
                ),
                _attribute(
                    "Posting Status Code",
                    "POSTING_STATUS_CODE",
                    "Indicates whether the entry is prepared, posted, reversed or rejected.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Accounting Entry Line",
            "ACCOUNTING_ENTRY_LINE",
            "Represents one debit, credit or allocation line that contributes to an Accounting Entry.",
            (
                _attribute(
                    "Accounting Entry Line Identifier",
                    "ACCOUNTING_ENTRY_LINE_ID",
                    "A stable identity for one line within an accounting entry.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Accounting Entry Identifier",
                    "ACCOUNTING_ENTRY_ID",
                    "References the journal entry that contains this line.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Line Number",
                    "LINE_NUMBER",
                    "The deterministic sequence used to order lines within the entry.",
                    "INTEGER",
                    mandatory=True,
                ),
                _attribute(
                    "General Ledger Account Identifier",
                    "GENERAL_LEDGER_ACCOUNT_ID",
                    "References the account used to classify the line's financial impact.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Cost Centre Identifier",
                    "COST_CENTRE_ID",
                    "References the organisational unit charged or credited by the line.",
                    "GENERIC_IDENTIFIER",
                    foreign=True,
                ),
                _attribute(
                    "Debit Amount",
                    "DEBIT_AMOUNT",
                    "The debit value recorded for this line, when the transaction increases a debit balance.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Credit Amount",
                    "CREDIT_AMOUNT",
                    "The credit value recorded for this line, when the transaction increases a credit balance.",
                    "CURRENCY_AMOUNT",
                ),
                _attribute(
                    "Transaction Currency Code",
                    "TRANSACTION_CURRENCY_CODE",
                    "Identifies the currency in which the line amount was entered.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Line Description",
                    "LINE_DESCRIPTION",
                    "Explains the account-level purpose of the debit, credit or allocation.",
                    "DESCRIPTION",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "General Ledger Account",
            "GENERAL_LEDGER_ACCOUNT",
            "Defines an account in the chart of accounts used to classify posted financial activity.",
            (
                _attribute(
                    "General Ledger Account Identifier",
                    "GENERAL_LEDGER_ACCOUNT_ID",
                    "A stable identity for the account independent of its displayed account number.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Account Number",
                    "ACCOUNT_NUMBER",
                    "The chart-of-accounts number used to identify the ledger account in reporting.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                ),
                _attribute(
                    "Parent Account Identifier",
                    "PARENT_ACCOUNT_ID",
                    "References the next higher account when the chart is organised hierarchically.",
                    "ACCOUNTING_IDENTIFIER",
                    foreign=True,
                ),
                _attribute(
                    "Account Name",
                    "ACCOUNT_NAME",
                    "The business-facing name describing the account's purpose.",
                    "NAME",
                    mandatory=True,
                ),
                _attribute(
                    "Account Category Code",
                    "ACCOUNT_CATEGORY_CODE",
                    "Classifies the account as an asset, liability, equity, income or expense account.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Account Currency Code",
                    "ACCOUNT_CURRENCY_CODE",
                    "Identifies a currency restriction or default reporting currency for the account.",
                    "CURRENCY_CODE",
                ),
                _attribute(
                    "Posting Account Indicator",
                    "POSTING_ACCOUNT_INDICATOR",
                    "Indicates whether transactions may post directly to this account.",
                    "YES_NO_INDICATOR",
                    mandatory=True,
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The first date on which the account may be used for posting.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective To Date",
                    "EFFECTIVE_TO_DATE",
                    "The final date on which the account remains available for posting.",
                    "DATE",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Accounting Period",
            "ACCOUNTING_PERIOD",
            "Defines a fiscal interval used to control posting, close activities and financial reporting.",
            (
                _attribute(
                    "Accounting Period Identifier",
                    "ACCOUNTING_PERIOD_ID",
                    "A stable identity for a fiscal period within the finance ledger.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Fiscal Year",
                    "FISCAL_YEAR",
                    "The fiscal year to which the period belongs.",
                    "INTEGER",
                    mandatory=True,
                ),
                _attribute(
                    "Period Number",
                    "PERIOD_NUMBER",
                    "The sequence of the period within its fiscal year.",
                    "INTEGER",
                    mandatory=True,
                ),
                _attribute(
                    "Period Code",
                    "PERIOD_CODE",
                    "A compact reference used to label the fiscal interval in reporting.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Period Start Date",
                    "PERIOD_START_DATE",
                    "The first calendar date included in the fiscal interval.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Period End Date",
                    "PERIOD_END_DATE",
                    "The final calendar date included in the fiscal interval.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Period Status Code",
                    "PERIOD_STATUS_CODE",
                    "Indicates whether the period is open, closing or closed to posting.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Closed Date Time",
                    "CLOSED_DATE_TIME",
                    "The timestamp at which authorised period-close activity was completed.",
                    "DATE_TIME",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Cost Centre",
            "COST_CENTRE",
            "Represents an organisational responsibility area used to attribute operational costs.",
            (
                _attribute(
                    "Cost Centre Identifier",
                    "COST_CENTRE_ID",
                    "A stable identity for an organisational cost allocation unit.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Cost Centre Code",
                    "COST_CENTRE_CODE",
                    "The finance code used to select the cost centre during posting and planning.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Cost Centre Name",
                    "COST_CENTRE_NAME",
                    "The business-facing name of the organisational unit responsible for the costs.",
                    "NAME",
                    mandatory=True,
                ),
                _attribute(
                    "Owning Unit Code",
                    "OWNING_UNIT_CODE",
                    "Identifies the business unit accountable for the cost centre.",
                    "CODE",
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The date from which the cost centre may receive allocations.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective To Date",
                    "EFFECTIVE_TO_DATE",
                    "The final date on which the cost centre remains available for allocations.",
                    "DATE",
                ),
                _attribute(
                    "Cost Centre Status Code",
                    "COST_CENTRE_STATUS_CODE",
                    "Indicates whether the cost centre is active, suspended or closed.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Manager Reference",
                    "MANAGER_REFERENCE",
                    "Identifies the accountable manager through an enterprise-approved reference.",
                    "GENERIC_IDENTIFIER",
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Legal Entity Account",
            "LEGAL_ENTITY_ACCOUNT",
            "Defines the ledger and reporting context in which one legal organisation records financial activity.",
            (
                _attribute(
                    "Legal Entity Account Identifier",
                    "LEGAL_ENTITY_ACCOUNT_ID",
                    "A stable identity for one legal entity's accounting ledger context.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Party Identifier",
                    "PARTY_ID",
                    "References the Legal Entity Party that owns the accounting context.",
                    "PARTY_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Ledger Code",
                    "LEDGER_CODE",
                    "Identifies the ledger used to record the legal entity's financial activity.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Registration Country Code",
                    "REGISTRATION_COUNTRY_CODE",
                    "Identifies the jurisdiction in which the legal entity is registered.",
                    "COUNTRY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Base Currency Code",
                    "BASE_CURRENCY_CODE",
                    "Identifies the primary currency used for statutory ledger reporting.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Chart of Accounts Code",
                    "CHART_OF_ACCOUNTS_CODE",
                    "Identifies the account structure applied to the legal entity ledger.",
                    "CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The first date on which the accounting context is used for postings.",
                    "DATE",
                    mandatory=True,
                ),
                _attribute(
                    "Account Status Code",
                    "ACCOUNT_STATUS_CODE",
                    "Indicates whether the legal ledger context is active for accounting activity.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Financial Balance",
            "FINANCIAL_BALANCE",
            "Summarises an account's opening position, period movements and closing position for a reporting scope.",
            (
                _attribute(
                    "Financial Balance Identifier",
                    "FINANCIAL_BALANCE_ID",
                    "A stable identity for one account balance at a defined reporting grain.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "General Ledger Account Identifier",
                    "GENERAL_LEDGER_ACCOUNT_ID",
                    "References the account whose balance is summarised.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Accounting Period Identifier",
                    "ACCOUNTING_PERIOD_ID",
                    "References the period for which the balance is calculated.",
                    "GENERIC_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Legal Entity Account Identifier",
                    "LEGAL_ENTITY_ACCOUNT_ID",
                    "References the ledger context in which the balance is recognised.",
                    "ACCOUNTING_IDENTIFIER",
                    mandatory=True,
                    foreign=True,
                ),
                _attribute(
                    "Balance Currency Code",
                    "BALANCE_CURRENCY_CODE",
                    "Identifies the currency in which the balance amounts are stated.",
                    "CURRENCY_CODE",
                    mandatory=True,
                ),
                _attribute(
                    "Opening Balance Amount",
                    "OPENING_BALANCE_AMOUNT",
                    "The account position carried forward at the start of the accounting period.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
                _attribute(
                    "Debit Total Amount",
                    "DEBIT_TOTAL_AMOUNT",
                    "The sum of debit postings included in the reporting period.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
                _attribute(
                    "Credit Total Amount",
                    "CREDIT_TOTAL_AMOUNT",
                    "The sum of credit postings included in the reporting period.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
                _attribute(
                    "Closing Balance Amount",
                    "CLOSING_BALANCE_AMOUNT",
                    "The account position at the end of the accounting period after recorded movements.",
                    "CURRENCY_AMOUNT",
                    mandatory=True,
                ),
            ),
        ),
        LogicalEntityDefinition(
            "Currency",
            "CURRENCY",
            "Provides the currency identity and minor-unit conventions needed to interpret financial amounts.",
            (
                _attribute(
                    "Currency Code",
                    "CURRENCY_CODE",
                    "The three-letter identifier used to distinguish the monetary unit.",
                    "CURRENCY_CODE",
                    mandatory=True,
                    primary=True,
                ),
                _attribute(
                    "Currency Name",
                    "CURRENCY_NAME",
                    "The recognised name used to describe the currency to finance users.",
                    "NAME",
                    mandatory=True,
                ),
                _attribute(
                    "Numeric Currency Code",
                    "NUMERIC_CURRENCY_CODE",
                    "The numeric code used by systems that require a non-alphabetic currency reference.",
                    "CODE",
                ),
                _attribute(
                    "Minor Unit Decimal Places",
                    "MINOR_UNIT_DECIMAL_PLACES",
                    "The number of decimal places used for the currency's standard minor unit.",
                    "INTEGER",
                    mandatory=True,
                ),
                _attribute(
                    "Effective From Date",
                    "EFFECTIVE_FROM_DATE",
                    "The date from which the currency reference is considered valid for finance activity.",
                    "DATE",
                ),
                _attribute(
                    "Effective To Date",
                    "EFFECTIVE_TO_DATE",
                    "The final date on which the currency reference remains valid, when known.",
                    "DATE",
                ),
                _attribute(
                    "Currency Status Code",
                    "CURRENCY_STATUS_CODE",
                    "Indicates whether the currency is current, withdrawn or retained for historical reporting.",
                    "STATUS_CODE",
                    mandatory=True,
                ),
            ),
        ),
    ),
)


MODELS = (CUSTOMER_PARTY, POLICY_CONTRACT, CLAIMS, FINANCE_ACCOUNTING)


LOGICAL_RELATIONSHIPS = (
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "CUSTOMER",
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "is held by",
        "holds customer relationship",
        "A Customer relationship is held by one Party.",
        True,
    ),
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "CUSTOMER_PARTY_LDM",
        "NATURAL_PERSON",
        "has person details",
        "describes party",
        "The Natural Person record provides individual details for its Party.",
        True,
    ),
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "CUSTOMER_PARTY_LDM",
        "LEGAL_ENTITY",
        "has legal registration",
        "describes party",
        "The Legal Entity record provides registration details for its Party.",
        True,
    ),
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "CUSTOMER_PARTY_LDM",
        "CONTACT_POINT",
        "can be contacted through",
        "is contact route for",
        "A Party may have one or more channel-specific Contact Points.",
    ),
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "CUSTOMER_PARTY_LDM",
        "ADDRESS",
        "is associated with address",
        "is address for",
        "A Party may retain multiple Addresses for correspondence and residence.",
    ),
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "CUSTOMER_PARTY_LDM",
        "PARTY_IDENTIFIER",
        "is identified by",
        "identifies party",
        "A Party may be associated with identifiers issued by multiple authorities.",
    ),
    LogicalRelationshipDefinition(
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "CUSTOMER_PARTY_LDM",
        "PARTY_RELATIONSHIP",
        "participates in",
        "links parties",
        "A Party may participate in time-bounded relationships with other Parties.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "POLICY_CONTRACT_LDM",
        "POLICYHOLDER",
        "has policyholder",
        "holds policy",
        "An Insurance Policy has one or more effective Policyholder roles.",
        True,
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "POLICY_CONTRACT_LDM",
        "INSURED_PARTY",
        "covers party",
        "is insured under",
        "An Insurance Policy may cover multiple Insured Parties.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "POLICY_CONTRACT_LDM",
        "COVERAGE",
        "includes coverage",
        "is included in policy",
        "An Insurance Policy comprises one or more Coverage provisions.",
        True,
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "COVERAGE",
        "POLICY_CONTRACT_LDM",
        "INSURED_OBJECT",
        "applies to object",
        "is covered by provision",
        "A Coverage provision may apply to one or more Insured Objects.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "POLICY_CONTRACT_LDM",
        "PREMIUM",
        "generates premium",
        "is charged under policy",
        "An Insurance Policy may generate recurring or adjusted Premium charges.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "POLICY_CONTRACT_LDM",
        "POLICY_TRANSACTION",
        "is changed by",
        "changes policy",
        "A Policy Transaction records a requested or completed change to the Insurance Policy.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "POLICY_CONTRACT_LDM",
        "POLICY_STATUS_HISTORY",
        "has status history",
        "records status of policy",
        "A Policy Status History records the sequence of policy lifecycle states.",
        True,
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "CLAIMS_LDM",
        "CLAIMANT",
        "is submitted by",
        "submits claim",
        "A Claim may have multiple Claimants with distinct roles.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "CLAIMS_LDM",
        "CLAIM_EVENT",
        "arises from",
        "gives rise to claim",
        "A Claim is evaluated against the Claim Event reported as its cause.",
        True,
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "CLAIMS_LDM",
        "CLAIM_EXPOSURE",
        "contains exposure",
        "is exposure for claim",
        "A Claim may be divided into financial or coverage-specific Claim Exposures.",
        True,
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM_EXPOSURE",
        "CLAIMS_LDM",
        "CLAIM_ASSESSMENT",
        "is evaluated by",
        "assesses exposure",
        "A Claim Exposure may be assessed more than once as evidence develops.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "CLAIMS_LDM",
        "CLAIM_PAYMENT",
        "results in payment",
        "settles claim",
        "A Claim may result in multiple authorised Claim Payments.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "CLAIMS_LDM",
        "CLAIM_RESERVE",
        "maintains reserve",
        "is reserve for claim",
        "A Claim may maintain reserve values that change as the expected cost is reviewed.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "CLAIMS_LDM",
        "CLAIM_STATUS_HISTORY",
        "has status history",
        "records status of claim",
        "A Claim Status History preserves the ordered operational states of the claim.",
        True,
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY_LINE",
        "contains line",
        "belongs to entry",
        "An Accounting Entry is represented by its debit and credit Accounting Entry Lines.",
        True,
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY_LINE",
        "FINANCE_ACCOUNTING_LDM",
        "GENERAL_LEDGER_ACCOUNT",
        "posts to account",
        "receives posting",
        "Each Accounting Entry Line is classified by a General Ledger Account.",
        True,
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_PERIOD",
        "belongs to period",
        "contains accounting entry",
        "An Accounting Entry is assigned to the Accounting Period that governs its posting date.",
        True,
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "FINANCE_ACCOUNTING_LDM",
        "LEGAL_ENTITY_ACCOUNT",
        "belongs to ledger context",
        "records entity activity",
        "An Accounting Entry is recorded in one Legal Entity Account.",
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY_LINE",
        "FINANCE_ACCOUNTING_LDM",
        "COST_CENTRE",
        "is allocated to",
        "receives cost allocation",
        "An Accounting Entry Line may be allocated to a Cost Centre.",
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "FINANCIAL_BALANCE",
        "FINANCE_ACCOUNTING_LDM",
        "GENERAL_LEDGER_ACCOUNT",
        "summarises account",
        "is summarised by balance",
        "A Financial Balance summarises one General Ledger Account for a period and ledger context.",
        True,
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "FINANCIAL_BALANCE",
        "FINANCE_ACCOUNTING_LDM",
        "CURRENCY",
        "is expressed in currency",
        "is currency for balance",
        "A Financial Balance is interpreted using its associated Currency.",
        True,
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "POLICYHOLDER",
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "references party",
        "is policyholder on",
        "The Policyholder role identifies the existing Party responsible for the policy.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "INSURED_PARTY",
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "references party",
        "is insured under policy",
        "The Insured Party role identifies an existing Party record.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIMANT",
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "references party",
        "is claimant on",
        "The Claimant role identifies an existing Party record.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM",
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "relates to policy",
        "has related claim",
        "The claim is evaluated against the referenced Insurance Policy.",
    ),
    LogicalRelationshipDefinition(
        "CLAIMS_LDM",
        "CLAIM_PAYMENT",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "generates accounting entry",
        "records claim payment",
        "A settled Claim Payment may generate a finance Accounting Entry.",
    ),
    LogicalRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "PREMIUM",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "generates accounting entry",
        "records premium",
        "A collected Premium may generate a finance Accounting Entry.",
    ),
    LogicalRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "LEGAL_ENTITY_ACCOUNT",
        "CUSTOMER_PARTY_LDM",
        "LEGAL_ENTITY",
        "records legal entity",
        "has accounting context",
        "A Legal Entity Account is maintained for an existing Legal Entity Party.",
    ),
)


MODEL_RELATIONSHIPS = (
    LogicalDataModelRelationshipDefinition(
        "POLICY_CONTRACT_LDM",
        "CUSTOMER_PARTY_LDM",
        "DEPENDS_ON",
        "Policy participant roles use the shared Customer and Party identities.",
    ),
    LogicalDataModelRelationshipDefinition(
        "CLAIMS_LDM",
        "POLICY_CONTRACT_LDM",
        "DEPENDS_ON",
        "Claim coverage and liability are evaluated against insurance policies.",
    ),
    LogicalDataModelRelationshipDefinition(
        "CLAIMS_LDM",
        "CUSTOMER_PARTY_LDM",
        "DEPENDS_ON",
        "Claimants and payees are resolved through the shared Party identities.",
    ),
    LogicalDataModelRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "POLICY_CONTRACT_LDM",
        "RELATED_TO",
        "Policy premiums may generate accounting entries in the Finance model.",
    ),
    LogicalDataModelRelationshipDefinition(
        "FINANCE_ACCOUNTING_LDM",
        "CLAIMS_LDM",
        "RELATED_TO",
        "Claim payments and reserves contribute to financial accounting activity.",
    ),
)


# The portfolio is curated from operational subjects, with shared Party/Policy/Claims/Finance identities reused.


def _implemented_type(native: str) -> LogicalDataTypeDefinition:
    """Normalize reviewed physical value types without turning amounts, dates or booleans into text."""
    size = re.search(r"\((\d+)(?:,(\d+))?\)", native)
    length = (
        int(size.group(1)) if size and native.startswith(("VARCHAR", "CHAR")) else None
    )
    precision = int(size.group(1)) if size and native.startswith("DECIMAL") else None
    scale = (
        int(size.group(2))
        if size and size.group(2) and native.startswith("DECIMAL")
        else None
    )
    base = (
        "string"
        if native.startswith(("VARCHAR", "CHAR"))
        else "text"
        if native == "TEXT"
        else "decimal"
        if native.startswith("DECIMAL")
        else "integer"
        if native in {"BIGINT", "INTEGER"}
        else "boolean"
        if native == "BOOLEAN"
        else "datetime"
        if native == "DATETIME"
        else "date"
        if native == "DATE"
        else None
    )
    if base is None:
        raise ValueError(f"Unsupported curated physical type {native!r}.")
    code = "IMPLEMENTED_" + re.sub(r"[^A-Z0-9]+", "_", native).strip("_")
    label = f"Text ({length} characters)" if length else base.title()
    return LogicalDataTypeDefinition(
        code,
        label,
        f"A {base} value used by the reviewed operational implementation; physical constraints remain recorded on its Asset.",
        base,
        length,
        precision,
        scale,
    )


def _operational_portfolio() -> tuple[
    tuple[LogicalDataModelDefinition, ...], tuple[PhysicalEntityMappingDefinition, ...]
]:
    """Assemble semantic subjects from explicit scoped fields, keeping unimplemented legacy filler out."""
    old_models = {model.code: model for model in MODELS[:4]}
    old_entities = {
        (model.code, entity.code): entity
        for model in old_models.values()
        for entity in model.entities
    }
    business_objects = {
        (model.domain_key, obj.key): obj
        for model in BUSINESS_MODELS
        for obj in model.objects
    }
    business_attributes = {
        (model.domain_key, attribute.key): attribute
        for model in BUSINESS_MODELS
        for attribute in model.attributes
    }
    subject_fields: dict[tuple[str, str], dict[str, str]] = {}
    primary_codes: dict[tuple[str, str], str] = {}
    definitions: dict[tuple[str, str], tuple[str, str]] = {}
    physical: list[PhysicalEntityMappingDefinition] = []

    # Preserve shared semantic codes referenced by Business Rules, but retain only reviewed implemented fields.
    for model_code, entity_code, domain, table, kind, primary, fields in CORE_SUBJECTS:
        key = model_code, entity_code
        original = old_entities[key]
        definitions[key] = original.name, original.definition
        primary_codes[key] = primary
        subject_fields[key] = {code: native for code, _column, native in fields}
        physical.append(
            PhysicalEntityMappingDefinition(
                model_code,
                entity_code,
                SOURCE_CODES[domain],
                table,
                kind,
                tuple(
                    PhysicalAttributeMappingDefinition(code, column)
                    for code, column, _native in fields
                ),
                domain,
            )
        )

    for blueprint in OBJECT_BLUEPRINTS:
        key = blueprint.model_code, blueprint.entity_code
        fields = dict(PHYSICAL_FIELDS[blueprint.domain_key, blueprint.table_name])
        available = subject_fields.setdefault(key, {})
        original = business_objects[blueprint.domain_key, blueprint.object_key]
        definitions.setdefault(
            key, (blueprint.entity_code.replace("_", " ").title(), original.definition)
        )
        existing = next(
            (
                p
                for p in physical
                if (p.model_code, p.entity_code, p.domain_key, p.table_name)
                == (*key, blueprint.domain_key, blueprint.table_name)
            ),
            None,
        )
        mappings = (
            {
                a.logical_attribute_code: a.physical_attribute_name
                for a in existing.attributes
            }
            if existing
            else {}
        )
        if key not in primary_codes:
            primary_codes[key] = f"{blueprint.entity_code}_ID"
            primary_column = f"{blueprint.table_name}_id"
            available[primary_codes[key]] = fields[primary_column]
            mappings[primary_codes[key]] = primary_column
        for binding in blueprint.attributes:
            # Secondary implementations are declared separately; no global column-name fallback is allowed.
            if binding.column_name not in fields:
                continue
            native = fields[binding.column_name]
            available[binding.logical_code] = native
            mappings[binding.logical_code] = binding.column_name
        if existing:
            physical.remove(existing)
        physical.append(
            PhysicalEntityMappingDefinition(
                *key,
                SOURCE_CODES[blueprint.domain_key],
                blueprint.table_name,
                blueprint.mapping_type,
                tuple(
                    PhysicalAttributeMappingDefinition(code, column)
                    for code, column in mappings.items()
                ),
                blueprint.domain_key,
            )
        )

    for model_code, entity_code, domain, table, kind, fields in SECONDARY_SUBJECTS:
        key = model_code, entity_code
        for code, _column, native in fields:
            previous = subject_fields[key].get(code)
            if (
                previous is not None
                and _implemented_type(previous).base_data_type
                != _implemented_type(native).base_data_type
            ):
                raise ValueError(f"Incompatible shared Attribute {key}/{code}.")
            subject_fields[key].setdefault(code, native)
        # A shared implementation may also be the primary Business Object subject; retain one endpoint pair.
        existing = next(
            (
                p
                for p in physical
                if (p.model_code, p.entity_code, p.domain_key, p.table_name)
                == (*key, domain, table)
            ),
            None,
        )
        mappings = (
            {
                a.logical_attribute_code: a.physical_attribute_name
                for a in existing.attributes
            }
            if existing
            else {}
        )
        for code, column, _native in fields:
            if code in mappings and mappings[code] != column:
                raise ValueError(f"Conflicting physical field for {key}/{code}.")
            mappings[code] = column
        if existing:
            if existing.mapping_type != kind:
                raise ValueError(
                    f"Conflicting shared implementation scope for {key}/{table}."
                )
            physical.remove(existing)
        physical.append(
            PhysicalEntityMappingDefinition(
                *key,
                SOURCE_CODES[domain],
                table,
                kind,
                tuple(
                    PhysicalAttributeMappingDefinition(code, column)
                    for code, column in mappings.items()
                ),
                domain,
            )
        )

    # Foreign references add their precise contextual keys, rather than inferring relationships from names.
    reference_fields = [reference[:7] for reference in FOREIGN_REFERENCES] + list(
        REFERENCE_KEYS
    )
    for (
        model_code,
        entity_code,
        domain,
        table,
        code,
        column,
        native,
    ) in reference_fields:
        key = model_code, entity_code
        subject_fields[key][code] = native
        mapping = next(
            p
            for p in physical
            if (p.model_code, p.entity_code, p.domain_key, p.table_name)
            == (*key, domain, table)
        )
        if code not in {a.logical_attribute_code for a in mapping.attributes}:
            physical[physical.index(mapping)] = replace(
                mapping,
                attributes=(
                    *mapping.attributes,
                    PhysicalAttributeMappingDefinition(code, column),
                ),
            )

    # Each logical Attribute receives a credible datatype and a definition within its selected Entity.
    models: list[LogicalDataModelDefinition] = []
    for model_code in (*old_models, *MODEL_TITLES):
        entities: list[LogicalEntityDefinition] = []
        types: dict[str, LogicalDataTypeDefinition] = {}
        for key, fields in subject_fields.items():
            if key[0] != model_code:
                continue
            name, definition = definitions[key]
            old = old_entities.get(key)
            old_attributes = {a.code: a for a in old.attributes} if old else {}
            attributes: list[LogicalAttributeDefinition] = []
            for code, native in fields.items():
                data_type = _implemented_type(native)
                types[data_type.code] = data_type
                original = old_attributes.get(code)
                business = next(
                    (
                        business_attributes[b.domain_key, a.business_key]
                        for b in OBJECT_BLUEPRINTS
                        if (b.model_code, b.entity_code) == key
                        for a in b.attributes
                        if a.logical_code == code
                    ),
                    None,
                )
                label = original.name if original else code.replace("_", " ").title()
                meaning = (
                    original.definition
                    if original
                    else business.definition
                    if business
                    else f"The recorded {label.lower()} within {name}; its scoped implementation is declared explicitly in the domain blueprint."
                )
                attributes.append(
                    LogicalAttributeDefinition(
                        label,
                        code,
                        meaning,
                        data_type.code,
                        code == primary_codes[key],
                        code == primary_codes[key],
                        True
                        if any(
                            (r[0], r[1], r[4]) == (*key, code)
                            for r in FOREIGN_REFERENCES
                        )
                        else original.is_foreign_identifier
                        if original
                        else False,
                        original.is_functionally_mandatory if original else False,
                        original.is_personal_data if original else False,
                        original.gdpr_rating if original else None,
                    )
                )
            entities.append(
                LogicalEntityDefinition(name, key[1], definition, tuple(attributes))
            )
        original_model = old_models.get(model_code)
        title = original_model.name if original_model else MODEL_TITLES[model_code]
        description = (
            original_model.description
            if original_model
            else f"Operational {title.removesuffix(' Logical Data Model')} subjects curated from the domain's Product-backed tables, with typed attributes and explicit business meanings."
        )
        models.append(
            LogicalDataModelDefinition(
                title,
                model_code,
                description,
                "1.0.0",
                tuple(types.values()),
                tuple(entities),
            )
        )
    return tuple(models), tuple(physical)


MODELS, PHYSICAL_ENTITY_MAPPINGS = _operational_portfolio()
# Relationship names describe the referenced business key; nullable references justify optional targets.
LOGICAL_RELATIONSHIPS = (
    *LOGICAL_RELATIONSHIPS,
    *(
        LogicalRelationshipDefinition(
            model,
            entity,
            target_model,
            target_entity,
            f"references {code.lower().replace('_', ' ')}",
            f"is referenced by {entity.lower().replace('_', ' ')}",
            f"The operational {entity} record identifies its related {target_entity} through the explicitly represented {column} field; a missing reference does not assert a relationship.",
            False,
            "ZERO_OR_MANY",
            "ZERO_OR_ONE",
            code,
            target_code,
        )
        for model, entity, _domain, _table, code, column, _native, target_model, target_entity, target_code in FOREIGN_REFERENCES
    ),
)
MODEL_RELATIONSHIPS = (
    *MODEL_RELATIONSHIPS,
    LogicalDataModelRelationshipDefinition(
        "BANKING_LDM",
        "FINANCE_ACCOUNTING_LDM",
        "DEPENDS_ON",
        "Banking monetary amounts reuse the governed Currency reference concept.",
    ),
    LogicalDataModelRelationshipDefinition(
        "INTERNATIONAL_LDM",
        "CUSTOMER_PARTY_LDM",
        "RELATED_TO",
        "International organization context reuses the shared Legal Entity concept rather than duplicating it.",
    ),
)

# Retained as an empty compatibility export for callers of the former projection portfolio.
DOMAIN_LINKAGE_MODELS: tuple[LogicalDataModelDefinition, ...] = ()


def validate_definitions() -> None:
    """Reject incomplete, unstable or internally inconsistent demo declarations."""
    expected_codes = {
        "CUSTOMER_PARTY_LDM",
        "POLICY_CONTRACT_LDM",
        "CLAIMS_LDM",
        "FINANCE_ACCOUNTING_LDM",
    }
    model_by_code = {model.code: model for model in MODELS}
    expected_codes.update(MODEL_TITLES)
    if (
        len(model_by_code) != len(expected_codes)
        or set(model_by_code) != expected_codes
    ):
        raise ValueError(
            "The logical demo portfolio must define the shared models and all domain projections."
        )

    code_pattern = re.compile(r"^[A-Z][A-Z0-9_]*$")
    for model in MODELS:
        if not model.name.strip() or not model.description.strip() or not model.version:
            raise ValueError(
                f"Logical Data Model {model.code!r} has incomplete metadata."
            )
        if not model.entities:
            raise ValueError(
                f"Logical Data Model {model.code!r} requires implemented subjects."
            )
        if len({item.code for item in model.entities}) != len(model.entities):
            raise ValueError(
                f"Logical Data Model {model.code!r} has duplicate entity codes."
            )
        if len({item.code for item in model.types}) != len(model.types):
            raise ValueError(
                f"Logical Data Model {model.code!r} has duplicate datatype codes."
            )
        type_codes = {item.code for item in model.types}
        for data_type in model.types:
            if (
                not code_pattern.fullmatch(data_type.code)
                or not data_type.description.strip()
            ):
                raise ValueError(
                    f"Logical Data Type {data_type.code!r} has invalid metadata."
                )
            if data_type.default_scale is not None and (
                data_type.default_precision is None
                or data_type.default_scale > data_type.default_precision
            ):
                raise ValueError(
                    f"Logical Data Type {data_type.code!r} has an invalid scale."
                )
        for entity in model.entities:
            if not code_pattern.fullmatch(entity.code):
                raise ValueError(f"Logical Entity {entity.code!r} has an invalid code.")
            if not entity.definition.strip() or len(entity.attributes) < 2:
                raise ValueError(f"Logical Entity {entity.code!r} is incomplete.")
            if len({item.code for item in entity.attributes}) != len(entity.attributes):
                raise ValueError(
                    f"Logical Entity {entity.code!r} has duplicate attribute codes."
                )
            if not any(item.is_primary_identifier for item in entity.attributes):
                raise ValueError(
                    f"Logical Entity {entity.code!r} needs a primary identifier."
                )
            for attribute in entity.attributes:
                if (
                    not code_pattern.fullmatch(attribute.code)
                    or not attribute.definition.strip()
                    or attribute.type_code not in type_codes
                ):
                    raise ValueError(
                        f"Logical Attribute {entity.code}.{attribute.code} has invalid metadata or datatype."
                    )

    if sum(len(model.entities) for model in MODELS) < 32:
        raise ValueError("The logical demo portfolio requires at least 32 entities.")
    if (
        sum(len(entity.attributes) for model in MODELS for entity in model.entities)
        < 192
    ):
        raise ValueError(
            "The logical demo portfolio requires complete typed attributes."
        )
    for relationship in LOGICAL_RELATIONSHIPS:
        source = model_by_code[relationship.model_code]
        target = model_by_code[relationship.target_model_code]
        if relationship.source_entity_code not in {
            item.code for item in source.entities
        }:
            raise ValueError(
                f"Unknown relationship source {relationship.source_entity_code!r}."
            )
        if relationship.target_entity_code not in {
            item.code for item in target.entities
        }:
            raise ValueError(
                f"Unknown relationship target {relationship.target_entity_code!r}."
            )
        if (relationship.source_attribute_code is None) != (
            relationship.target_attribute_code is None
        ):
            raise ValueError(
                "A relationship must declare both contextual attribute endpoints or neither."
            )
        if relationship.source_attribute_code is not None:
            source_entity = next(
                e for e in source.entities if e.code == relationship.source_entity_code
            )
            target_entity = next(
                e for e in target.entities if e.code == relationship.target_entity_code
            )
            if relationship.source_attribute_code not in {
                a.code for a in source_entity.attributes
            } or relationship.target_attribute_code not in {
                a.code for a in target_entity.attributes
            }:
                raise ValueError(
                    f"Unknown relationship attribute pair for {relationship.name}."
                )
        if not relationship.name.strip() or not relationship.definition.strip():
            raise ValueError("Logical Relationships require a name and definition.")
    for relationship in MODEL_RELATIONSHIPS:
        if (
            relationship.source_model_code not in model_by_code
            or relationship.target_model_code not in model_by_code
            or relationship.source_model_code == relationship.target_model_code
            or relationship.relationship_type
            not in {"RELATED_TO", "EXTENDS", "SPECIALIZES", "DEPENDS_ON", "SUPERSEDES"}
        ):
            raise ValueError(
                "A Logical Data Model relationship has invalid endpoints or type."
            )
    implementation_keys = [
        (
            mapping.model_code,
            mapping.entity_code,
            mapping.domain_key,
            mapping.table_name,
        )
        for mapping in PHYSICAL_ENTITY_MAPPINGS
    ]
    if len(implementation_keys) != len(set(implementation_keys)):
        raise ValueError(
            "A physical implementation must have one scoped Entity-to-table declaration."
        )
    for mapping in PHYSICAL_ENTITY_MAPPINGS:
        model = model_by_code.get(mapping.model_code)
        if model is None or mapping.entity_code not in {
            item.code for item in model.entities
        }:
            raise ValueError(
                f"Physical mapping has unknown entity {mapping.entity_code!r}."
            )
        entity = next(
            item for item in model.entities if item.code == mapping.entity_code
        )
        attribute_codes = {item.code for item in entity.attributes}
        pairs = [
            (item.logical_attribute_code, item.physical_attribute_name)
            for item in mapping.attributes
        ]
        if len(pairs) != len(set(pairs)):
            raise ValueError(
                f"Duplicate physical Attribute mapping for {mapping.entity_code!r}."
            )
        if any(
            item.logical_attribute_code not in attribute_codes
            for item in mapping.attributes
        ):
            raise ValueError(
                f"Physical mapping for {mapping.entity_code!r} has unknown attributes."
            )
