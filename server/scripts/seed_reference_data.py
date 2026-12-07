"""Seed insurance group domains, governance users and business vocabulary for development/demo."""

from __future__ import annotations

import argparse
import json
import logging
import unicodedata
from dataclasses import dataclass, replace

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

# Register cross-feature models before services construct ORM aliases.
from app.audit.context import AuditContext, bind_audit_context
from app.audit.service import set_audit_actor
from app.core.database import model_registry  # noqa: F401

# isort: split
from app.business_terms import service as term_service
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate
from app.business_values.model import BusinessValue
from app.core.config import application_environment
from app.core.database.migrations import require_current_revision
from app.core.database.session import SessionLocal, engine
from app.core.security import hash_password
from app.domains.model import Domain
from app.glossaries import service as glossary_service
from app.glossaries.model import Glossary
from app.glossaries.schemas import GlossaryWrite
from app.relationships import service as relationship_service
from app.relationships import type_service
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.policy import can_create_relationship_between
from app.relationships.schemas import RelationshipCreate
from app.use_cases.model import UseCase, UseCaseActivity, UseCaseActivityType
from app.use_cases.schemas import UseCaseWrite
from app.use_cases.service import link_business_terms, validate_use_case_references
from app.use_cases.strategic_definitions import STRATEGIC_FIELDS
from app.use_cases.strategic_schemas import StrategicFields
from app.use_cases.strategy import apply_strategy
from app.users.domain_responsibility import (
    DomainResponsibilityRole,
    UserDomainResponsibility,
)
from app.users.model import User
from scripts.progress import announce, seed_stage
from scripts.reference_catalog import ASSOCIATIONS, CATALOG, COUNTRIES, HIERARCHIES
from scripts.reference_use_cases import USE_CASES, UseCaseDefinition
from scripts.seed_bootstrap import (
    ADMIN_USERNAME,
    LOCAL_SOURCE_CODE,
    bootstrap_administrator,
    bootstrap_source,
    scan_local_source,
)
from scripts.seed_critical_data_elements import seed_cdes
from scripts.seed_data_products import run_data_product_phase

FIXTURE_PASSWORD = "fixture-password"


@dataclass(frozen=True)
class DomainDefinition:
    key: str
    name: str
    description: str
    people: tuple[tuple[str, str], ...]
    parent_key: str | None = None


# People are ordered: owner, lead steward, then four data stewards.
DOMAINS = (
    DomainDefinition(
        "customer",
        "Customer",
        "The Customer domain covers data about customers, prospects, business partners "
        "and the relationships the insurer maintains with them. It provides a consistent view "
        "of those parties and supports customer servicing, "
        "communication, insights, analytics and customer-oriented processes across "
        "the organisation.",
        (
            ("Emma", "van Dijk"),
            ("Thomas", "de Boer"),
            ("Sophie", "Jansen"),
            ("Lucas", "Vermeer"),
            ("Eva", "Smit"),
            ("Milan", "de Vries"),
        ),
    ),
    DomainDefinition(
        "finance",
        "Finance",
        "The Finance domain covers data used for financial accounting, controlling "
        "and financial reporting across the insurance group. It includes financial positions, "
        "transactions, balances, cost and profit information and other data required "
        "to understand and report the financial performance and position of the "
        "organisation.",
        (
            ("Nora", "Bakker"),
            ("Daan", "Visser"),
            ("Julia", "Mulder"),
            ("Finn", "Bos"),
            ("Lotte", "Vos"),
            ("Bram", "Peters"),
        ),
    ),
    DomainDefinition(
        "hr",
        "Human Resources",
        "The Human Resources domain covers data about the insurer's workforce and organisation "
        "from a people perspective. It includes information related to employees, "
        "positions, organisational structures, workforce administration and other HR "
        "processes required to manage and support that workforce.",
        (
            ("Sara", "Hendriks"),
            ("Jasper", "Dekker"),
            ("Tess", "van Leeuwen"),
            ("Ruben", "Brouwer"),
            ("Fleur", "de Groot"),
            ("Niels", "van Dam"),
        ),
    ),
    DomainDefinition(
        "it",
        "Information Technology",
        "The Information Technology domain covers data describing and supporting the insurer's "
        "technology landscape. It includes information about applications, "
        "infrastructure, platforms, services, technology components and IT operations "
        "required to manage and understand the insurer's IT environment.",
        (
            ("Lena", "Schneider"),
            ("Felix", "Weber"),
            ("Clara", "Fischer"),
            ("Oscar", "Wagner"),
            ("Hanna", "Becker"),
            ("Jonas", "Hoffmann"),
        ),
    ),
    DomainDefinition(
        "re",
        "Reinsurance",
        "The Reinsurance domain covers data related to the insurer's reinsurance activities "
        "and arrangements. It includes information used to manage reinsurance "
        "contracts, exposures, counterparties, premiums, claims and other information "
        "required to understand and manage reinsurance activities.",
        (
            ("Amelie", "Laurent"),
            ("Hugo", "Moreau"),
            ("Camille", "Petit"),
            ("Louis", "Garnier"),
            ("Elise", "Rousseau"),
            ("Maxime", "Faure"),
        ),
    ),
    DomainDefinition(
        "risk",
        "Risk",
        "The Risk domain covers data used to identify, measure, monitor, manage and "
        "report risks across the insurance group. It supports risk management and risk-control "
        "processes and provides information needed for risk assessment, oversight, "
        "modelling, regulatory reporting and decision-making.",
        (
            ("Freja", "Nielsen"),
            ("Emil", "Larsen"),
            ("Astrid", "Jensen"),
            ("Viktor", "Andersen"),
            ("Ingrid", "Dahl"),
            ("Soren", "Lund"),
        ),
    ),
    DomainDefinition(
        "bank",
        "Banking",
        "The Banking domain covers data related to banking products, customers and "
        "banking operations. It includes information required to provide and manage "
        "banking services, such as accounts, savings, mortgages, loans, transactions "
        "and associated operational processes.",
        (
            ("Giulia", "Romano"),
            ("Matteo", "Ricci"),
            ("Chiara", "Conti"),
            ("Luca", "Marino"),
            ("Elena", "Gallo"),
            ("Marco", "Riva"),
        ),
    ),
    DomainDefinition(
        "life",
        "Life & Pensions",
        "The Life & Pensions domain covers data related to life insurance and pension "
        "products and their associated business processes. It includes information "
        "about policies, contracts, participants, premiums, benefits, claims and "
        "other data required to administer and manage life and pension products.",
        (
            ("Ines", "Costa"),
            ("Tiago", "Pereira"),
            ("Mariana", "Sousa"),
            ("Duarte", "Almeida"),
            ("Beatriz", "Rocha"),
            ("Rafael", "Mendes"),
        ),
    ),
    DomainDefinition(
        "nonlife",
        "Non-Life",
        "The Non-Life domain covers data related to non-life insurance products and "
        "their associated business processes. It includes information about policies, "
        "coverages, insured objects, premiums, claims and other data required to "
        "provide and manage property, casualty and other non-life insurance products.",
        (
            ("Zofia", "Nowak"),
            ("Adam", "Kowalski"),
            ("Maja", "Wisniewska"),
            ("Piotr", "Zielinski"),
            ("Alicja", "Kaminska"),
            ("Tomasz", "Wojcik"),
        ),
    ),
    DomainDefinition(
        "int",
        "International",
        "The International domain covers data related to the insurance group's international "
        "businesses and operations. It provides the domain structure for data managed "
        "by business units in different countries, allowing locally "
        "managed data and data products to be organised consistently within the insurance group's "
        "data governance model.",
        (
            ("Leonie", "van Beek"),
            ("Stijn", "Kuiper"),
            ("Noor", "Meijer"),
            ("Wouter", "Post"),
            ("Anouk", "Prins"),
            ("Floris", "van Rijn"),
        ),
    ),
)


DOMAINS += tuple(
    DomainDefinition(
        country.key,
        country.name,
        f"Fictional demo portfolio for {country.emphasis}; not a statement about "
        f"actual {country.name} operations or local legal requirements.",
        country.people,
        parent_key="int",
    )
    for country in COUNTRIES
)


def username(definition: DomainDefinition, position: int) -> str:
    return email(*definition.people[position]).split("@", 1)[0]


def email(firstname: str, lastname: str) -> str:
    # Display names retain their spelling; deterministic login identities use ASCII.
    def local(value: str) -> str:
        normalized = unicodedata.normalize(
            "NFKD", value.translate(str.maketrans("łŁ", "lL"))
        )
        return normalized.encode("ascii", "ignore").decode().lower().replace(" ", "")

    return f"{local(firstname)}.{local(lastname)}@example.test"


@dataclass(frozen=True)
class SeedResult:
    domains: int = 0
    users: int = 0
    steward_assignments: int = 0
    glossaries: int = 0
    business_terms: int = 0
    relationship_types: int = 0
    term_relationships: int = 0
    unsupported_candidates: tuple[str, ...] = ()
    use_cases: int = 0
    use_case_term_links: int = 0


def _seed_catalog(
    db: Session, domains: dict[str, Domain], people: dict[str, list[User]]
) -> tuple[SeedResult, dict[tuple[str, str], BusinessTerm]]:
    glossary_count = term_count = type_count = relationship_count = 0
    terms: dict[tuple[str, str], BusinessTerm] = {}
    types: dict[tuple[int, str], RelationshipType] = {}
    glossaries: dict[int, Glossary] = {}
    new_terms: dict[int, bool] = {}
    for domain_key, definitions in CATALOG.items():
        domain = domains[domain_key]
        lead = people[domain_key][1]
        ordinal = 0
        for definition in definitions:
            announce(
                f"Reference / Glossary {definition.name}: Business Terms and relationship types "
                f"(Data Domain: {domain.name})"
            )
            matches = list(
                db.scalars(
                    select(Glossary).where(
                        Glossary.domain_id == domain.id,
                        Glossary.name == definition.name,
                    )
                )
            )
            if len(matches) > 1:
                raise RuntimeError(f"Multiple glossaries named {definition.name!r}.")
            glossary = matches[0] if matches else None
            if glossary is None:
                glossary = glossary_service.create_glossary(
                    GlossaryWrite(
                        name=definition.name,
                        description=definition.description,
                        domain_id=domain.id,
                        glossary_owner_id=lead.id,
                        # New demo glossaries share the catalogue's explicit cross-glossary vocabulary.
                        allow_incoming_cross_glossary_relationships=True,
                        allow_outgoing_cross_glossary_relationships=True,
                    ),
                    db,
                    lead,
                    commit=False,
                )
                glossary_count += 1
            elif glossary.glossary_owner_id != lead.id:
                raise RuntimeError(
                    f"Glossary {definition.name!r} has a different owner."
                )
            glossaries[glossary.id] = glossary
            kit = type_service.add_starter_types(db, glossary.id, lead, commit=False)
            type_count += kit.created_count
            for item in db.scalars(
                select(RelationshipType).where(
                    RelationshipType.glossary_id == glossary.id
                )
            ):
                types[(glossary.id, item.key)] = item

            for name, definition_text in definition.terms:
                owner = people[domain_key][2 + ordinal % 4]
                matches = list(
                    db.scalars(
                        select(BusinessTerm).where(
                            BusinessTerm.glossary_id == glossary.id,
                            BusinessTerm.name == name,
                        )
                    )
                )
                if len(matches) > 1:
                    raise RuntimeError(
                        f"Multiple terms named {name!r} in {definition.name!r}."
                    )
                term = matches[0] if matches else None
                if term is None:
                    term = term_service.create_term(
                        db,
                        BusinessTermCreate(
                            glossary_id=glossary.id,
                            name=name,
                            definition=definition_text,
                            business_term_owner_id=owner.id,
                        ),
                        owner,
                        commit=False,
                    )
                    # Only newly created terms may be automatically published.
                    new_terms[term.id] = ordinal < 16
                    term_count += 1
                elif term.business_term_owner_id != owner.id:
                    raise RuntimeError(f"Business term {name!r} has a different owner.")
                terms[(domain_key, name)] = term
                ordinal += 1

    announce("Reference / Business Term relationships")
    skipped: list[str] = []
    defaults = {definition.key: definition for definition in type_service.STARTER_TYPES}
    for domain_key in CATALOG:
        candidates = (
            *HIERARCHIES[domain_key],
            *(
                (source, "related_to", target)
                for source, target in ASSOCIATIONS[domain_key]
            ),
        )
        for source_name, key, target_name in candidates:
            source = terms[(domain_key, source_name)]
            target = terms[(domain_key, target_name)]
            relationship_type = types.get((source.glossary_id, key))
            default = defaults[key]
            reason = None
            if relationship_type is None:
                reason = "Starter Kit type is missing"
            elif relationship_type.state != "active":
                reason = "Starter Kit type is retired"
            elif any(
                getattr(relationship_type, field) != getattr(default, field)
                for field in (
                    "label",
                    "inverse_label",
                    "hierarchical",
                    "acyclic",
                    "allow_self",
                )
            ):
                reason = "Starter Kit type semantics or direction were customized"
            elif source.archived or target.archived:
                reason = "an endpoint is archived"
            elif not can_create_relationship_between(
                glossaries[source.glossary_id], glossaries[target.glossary_id]
            ):
                # Reruns preserve a glossary owner's decision to restrict new links.
                reason = "cross-glossary relationships are disabled"
            if reason:
                skipped.append(
                    f"{domain_key}: {source_name} [{key}] {target_name}: {reason}"
                )
                continue
            assert relationship_type is not None
            existing = list(
                db.scalars(
                    select(BusinessTermRelationship).where(
                        BusinessTermRelationship.subject_term_id == source.id,
                        BusinessTermRelationship.relationship_type_id
                        == relationship_type.id,
                        BusinessTermRelationship.object_term_id == target.id,
                    )
                )
            )
            if existing:
                if all(item.state == "retired" for item in existing):
                    skipped.append(
                        f"{domain_key}: {source_name} [{key}] {target_name}: "
                        "relationship was retired; preserving user decision"
                    )
                continue
            actor = db.get(User, source.business_term_owner_id)
            if actor is None:
                raise RuntimeError(f"Owner of {source_name!r} is unavailable.")
            relationship_service.create_relationship(
                db,
                source.id,
                RelationshipCreate(
                    relationship_type_id=relationship_type.id,
                    object_term_id=target.id,
                ),
                actor,
                commit=False,
            )
            relationship_count += 1

    announce("Reference / Business Term publications")
    for (domain_key, _), term in terms.items():
        if new_terms.get(term.id):
            # Lead Data Stewards approve publication while Stewards retain term ownership.
            actor = people[domain_key][1]
            if term.working_revision_id is None:
                raise RuntimeError(f"Cannot publish new term {term.name!r}.")
            term_service.publish_working_revision(
                db,
                term.id,
                term.working_revision_id,
                actor,
                term.row_version,
                commit=False,
            )
    return SeedResult(
        glossaries=glossary_count,
        business_terms=term_count,
        relationship_types=type_count,
        term_relationships=relationship_count,
        unsupported_candidates=tuple(skipped),
    ), terms


def _seed_case_activities(
    db: Session, use_case: UseCase, definition: UseCaseDefinition, position: int
) -> None:
    # Vary the amount of detail across demo Use Cases and preserve any activities already authored.
    target = 1 + position % 3
    existing = list(
        db.scalars(
            select(UseCaseActivity.name).where(
                UseCaseActivity.use_case_id == use_case.id
            )
        )
    )
    count = len(existing)
    subject = definition.terms[0] if definition.terms else "source data"
    examples: tuple[tuple[str, str, UseCaseActivityType], ...] = (
        (
            f"Validate {subject.lower()} records"
            if definition.terms
            else "Validate source data",
            f"Check the completeness and consistency of {subject.lower()} before applying it to {definition.name}.",
            "manual",
        ),
        (
            "Refresh inputs for analysis",
            f"Combine current {subject.lower()} with the other governed inputs used in {definition.name}.",
            "automated",
        ),
        (
            "Review findings and decide next steps",
            f"Review the results for {definition.name} and agree which actions support the intended business outcome.",
            "hybrid",
        ),
    )
    for name, description, activity_type in examples:
        if count >= target:
            break
        if name not in existing:
            db.add(
                UseCaseActivity(
                    use_case_id=use_case.id,
                    name=name,
                    description=description,
                    activity_type=activity_type,
                )
            )
            count += 1


def _seed_use_cases(
    db: Session,
    domains: dict[str, Domain],
    people: dict[str, list[User]],
    terms: dict[tuple[str, str], BusinessTerm],
) -> tuple[int, int]:
    created = links = 0
    for key, definitions in USE_CASES.items():
        domain = domains[key]
        announce(
            f"Reference / Use Cases, Business Values and Term links: {domain.name}"
        )
        for position, definition in enumerate(definitions):
            owner = people[key][position]
            matches = list(
                db.scalars(
                    select(UseCase).where(
                        UseCase.domain_id == domain.id,
                        UseCase.name == definition.name,
                    )
                )
            )
            if len(matches) > 1:
                raise RuntimeError(f"Multiple Use Cases named {definition.name!r}.")
            use_case = matches[0] if matches else None
            if use_case is None:
                data = UseCaseWrite(
                    name=definition.name,
                    description=definition.description,
                    business_objective=definition.business_objective,
                    type=definition.type,
                    use_case_owner_id=owner.id,
                    domain_id=domain.id,
                    status="active"
                    if position < 2
                    else "proposed"
                    if position == 2
                    else "retired",
                )
                validate_use_case_references(data, db)
                # Trusted seed writes do not grant editor roles to demo identities.
                use_case = UseCase(
                    **data.model_dump(exclude={"business_term_ids"} | STRATEGIC_FIELDS)
                )
                db.add(use_case)
                db.flush()
                # Preserve the reference benefit as a separately managed qualitative record.
                db.add(
                    BusinessValue(
                        use_case_id=use_case.id,
                        name="Expected business value",
                        value_type="QUALITATIVE",
                        category="OTHER",
                        frequency="ONE_OFF",
                        impact="MEDIUM",
                        description=definition.expected_value,
                        source="MANUAL",
                    )
                )
                created += 1
            elif use_case.use_case_owner_id != owner.id:
                raise RuntimeError(
                    f"Use Case {definition.name!r} has a different owner."
                )
            _seed_case_activities(db, use_case, definition, position)
            # Apply explicit demonstration assessments only to records with no author-maintained strategy.
            if (
                definition.strategic_importance is not None
                and use_case.strategic_assessed_at is None
                and use_case.strategic_assessed_by_user_id is None
                and use_case.strategic_importance is None
                and not use_case.strategic_driver_codes
                and not (use_case.strategic_justification or "").strip()
            ):
                # The domain's seeded accountable owner makes this synthetic demo assessment; reruns preserve real assessments.
                assessor = db.get(User, domain.functional_owner_id)
                if assessor is None:
                    raise RuntimeError(
                        "Strategic demo assessment requires the Data Domain functional owner"
                    )
                # Earlier seeded rows keep their own attribution before the assessor takes over.
                db.flush()
                set_audit_actor(db, assessor)
                apply_strategy(
                    db,
                    use_case,
                    StrategicFields.model_validate(
                        {
                            "strategic_importance": definition.strategic_importance,
                            "strategic_drivers": definition.strategic_drivers,
                            "strategic_justification": definition.strategic_justification,
                        }
                    ),
                    assessor,
                )
            # Flush earlier receipts before term linking switches to its own accountable actor.
            db.flush()
            term_ids = [terms[(key, name)].id for name in definition.terms]
            links += link_business_terms(db, use_case, term_ids, owner)
    return created, links


def seed(db: Session) -> SeedResult:
    """Create missing reference records atomically using an idle session.

    Existing domain content is preserved. Conflicting identities, ownership or
    assignments abort the entire seed rather than overwrite user-managed data.
    """
    domains_created = users_created = assignments_created = 0
    password_hash: str | None = None
    seeded_domains: dict[str, Domain] = {}
    seeded_people: dict[str, list[User]] = {}
    with db.begin():
        # Synthetic identities and domain assignments are written by the seed, not a signed-in user.
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        for definition in DOMAINS:
            announce(
                f"Reference / Users, Data Domain and stewardship assignments: {definition.name}"
            )
            domains = list(
                db.scalars(select(Domain).where(Domain.name == definition.name))
            )
            if len(domains) > 1:
                raise RuntimeError(f"Multiple domains named {definition.name!r}.")
            domain = domains[0] if domains else None
            people: list[User] = []
            # The required domain owner must exist before a domain can be inserted.
            for position, (firstname, lastname) in enumerate(definition.people):
                handle = username(definition, position)
                address = email(firstname, lastname)
                matches = list(
                    db.scalars(
                        select(User).where(
                            or_(User.username == handle, User.email == address)
                        )
                    )
                )
                if len(matches) > 1:
                    raise RuntimeError(f"Conflicting demo identity {handle!r}.")
                user = matches[0] if matches else None
                if user is not None:
                    if (
                        user.username != handle
                        or user.email != address
                        or user.firstname != firstname
                        or user.lastname != lastname
                        or user.role != "guest"
                    ):
                        raise RuntimeError(f"Conflicting demo user {handle!r}.")
                else:
                    if password_hash is None:
                        password_hash = hash_password(FIXTURE_PASSWORD)
                    user = User(
                        username=handle,
                        firstname=firstname,
                        lastname=lastname,
                        email=address,
                        password=password_hash,
                        role="guest",
                    )
                    db.add(user)
                    db.flush()
                    users_created += 1
                people.append(user)

            owner = people[0]
            parent_id = (
                seeded_domains[definition.parent_key].id
                if definition.parent_key is not None
                else None
            )
            if domain is None:
                domain = Domain(
                    name=definition.name,
                    description=definition.description,
                    functional_owner_id=owner.id,
                    parent_domain_id=parent_id,
                )
                db.add(domain)
                db.flush()
                domains_created += 1
            elif domain.functional_owner_id != owner.id:
                raise RuntimeError(
                    f"Domain {definition.name!r} has a different functional owner; "
                    "no changes were made."
                )
            elif domain.parent_domain_id != parent_id:
                raise RuntimeError(
                    f"Domain {definition.name!r} has a different parent; "
                    "existing hierarchy was preserved."
                )

            for position, user in enumerate(people):
                role: DomainResponsibilityRole = (
                    "data_domain_owner"
                    if position == 0
                    else "lead_data_steward"
                    if position == 1
                    else "steward"
                )
                assignment = db.scalar(
                    select(UserDomainResponsibility).where(
                        UserDomainResponsibility.domain_id == domain.id,
                        UserDomainResponsibility.user_id == user.id,
                    )
                )
                if assignment is None:
                    db.add(
                        UserDomainResponsibility(
                            domain_id=domain.id,
                            user_id=user.id,
                            role=role,
                            created_by_user_id=owner.id,
                        )
                    )
                    if role != "data_domain_owner":
                        assignments_created += 1
                elif assignment.role != role:
                    raise RuntimeError(
                        f"Conflicting stewardship assignment for {user.username!r}."
                    )
            db.flush()
            seeded_domains[definition.key] = domain
            seeded_people[definition.key] = people
        result, terms = _seed_catalog(db, seeded_domains, seeded_people)
        use_cases, use_case_links = _seed_use_cases(
            db,
            seeded_domains,
            seeded_people,
            terms,
        )
    return replace(
        result,
        domains=domains_created,
        users=users_created,
        steward_assignments=assignments_created,
        use_cases=use_cases,
        use_case_term_links=use_case_links,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm", action="store_true", help="actually write demo data"
    )
    parser.add_argument(
        "--development-database",
        required=True,
        help="acknowledge the exact configured database is development/demo, not production",
    )
    parser.add_argument(
        "--source-system-code",
        default=LOCAL_SOURCE_CODE,
        help="stable code for the configured local PostgreSQL bootstrap source",
    )
    parser.add_argument(
        "--cde-administrator-username",
        help="explicit existing global administrator for optional enterprise CDE examples",
    )
    parser.add_argument(
        "--classification-administrator-username",
        help="existing global administrator for optional confidentiality assignments; defaults to the CDE administrator",
    )
    parser.add_argument(
        "--with-data-issues",
        action="store_true",
        help="append the Data Issue demo after all domain Product and DQ prerequisites already exist",
    )
    parser.add_argument(
        "--defer-data-use-contracts",
        action="store_true",
        help="create ODCS contracts later, after optional domain Product seeds",
    )
    parser.add_argument(
        "--bootstrap-scan-timeout",
        type=float,
        default=300,
        help="maximum seconds for mandatory local discovery (default 300)",
    )
    args = parser.parse_args()
    if not 0 < args.bootstrap_scan_timeout <= 3600:
        parser.error(
            "--bootstrap-scan-timeout must be greater than zero and at most 3600"
        )
    database_name = engine.url.database
    if application_environment() == "PRODUCTION":
        raise SystemExit("Reference demo seeds cannot run in production.")
    if args.development_database != database_name:
        raise SystemExit("Development database acknowledgement does not match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    # Migrations and local discovery must succeed before reference records are written.
    try:
        with seed_stage("Reference / Database migration verification"):
            require_current_revision()
        with seed_stage("Reference / Administrator account"):
            actor_id = bootstrap_administrator()
        with seed_stage(
            "Reference / PostgreSQL Source System and encrypted connection"
        ):
            source_id = bootstrap_source(actor_id, args.source_system_code)
        with seed_stage("Reference / PostgreSQL metadata discovery"):
            bootstrap_run_id = scan_local_source(source_id, args.bootstrap_scan_timeout)
    except RuntimeError as error:
        raise SystemExit(f"Bootstrap stopped: {error}") from None
    except HTTPException as error:
        # Existing service errors are already public and explain actionable ownership or identity conflicts.
        raise SystemExit(f"Bootstrap stopped: {error.detail}") from None
    except Exception:  # noqa: BLE001 -- CLI boundary must not expose database credentials
        raise SystemExit(
            "Bootstrap failed. Check local PostgreSQL settings, encryption and scan health; later seeds were not run."
        ) from None
    args.cde_administrator_username = args.cde_administrator_username or ADMIN_USERNAME
    with SessionLocal() as db:
        with seed_stage(
            "Reference / Users, Data Domains, Glossaries, Business Terms and Use Cases"
        ):
            result = seed(db)
        # CDEs reuse the committed reference catalogue and the bootstrap Administrator.
        try:
            with (
                seed_stage("Reference / Critical Data Elements and CDE Tags"),
                db.begin(),
            ):
                cdes = seed_cdes(db, args.cde_administrator_username)
        except RuntimeError as error:
            raise SystemExit(f"CDE seed stopped: {error}") from None
    print(
        f"CDEs: created {cdes.created}, preserved {cdes.skipped}, unavailable {len(cdes.unavailable)}, new CDE Tag assignments {cdes.tag_assignments}."
    )
    for message in cdes.unavailable:
        print(f"Unavailable: {message}")
    print(
        f"Created {result.domains} domains, {result.users} users and "
        f"{result.steward_assignments} stewardship assignments. "
        f"New demo accounts use the development-only password: {FIXTURE_PASSWORD}"
    )
    print(
        f"Created {result.glossaries} glossaries, {result.business_terms} business terms, "
        f"{result.relationship_types} Starter Kit types and "
        f"{result.term_relationships} term relationships. "
        f"Unsupported relationship candidates: {len(result.unsupported_candidates)}."
    )
    for candidate in result.unsupported_candidates:
        print(f"Skipped: {candidate}")
    print(
        f"Created {result.use_cases} Use Cases and "
        f"{result.use_case_term_links} Use Case-to-Business Term links."
    )
    print(
        f"Created or found: {len(DOMAINS)} domains, "
        f"{sum(len(domain.people) for domain in DOMAINS)} users, "
        f"{sum(len(items) for items in CATALOG.values())} glossaries, "
        f"{sum(len(g.terms) for items in CATALOG.values() for g in items)} business terms; "
        f"{sum(len(items) for items in USE_CASES.values())} Use Cases."
    )
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        with seed_stage(
            "Reference / Data Products, memberships, Tags and business Comments"
        ):
            products = run_data_product_phase(
                args.source_system_code,
                scan_run_id=bootstrap_run_id,
                require_odcs_outputs=True,
            )
    except RuntimeError as error:
        raise SystemExit(f"Data Product seed stopped: {error}") from None
    except HTTPException as error:
        raise SystemExit(f"Data Product seed stopped: {error.detail}") from None
    except IntegrityError:
        raise SystemExit(
            "Data Product seed rolled back: a concurrent write or integrity constraint "
            "prevented allocation. No partial product changes were saved."
        ) from None
    print(
        f"Scan {products.scan_run_id} succeeded. Created {products.products} Data Products, "
        f"{products.asset_links} asset links, {products.use_case_links} Use Case links "
        f"and {products.business_term_links} draft Business Term links."
    )
    print(
        f"Created {products.tags} global Tags and {products.tag_assignments} business Tag assignments. "
        f"Created {products.comments} Comments, {products.comment_revisions} revisions and "
        f"{products.deleted_comments} soft-deletion examples."
    )
    print(f"Asset availability: {dict(products.availability)}")
    for allocation in products.allocations:
        print(
            f"{allocation.product_key}: {allocation.asset_type} "
            f"{allocation.asset_name!r} (asset {allocation.asset_id}) -- {allocation.reason}"
        )
    # Confidentiality decisions follow every business entity and Tag phase, without changing their transactions.
    from scripts.seed_classifications import report, seed_classifications

    administrator = (
        args.classification_administrator_username or args.cde_administrator_username
    )
    if administrator:
        with (
            seed_stage("Reference / Confidentiality classifications"),
            SessionLocal() as db,
            db.begin(),
        ):
            classifications = seed_classifications(db, administrator)
        report(classifications)
    else:
        print(
            "Classification assignments unavailable: supply an existing global administrator with --classification-administrator-username."
        )

    # Issue history is an explicit final phase; never create or reset missing DAP/DQ prerequisites implicitly.
    if args.with_data_issues:
        from scripts.seed_data_issues import run_seed

        try:
            with seed_stage("Reference / Data Issues"):
                issues = run_seed(database_name=args.development_database)
        except RuntimeError as error:
            raise SystemExit(f"Data Issue phase stopped: {error}") from None
        print(json.dumps(issues, indent=2, sort_keys=True))

    # Consumer contracts are the final stage, after publication, metadata classifications and optional issue examples.
    if args.defer_data_use_contracts:
        # A fresh extended catalogue must finish publishing domain Products before consumer scope is captured.
        print(
            "ODCS contracts deferred; run scripts.seed_data_use_contract_odcs after the optional domain seeds."
        )
        return
    from scripts.seed_data_use_contract_odcs import run_seed as seed_contracts

    try:
        with seed_stage("Reference / ODCS Data Use Contracts and approvals"):
            contracts = seed_contracts(database_name=args.development_database)
    except (RuntimeError, HTTPException) as error:
        detail = error.detail if isinstance(error, HTTPException) else str(error)
        raise SystemExit(f"ODCS seed stopped: {detail}") from None
    print(json.dumps(contracts, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
