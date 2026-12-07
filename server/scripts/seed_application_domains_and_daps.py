"""Seed domain teams and one offline enterprise Unity Catalog for demo use.

Run after `scripts.seed_reference_data` against an explicitly acknowledged
development database:

    uv run python -m scripts.seed_application_domains_and_daps \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_catalog import COUNTRIES
from scripts.reference_unity_domain_catalogs import SOURCE_CODE, SOURCE_NAME
from scripts.seed_reference_data import DOMAINS

DEMO_MARKER = "[Marketplace application-domain and DAP demo seed]"


@dataclass(frozen=True)
class ApplicationDomainAndDAPDefinition:
    domain_key: str
    application_domain_name: str
    application_domain_description: str
    source_system_code: str
    source_system_name: str
    source_system_description: str


DEFINITIONS = (
    ApplicationDomainAndDAPDefinition(
        "customer",
        "Customer Applications",
        "Representative demo application domain for the Customer Data Domain, "
        "covering applications that support customer and party information.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for customer profile, party, contact, consent and "
        "segmentation data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "finance",
        "Finance and Accounting",
        "Representative demo application domain for the Finance Data Domain, "
        "covering financial accounting, controlling and reporting applications.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for ledger, journal, cost-centre, account, reporting "
        "and reconciliation data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "hr",
        "Workforce Management",
        "Representative demo application domain for the Human Resources Data "
        "Domain, covering workforce and organisational applications.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for employee, organisation, position, capacity, "
        "learning and workforce data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "it",
        "Technology and IT Services",
        "Representative demo application domain for the Information Technology "
        "Data Domain, covering technology landscape and service applications.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for application, infrastructure, platform, service "
        "and technology-operations metadata. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "re",
        "Reinsurance Management",
        "Representative demo application domain for the Reinsurance Data Domain, "
        "covering reinsurance contracts, exposures and related processes.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for reinsurance agreements, counterparties, "
        "premiums, exposures and claims data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "risk",
        "Risk Management",
        "Representative demo application domain for the Risk Data Domain, "
        "covering risk assessment, oversight and control applications.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for risk exposures, controls, incidents, assessments, "
        "scenarios and risk metrics. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "bank",
        "Banking Services",
        "Representative demo application domain for the Banking Data Domain, "
        "covering banking products, accounts and operational applications.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for accounts, savings, mortgages, loans, transactions "
        "and banking operations data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "life",
        "Life and Pensions Administration",
        "Representative demo application domain for the Life & Pensions Data "
        "Domain, covering life and pension product administration.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for life and pension policies, contracts, participants, "
        "premiums and benefits data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "nonlife",
        "Non-Life Insurance Management",
        "Representative demo application domain for the Non-Life Data Domain, "
        "covering property, casualty and other non-life insurance applications.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for non-life policies, coverages, insured objects, "
        "premiums and claims data. No connection or credentials are configured.",
    ),
    ApplicationDomainAndDAPDefinition(
        "int",
        "International Business Management",
        "Representative demo application domain for the International Data Domain, "
        "covering locally managed data across international business units.",
        SOURCE_CODE,
        SOURCE_NAME,
        "Representative demo DAP for locally managed data, country operations and "
        "cross-business reporting. No connection or credentials are configured.",
    ),
)


DEFINITIONS += tuple(
    ApplicationDomainAndDAPDefinition(
        country.key,
        f"{country.name} Business Applications",
        f"Fictional applications supporting {country.emphasis}.",
        SOURCE_CODE,
        SOURCE_NAME,
        f"Fictional DAP for {country.emphasis}. No connection or credentials are configured.",
    )
    for country in COUNTRIES
)


@dataclass(frozen=True)
class SeedResult:
    application_domains: int = 0
    source_systems: int = 0
    owner_responsibilities: int = 0


def _resolve_domains_and_owners(db: Session) -> dict[str, tuple[Domain, User]]:
    """Resolve canonical seeded domains and their assigned Domain Owners."""
    resolved: dict[str, tuple[Domain, User]] = {}
    for definition in DOMAINS:
        domains = list(db.scalars(select(Domain).where(Domain.name == definition.name)))
        if len(domains) != 1:
            raise RuntimeError(
                f"Expected exactly one existing Data Domain {definition.name!r}; "
                f"found {len(domains)}. Run scripts.seed_reference_data first and "
                "resolve any duplicate or missing domain."
            )
        domain = domains[0]
        assignments = list(
            db.scalars(
                select(UserDomainResponsibility).where(
                    UserDomainResponsibility.domain_id == domain.id,
                    UserDomainResponsibility.role == "data_domain_owner",
                )
            )
        )
        if (
            len(assignments) != 1
            or assignments[0].user_id != domain.functional_owner_id
        ):
            raise RuntimeError(
                f"Data Domain {domain.name!r} must have exactly one "
                "data_domain_owner responsibility matching functional_owner_id; "
                "run or repair scripts.seed_reference_data."
            )
        owner = db.get(User, domain.functional_owner_id)
        if owner is None:
            raise RuntimeError(
                f"Functional owner for Data Domain {domain.name!r} is unavailable."
            )
        resolved[definition.key] = (domain, owner)
    return resolved


def _get_application_domain(
    db: Session,
    definition: ApplicationDomainAndDAPDefinition,
    domain: Domain,
    owner: User,
) -> tuple[ApplicationDomain, bool, bool]:
    """Create or refresh only an Application Domain marked as this demo seed's record."""
    matches = list(
        db.scalars(
            select(ApplicationDomain).where(
                ApplicationDomain.name == definition.application_domain_name
            )
        )
    )
    if len(matches) > 1:
        raise RuntimeError(
            f"Multiple Application Domains named "
            f"{definition.application_domain_name!r}."
        )
    application_domain = matches[0] if matches else None
    expected_description = (
        f"{DEMO_MARKER} Representative Application Domain for the "
        f"{domain.name} Data Domain. {definition.application_domain_description}"
    )
    created = application_domain is None
    if application_domain is None:
        application_domain = ApplicationDomain(
            name=definition.application_domain_name,
            description=expected_description,
            application_domain_owner_id=owner.id,
        )
        db.add(application_domain)
        db.flush()
    else:
        if not application_domain.description.startswith(DEMO_MARKER):
            raise RuntimeError(
                f"Application Domain {definition.application_domain_name!r} "
                "already exists and is not identified as this demo seed's record."
            )
        if application_domain.application_domain_owner_id != owner.id:
            raise RuntimeError(
                f"Demo Application Domain {definition.application_domain_name!r} "
                "has a different owner; preserving the existing record."
            )
        if application_domain.parent_application_domain_id is not None:
            raise RuntimeError(
                f"Demo Application Domain {definition.application_domain_name!r} "
                "has a parent; preserving the existing hierarchy."
            )
        application_domain.description = expected_description

    owner_responsibilities = list(
        db.scalars(
            select(UserApplicationDomainResponsibility).where(
                UserApplicationDomainResponsibility.application_domain_id
                == application_domain.id,
                UserApplicationDomainResponsibility.role == "application_domain_owner",
            )
        )
    )
    if owner_responsibilities and (
        len(owner_responsibilities) != 1
        or owner_responsibilities[0].user_id != owner.id
    ):
        raise RuntimeError(
            f"Application Domain {definition.application_domain_name!r} has "
            "conflicting owner responsibilities; preserving existing assignments."
        )
    responsibility_created = not owner_responsibilities
    if responsibility_created:
        db.add(
            UserApplicationDomainResponsibility(
                user_id=owner.id,
                application_domain_id=application_domain.id,
                role="application_domain_owner",
            )
        )
    return application_domain, created, responsibility_created


def seed(db: Session) -> SeedResult:
    """Preserve every domain team and ensure the shared platform has published mappings."""
    domain_keys = {domain.key for domain in DOMAINS}
    definition_keys = {definition.domain_key for definition in DEFINITIONS}
    if (
        domain_keys != definition_keys
        or len(DEFINITIONS) != len(DOMAINS)
        or len(definition_keys) != len(DEFINITIONS)
    ):
        raise RuntimeError(
            "Application Domain and DAP definitions must cover each reference "
            "Data Domain exactly once."
        )

    application_domains_created = source_systems_created = responsibilities_created = 0
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        domains_and_owners = _resolve_domains_and_owners(db)
        for definition in DEFINITIONS:
            domain, owner = domains_and_owners[definition.domain_key]
            application_domain, created, responsibility_created = (
                _get_application_domain(db, definition, domain, owner)
            )
            application_domains_created += int(created)
            responsibilities_created += int(responsibility_created)
    # Platform custody is separate from the eighteen delegated domain teams.
    from scripts.seed_unity_domain_policy import ensure_source_policy

    source_systems_created = ensure_source_policy(db)
    return SeedResult(
        application_domains=application_domains_created,
        source_systems=source_systems_created,
        owner_responsibilities=responsibilities_created,
    )


def main() -> None:
    """Require explicit development-database acknowledgement before writing demo data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name",
        required=True,
        help="acknowledge the exact configured database",
    )
    parser.add_argument("--confirm", action="store_true", help="write the seed data")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit(
            "Application Domain and DAP demo seeds cannot run in production."
        )
    database_name = engine.url.database
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        result = seed(db)
    print(
        f"Created {result.application_domains} Application Domains, "
        f"{result.source_systems} Unity Catalog Source Systems and "
        f"{result.owner_responsibilities} Application Domain owner responsibilities."
    )


if __name__ == "__main__":
    main()
