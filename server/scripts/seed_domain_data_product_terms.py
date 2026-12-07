"""Link existing same-domain Business Terms to the declared domain Data Products.

Run after the reference, Application Domain/DAP, technical Asset and
domain-aligned Data Product seeds:

    uv run python -m scripts.seed_domain_data_product_terms \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms import service as business_term_service
from app.business_terms.models.term import BusinessTerm
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.data_products import service as data_product_service
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_catalog import CATALOG
from scripts.reference_data_products import PRODUCTS as REFERENCE_PRODUCTS
from scripts.reference_domain_data_product_terms import (
    DOMAIN_MATURITY,
    PRODUCT_TERMS,
)
from scripts.reference_domain_data_products import PRODUCTS, SEED_MARKER
from scripts.seed_reference_data import DOMAINS, username

logger = logging.getLogger(__name__)
HIGH_MATURITY_DOMAINS = frozenset({"finance", "bank"})


@dataclass(frozen=True)
class BusinessTermSummary:
    name: str
    glossary: str


@dataclass(frozen=True)
class ProductTermSummary:
    domain: str
    data_product: str
    maturity_tier: str
    linked_term_count: int
    linked_terms: tuple[BusinessTermSummary, ...]
    coverage_status: str


@dataclass(frozen=True)
class SeedResult:
    products_resolved: int
    relationships_created: int
    total_published_relationships: int
    products_with_terms: int
    products_without_terms: int
    average_links_by_tier: tuple[tuple[str, float], ...]
    invalid_cross_domain_associations: int
    missing_or_preserved: tuple[str, ...]
    summaries: tuple[ProductTermSummary, ...]


def _coverage_status(term_count: int) -> str:
    """Translate published term coverage into a readable demo maturity state."""
    if term_count == 0:
        return "unlinked"
    if term_count <= 2:
        return "sparse"
    if term_count == 3:
        return "moderate"
    return "covered"


def _validate_definitions() -> None:
    """Keep maturity and term selections aligned with canonical seed identities."""
    domain_keys = {item.key for item in DOMAINS}
    product_by_key = {item.key: item for item in PRODUCTS}
    assignment_by_key = {item.product_key: item for item in PRODUCT_TERMS}
    catalog_terms: dict[str, Counter[str]] = defaultdict(Counter)
    for domain_key, glossaries in CATALOG.items():
        for glossary in glossaries:
            for name, _ in glossary.terms:
                catalog_terms[domain_key][name] += 1

    if (
        len(product_by_key) != len(PRODUCTS)
        or len({item.name for item in PRODUCTS}) != len(PRODUCTS)
        or len(assignment_by_key) != len(PRODUCT_TERMS)
        or set(assignment_by_key) != set(product_by_key)
        or {product_by_key[key].domain_key for key in product_by_key} != domain_keys
        or Counter(item.domain_key for item in PRODUCTS)
        != Counter(
            product_by_key[assignment.product_key].domain_key
            for assignment in PRODUCT_TERMS
        )
        or set(DOMAIN_MATURITY) != domain_keys
        or not HIGH_MATURITY_DOMAINS <= domain_keys
    ):
        raise RuntimeError(
            "The Business Term plan must cover every canonical domain and each of "
            "the declared domain-aligned Data Products exactly once."
        )

    terms_by_domain: dict[str, list[set[str]]] = defaultdict(list)
    reference_product_terms: dict[str, set[str]] = defaultdict(set)
    for product in REFERENCE_PRODUCTS:
        reference_product_terms[product.domain_key].update(product.terms)
    for product_key, assignment in assignment_by_key.items():
        product = product_by_key[product_key]
        domain_key = product.domain_key
        if (
            len(assignment.terms) != len(set(assignment.terms))
            or any(catalog_terms[domain_key][name] != 1 for name in assignment.terms)
            or set(assignment.terms) & reference_product_terms[domain_key]
        ):
            raise RuntimeError(
                f"Product {product_key!r} must use unique existing terms from its "
                "own reference glossary domain and avoid terms already in the "
                "reference Product review packages."
            )
        terms_by_domain[domain_key].append(set(assignment.terms))
        tier = DOMAIN_MATURITY[domain_key]
        term_count = len(assignment.terms)
        if tier == "high" and not 4 <= term_count <= 8:
            raise RuntimeError(
                f"High-maturity product {product_key!r} must target 4 to 8 terms."
            )
        if tier == "medium_high" and not 2 <= term_count <= 5:
            raise RuntimeError(
                f"Medium-high product {product_key!r} must target 2 to 5 terms."
            )
        if tier == "medium" and not 2 <= term_count <= 5:
            raise RuntimeError(
                f"Medium-maturity product {product_key!r} must target 2 to 5 terms."
            )
        if tier == "low" and term_count > 2:
            raise RuntimeError(
                f"Low-maturity product {product_key!r} must remain sparse."
            )

    for domain_key in HIGH_MATURITY_DOMAINS:
        sets = terms_by_domain[domain_key]
        if len(sets) != 2 or sets[0] == sets[1] or not sets[0] & sets[1]:
            raise RuntimeError(
                f"High-maturity products in {domain_key!r} must have distinct "
                "term sets with at least one shared domain concept."
            )
    if not any(
        not assignment.terms
        for key, assignment in assignment_by_key.items()
        if DOMAIN_MATURITY[product_by_key[key].domain_key] == "low"
    ) or not any(
        1 <= len(assignment.terms) <= 2
        for key, assignment in assignment_by_key.items()
        if DOMAIN_MATURITY[product_by_key[key].domain_key] == "low"
    ):
        raise RuntimeError(
            "The low-maturity plan must include both sparse and unlinked products."
        )


def _resolve_domains_and_products(
    db: Session,
) -> tuple[dict[str, Domain], dict[str, DataProduct], dict[str, User]]:
    """Resolve the declared domains, their marked products and domain lead stewards."""
    domains: dict[str, Domain] = {}
    leads: dict[str, User] = {}
    products: dict[str, DataProduct] = {}
    for definition in DOMAINS:
        domain_rows = list(
            db.scalars(select(Domain).where(Domain.name == definition.name))
        )
        if len(domain_rows) != 1:
            raise RuntimeError(
                f"Expected one existing Data Domain {definition.name!r}; found "
                f"{len(domain_rows)}. Run scripts.seed_reference_data first."
            )
        domain = domain_rows[0]
        lead = db.scalar(select(User).where(User.username == username(definition, 1)))
        if lead is None or lead.is_disabled:
            raise RuntimeError(
                f"Enabled lead steward {username(definition, 1)!r} is required for "
                f"Data Domain {domain.name!r}."
            )
        responsibility = db.scalar(
            select(UserDomainResponsibility).where(
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.user_id == lead.id,
                UserDomainResponsibility.role == "lead_data_steward",
            )
        )
        if responsibility is None:
            raise RuntimeError(
                f"{lead.username!r} is not the lead steward for {domain.name!r}."
            )
        domains[definition.key] = domain
        leads[definition.key] = lead

    definitions_by_name = {item.name: item for item in PRODUCTS}
    for product_definition in PRODUCTS:
        rows = list(
            db.scalars(
                select(DataProduct).where(DataProduct.name == product_definition.name)
            )
        )
        if len(rows) != 1 or SEED_MARKER not in (rows[0].definition if rows else ""):
            raise RuntimeError(
                f"Expected the marked Data Product {product_definition.name!r}; "
                "run scripts.seed_domain_data_products first."
            )
        product = rows[0]
        domain = domains[product_definition.domain_key]
        if product.domain_id != domain.id:
            raise RuntimeError(
                f"Data Product {product.name!r} belongs to the wrong Data Domain."
            )
        products[product_definition.key] = product

    if len(products) != len(definitions_by_name) or len(products) != len(PRODUCTS):
        raise RuntimeError(
            "All declared marked domain-aligned Data Products are required."
        )
    return domains, products, leads


def _catalog_glossary_for_term(domain_key: str, term_name: str) -> str | None:
    """Find the reference glossary that owns this domain-scoped natural key."""
    matches = [
        glossary.name
        for glossary in CATALOG[domain_key]
        if any(name == term_name for name, _ in glossary.terms)
    ]
    return matches[0] if len(matches) == 1 else None


def _resolve_terms(
    db: Session,
    domains: dict[str, Domain],
    products: dict[str, DataProduct],
    leads: dict[str, User],
) -> tuple[dict[tuple[str, str], tuple[BusinessTerm, User]], list[str]]:
    """Reuse only existing, public, published terms with no open review draft."""
    resolved: dict[tuple[str, str], tuple[BusinessTerm, User]] = {}
    unavailable: list[str] = []
    product_by_key = {item.key: item for item in PRODUCTS}
    for assignment in PRODUCT_TERMS:
        product_definition = product_by_key[assignment.product_key]
        domain_key = product_definition.domain_key
        product = products[assignment.product_key]
        domain = domains[domain_key]
        for term_name in assignment.terms:
            glossary_name = _catalog_glossary_for_term(domain_key, term_name)
            glossaries = (
                list(
                    db.scalars(
                        select(Glossary).where(
                            Glossary.domain_id == domain.id,
                            Glossary.name == glossary_name,
                        )
                    )
                )
                if glossary_name is not None
                else []
            )
            if len(glossaries) != 1:
                unavailable.append(
                    f"{domain.name}/{product.name}: expected existing glossary "
                    f"{glossary_name or '<ambiguous>'!r} for {term_name!r}; "
                    f"found {len(glossaries)}."
                )
                continue
            glossary = glossaries[0]
            terms = list(
                db.scalars(
                    select(BusinessTerm).where(
                        BusinessTerm.glossary_id == glossary.id,
                        BusinessTerm.name == term_name,
                    )
                )
            )
            if len(terms) != 1:
                unavailable.append(
                    f"{domain.name}/{product.name}: expected one existing "
                    f"Business Term {term_name!r} in {glossary.name!r}; "
                    f"found {len(terms)}."
                )
                continue
            term = terms[0]
            reason = None
            if glossary.status != "public":
                reason = "its Glossary is not public"
            elif term.archived:
                reason = "the term is archived"
            elif (
                term.status != "published"
                or not term.current
                or term.published_revision_id is None
            ):
                reason = "the term has no published revision"
            elif term.working_revision_id is not None:
                reason = "the term has an in-progress working revision"
            if reason:
                unavailable.append(
                    f"{domain.name}/{product.name}: preserving {term_name!r}; {reason}."
                )
                continue
            resolved[(assignment.product_key, term_name)] = (term, leads[domain_key])

    existing_drafts = list(
        db.scalars(
            select(DataProductBusinessTerm).where(
                DataProductBusinessTerm.business_term_id.in_(
                    {term.id for term, _ in resolved.values()} or {-1}
                ),
                DataProductBusinessTerm.state == "draft",
            )
        )
    )
    draft_term_ids = {link.business_term_id for link in existing_drafts}
    for key, (term, _) in tuple(resolved.items()):
        if term.id in draft_term_ids:
            product_key, term_name = key
            product = products[product_key]
            unavailable.append(
                f"{product.name}: preserving {term.name!r}; it already has a "
                "draft Product relationship in its review package."
            )
            del resolved[key]
    return resolved, unavailable


def _cross_domain_violations(
    db: Session, products: list[DataProduct]
) -> tuple[str, ...]:
    """Check all stored links against the Product and Glossary domain boundary."""
    product_ids = {product.id for product in products}
    if not product_ids:
        return ()
    rows = db.execute(
        select(DataProductBusinessTerm, DataProduct, BusinessTerm, Glossary)
        .join(DataProduct, DataProduct.id == DataProductBusinessTerm.data_product_id)
        .join(BusinessTerm, BusinessTerm.id == DataProductBusinessTerm.business_term_id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(DataProductBusinessTerm.data_product_id.in_(product_ids))
    )
    return tuple(
        f"Product {product.id} {product.name!r} belongs to domain "
        f"{product.domain_id}, but Business Term {term.id} {term.name!r} in "
        f"Glossary {glossary.name!r} belongs to domain {glossary.domain_id}."
        for _, product, term, glossary in rows
        if product.domain_id != glossary.domain_id
    )


def _effective_link(link: DataProductBusinessTerm, term: BusinessTerm) -> bool:
    """Count only relationships exposed to readers and used by maturity KPIs."""
    return (
        link.state == "published"
        and not link.pending_retirement
        and term.current
        and not term.archived
        and term.published_revision_id is not None
    )


def _summaries(
    db: Session,
    products: dict[str, DataProduct],
    domains: dict[str, Domain],
) -> tuple[ProductTermSummary, ...]:
    """Report published relationships and their real glossary names."""
    product_definition_by_key = {item.key: item for item in PRODUCTS}
    summaries = []
    for assignment in PRODUCT_TERMS:
        product_definition = product_definition_by_key[assignment.product_key]
        product = products[assignment.product_key]
        domain = domains[product_definition.domain_key]
        rows = db.execute(
            select(DataProductBusinessTerm, BusinessTerm, Glossary)
            .join(
                BusinessTerm,
                BusinessTerm.id == DataProductBusinessTerm.business_term_id,
            )
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                DataProductBusinessTerm.data_product_id == product.id,
                DataProductBusinessTerm.state == "published",
                DataProductBusinessTerm.pending_retirement.is_(False),
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
                BusinessTerm.published_revision_id.is_not(None),
            )
            .order_by(Glossary.name, BusinessTerm.name)
        )
        terms = tuple(
            BusinessTermSummary(name=term.name, glossary=glossary.name)
            for _, term, glossary in rows
        )
        summaries.append(
            ProductTermSummary(
                domain=domain.name,
                data_product=product.name,
                maturity_tier=DOMAIN_MATURITY[product_definition.domain_key],
                linked_term_count=len(terms),
                linked_terms=terms,
                coverage_status=_coverage_status(len(terms)),
            )
        )
    return tuple(summaries)


def seed(db: Session) -> SeedResult:
    """Add missing governed term links without replacing existing catalogue data."""
    _validate_definitions()
    relationships_created = 0
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        domains, products, leads = _resolve_domains_and_products(db)
        products_by_id = list(products.values())
        violations = _cross_domain_violations(db, products_by_id)
        if violations:
            raise RuntimeError(
                "Existing Product–Business Term links cross Data Domain boundaries:\n"
                + "\n".join(violations)
            )
        terms, unavailable = _resolve_terms(db, domains, products, leads)
        assignments_by_key = {item.product_key: item for item in PRODUCT_TERMS}
        existing_links = list(
            db.scalars(
                select(DataProductBusinessTerm).where(
                    DataProductBusinessTerm.data_product_id.in_(
                        {product.id for product in products_by_id}
                    )
                )
            )
        )
        links_by_pair = {
            (link.data_product_id, link.business_term_id): link
            for link in existing_links
        }

        for domain_key in HIGH_MATURITY_DOMAINS:
            high_products = [
                definition
                for definition in PRODUCTS
                if definition.domain_key == domain_key
            ]
            for definition in high_products:
                product = products[definition.key]
                has_effective_link = False
                for link in existing_links:
                    if link.data_product_id != product.id or link.state != "published":
                        continue
                    term = db.get(BusinessTerm, link.business_term_id)
                    if term is not None and _effective_link(link, term):
                        has_effective_link = True
                        break
                has_creatable_link = any(
                    (definition.key, name) in terms
                    and (
                        (
                            link := links_by_pair.get(
                                (product.id, terms[(definition.key, name)][0].id)
                            )
                        )
                        is None
                    )
                    for name in assignments_by_key[definition.key].terms
                )
                if not has_effective_link and not has_creatable_link:
                    raise RuntimeError(
                        f"High-maturity {definition.domain_key!r} Product "
                        f"{product.name!r} has no safely publishable existing "
                        "Business Term. Restore its glossary prerequisites or resolve "
                        "the in-progress/retired links before running this seed."
                    )

        terms_to_publish: dict[int, tuple[BusinessTerm, User]] = {}
        for assignment in PRODUCT_TERMS:
            product = products[assignment.product_key]
            for term_name in assignment.terms:
                resolved = terms.get((assignment.product_key, term_name))
                if resolved is None:
                    continue
                term, lead = resolved
                existing = links_by_pair.get((product.id, term.id))
                if existing is not None:
                    if not _effective_link(existing, term):
                        unavailable.append(
                            f"Preserving existing {existing.state} or retiring link "
                            f"from {product.name!r} to {term.name!r}."
                        )
                    continue
                _, created = data_product_service.link_business_term(
                    product.id,
                    term.id,
                    db,
                    lead,
                    commit=False,
                )
                relationships_created += created
                if created:
                    terms_to_publish[term.id] = (term, lead)

        for term, lead in terms_to_publish.values():
            if term.working_revision_id is None:
                raise RuntimeError(
                    f"Linking {term.name!r} did not create its review revision."
                )
            business_term_service.publish_working_revision(
                db,
                term.id,
                term.working_revision_id,
                lead,
                term.row_version,
                commit=False,
            )

        db.flush()
        violations = _cross_domain_violations(db, products_by_id)
        if violations:
            raise RuntimeError(
                "Seeded Product–Business Term links cross Data Domain boundaries:\n"
                + "\n".join(violations)
            )
        summaries = _summaries(db, products, domains)
        summary_by_name = {item.data_product: item for item in summaries}
        for domain_key in HIGH_MATURITY_DOMAINS:
            for definition in (
                item for item in PRODUCTS if item.domain_key == domain_key
            ):
                if summary_by_name[definition.name].linked_term_count == 0:
                    raise RuntimeError(
                        f"High-maturity Data Product {definition.name!r} has no "
                        "published Business Term links after seeding."
                    )
            domain_name = domains[domain_key].name
            domain_summaries = [
                summary for summary in summaries if summary.domain == domain_name
            ]
            term_sets = [
                {(term.glossary, term.name) for term in summary.linked_terms}
                for summary in domain_summaries
            ]
            if (
                len(term_sets) != 2
                or term_sets[0] == term_sets[1]
                or not term_sets[0] & term_sets[1]
            ):
                raise RuntimeError(
                    f"High-maturity Products in {domain_name!r} must retain "
                    "different published term sets with a shared domain concept."
                )

        averages: dict[str, list[int]] = defaultdict(list)
        for summary in summaries:
            averages[summary.maturity_tier].append(summary.linked_term_count)
        average_by_tier = tuple(
            (tier, round(sum(counts) / len(counts), 2))
            for tier, counts in sorted(averages.items())
        )
        high_average = dict(average_by_tier).get("high", 0.0)
        low_average = dict(average_by_tier).get("low", 0.0)
        if high_average <= low_average:
            raise RuntimeError(
                "Persisted high-maturity Business Term coverage must exceed "
                "low-maturity coverage."
            )
        if not any(
            summary.maturity_tier == "low" and summary.coverage_status == "unlinked"
            for summary in summaries
        ):
            raise RuntimeError(
                "The persisted low-maturity Product set must retain at least one "
                "intentionally unlinked Product."
            )
        products_with_terms = sum(
            summary.linked_term_count > 0 for summary in summaries
        )
        result = SeedResult(
            products_resolved=len(products),
            relationships_created=relationships_created,
            total_published_relationships=sum(
                summary.linked_term_count for summary in summaries
            ),
            products_with_terms=products_with_terms,
            products_without_terms=len(summaries) - products_with_terms,
            average_links_by_tier=average_by_tier,
            invalid_cross_domain_associations=len(violations),
            missing_or_preserved=tuple(sorted(set(unavailable))),
            summaries=summaries,
        )
        for message in result.missing_or_preserved:
            logger.warning("%s", message)
        for summary in summaries:
            logger.info(
                "Business Term coverage domain=%s product=%s tier=%s "
                "count=%s status=%s terms=%s",
                summary.domain,
                summary.data_product,
                summary.maturity_tier,
                summary.linked_term_count,
                summary.coverage_status,
                ", ".join(item.name for item in summary.linked_terms) or "<none>",
            )
    return result


def main() -> None:
    """Require explicit development-database acknowledgement before writing."""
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
            "Domain Data Product Business Term seed cannot run in production."
        )
    database_name = engine.url.database
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    try:
        with SessionLocal() as db:
            result = seed(db)
    except (RuntimeError, HTTPException, IntegrityError) as error:
        detail = error.detail if isinstance(error, HTTPException) else str(error)
        raise SystemExit(f"Business Term relationship seed stopped: {detail}") from None
    print(json.dumps(asdict(result), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
