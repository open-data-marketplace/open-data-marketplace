"""Read public catalogue meaning and the application's exact-domain responsibility roster."""

from fastapi import HTTPException
from sqlalchemy import Select, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.business_terms.models.term import BusinessTerm
from app.core.database.expressions import catalogue_text
from app.domains.model import Domain
from app.external_agents.service import current_agent
from app.external_applications.catalog_schemas import (
    ApplicationBusinessTerm,
    ApplicationBusinessTermPage,
    ApplicationDomainResponsibilityPage,
    ApplicationDomainResponsibilityPerson,
    ApplicationGlossary,
    ApplicationGlossaryPage,
    ApplicationResponsibilityFilters,
    ApplicationSearch,
    ApplicationTermFilters,
)
from app.external_applications.service import current_application
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, visibility_clause
from app.users.domain_responsibility import (
    DomainResponsibilityRole,
    UserDomainResponsibility,
)
from app.users.model import User


def require_reader(
    db: Session, actor: ApplicationPrincipal, permission: str
) -> ApplicationPrincipal:
    # Recheck the registration and credential so reads cannot rely on stale grants or domain scope.
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(403, "Use an external application bearer token")
    return current_application(
        db, actor.application_id, actor.credential_id, actor.domain_id, {permission}
    )


def glossary_query(actor: ApplicationPrincipal | AgentPrincipal, search: str) -> Select:
    # Share the catalogue's public visibility rule, with an additional exact-domain application boundary.
    parent = aliased(Glossary)
    visible_parent = (
        select(parent.id)
        .where(
            parent.id == Glossary.glossary_parent_id,
            parent.domain_id == actor.domain_id,
            parent.status == "public",
            parent.is_collection.is_(False),
        )
        .scalar_subquery()
    )
    statement = select(
        Glossary.id,
        Glossary.name,
        Glossary.description,
        Glossary.domain_id,
        Glossary.glossary_owner_id,
        Glossary.status,
        visible_parent.label("glossary_parent_id"),
    ).where(visibility_clause(actor), Glossary.is_collection.is_(False))
    if search.strip():
        statement = statement.where(
            or_(
                Glossary.name.contains(search.strip(), autoescape=True),
                Glossary.description.contains(search.strip(), autoescape=True),
            )
        )
    return statement


def list_glossaries(
    db: Session, actor: ApplicationPrincipal, filters: ApplicationSearch
) -> ApplicationGlossaryPage:
    # Filter before totals and paging so private or foreign catalogue records cannot influence the response.
    actor = require_reader(db, actor, "glossary_read")
    statement = glossary_query(actor, filters.search)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(Glossary.id).offset(filters.offset).limit(filters.limit)
    ).mappings()
    return ApplicationGlossaryPage(
        domain_id=actor.domain_id,
        items=[ApplicationGlossary.model_validate(row) for row in rows],
        total=total,
        offset=filters.offset,
        limit=filters.limit,
    )


def read_glossary(
    glossary_id: int, db: Session, actor: ApplicationPrincipal
) -> ApplicationGlossary:
    # Missing, private and foreign-domain IDs have an indistinguishable response.
    actor = require_reader(db, actor, "glossary_read")
    row = (
        db.execute(glossary_query(actor, "").where(Glossary.id == glossary_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Glossary not found")
    return ApplicationGlossary.model_validate(row)


def term_query(
    actor: ApplicationPrincipal | AgentPrincipal, filters: ApplicationTermFilters
) -> Select:
    # Canonical term projections serve the published revision; shared reference visibility also checks its source domain.
    statement = (
        select(
            BusinessTerm.id,
            BusinessTerm.glossary_id,
            Glossary.domain_id,
            BusinessTerm.name,
            BusinessTerm.definition,
            BusinessTerm.business_term_owner_id,
            BusinessTerm.version,
            BusinessTerm.status,
        )
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            visibility_clause(actor),
            reference_visibility_clause(actor),
            Glossary.is_collection.is_(False),
            BusinessTerm.kind == "business_term",
            BusinessTerm.status == "published",
            BusinessTerm.effective_published_revision_id.is_not(None),
            BusinessTerm.current.is_(True),
            BusinessTerm.archived.is_(False),
        )
    )
    if filters.glossary_id is not None:
        statement = statement.where(BusinessTerm.glossary_id == filters.glossary_id)
    if filters.search.strip():
        statement = statement.where(
            or_(
                BusinessTerm.name.contains(filters.search.strip(), autoescape=True),
                BusinessTerm.definition.contains(
                    filters.search.strip(), autoescape=True
                ),
            )
        )
    return statement


def list_terms(
    db: Session, actor: ApplicationPrincipal, filters: ApplicationTermFilters
) -> ApplicationBusinessTermPage:
    # Search and Glossary filters intersect the visible published population before pagination.
    actor = require_reader(db, actor, "glossary_read")
    statement = term_query(actor, filters)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(BusinessTerm.id).offset(filters.offset).limit(filters.limit)
    ).mappings()
    return ApplicationBusinessTermPage(
        domain_id=actor.domain_id,
        items=[ApplicationBusinessTerm.model_validate(row) for row in rows],
        total=total,
        offset=filters.offset,
        limit=filters.limit,
    )


def read_term(
    term_id: int, db: Session, actor: ApplicationPrincipal
) -> ApplicationBusinessTerm:
    # Detail uses the same published projection and visibility as discovery.
    actor = require_reader(db, actor, "glossary_read")
    row = (
        db.execute(
            term_query(actor, ApplicationTermFilters()).where(
                BusinessTerm.id == term_id
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Business Term not found")
    return ApplicationBusinessTerm.model_validate(row)


def list_responsibilities(
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
    filters: ApplicationResponsibilityFilters,
) -> ApplicationDomainResponsibilityPage:
    # Responsibility visibility is independently granted and never establishes ownership eligibility.
    actor = (
        current_agent(db, actor, {"data_domain_list_responsibilities"})
        if isinstance(actor, AgentPrincipal)
        else require_reader(db, actor, "domain_responsibility_read")
    )
    domain = db.get_one(Domain, actor.domain_id)
    assignments = select(UserDomainResponsibility.user_id).where(
        UserDomainResponsibility.domain_id == actor.domain_id
    )
    if filters.role is not None:
        assignments = assignments.where(UserDomainResponsibility.role == filters.role)
    owner_visible = filters.role in (None, "data_domain_owner")
    full_name = catalogue_text(
        func.coalesce(
            func.nullif(
                func.trim(func.concat_ws(" ", User.firstname, User.lastname)), ""
            ),
            User.username,
        )
    )
    # Identity-provider display names take precedence, while legal-name searches remain useful to integrators.
    display_name = catalogue_text(
        func.coalesce(func.nullif(func.trim(User.display_name), ""), full_name)
    )
    statement = select(
        User.id.label("user_id"), display_name.label("display_name")
    ).where(
        or_(
            User.id.in_(assignments),
            User.id == domain.functional_owner_id if owner_visible else false(),
        )
    )
    if filters.search.strip():
        statement = statement.where(
            or_(
                display_name.contains(filters.search.strip(), autoescape=True),
                full_name.contains(filters.search.strip(), autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = list(
        db.execute(
            statement.order_by(User.id).offset(filters.offset).limit(filters.limit)
        ).mappings()
    )
    # Fetch all roles for this page in one batch; filtering a role does not hide a person's other responsibilities.
    roles: dict[int, set[DomainResponsibilityRole]] = {
        row["user_id"]: set() for row in rows
    }
    if roles:
        for user_id, role in db.execute(
            select(
                UserDomainResponsibility.user_id, UserDomainResponsibility.role
            ).where(
                UserDomainResponsibility.domain_id == actor.domain_id,
                UserDomainResponsibility.user_id.in_(roles),
            )
        ):
            roles[user_id].add(role)
        if domain.functional_owner_id in roles:
            roles[domain.functional_owner_id].add("data_domain_owner")
    return ApplicationDomainResponsibilityPage(
        domain_id=actor.domain_id,
        items=[
            ApplicationDomainResponsibilityPerson(
                user_id=row["user_id"],
                display_name=row["display_name"],
                roles=sorted(roles[row["user_id"]]),
            )
            for row in rows
        ],
        total=total,
        offset=filters.offset,
        limit=filters.limit,
    )
