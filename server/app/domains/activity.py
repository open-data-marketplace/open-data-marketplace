"""Project retained catalogue changes into a Data Domain's Activity tab."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import BigInteger, and_, case, cast, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.activity.schemas import MarketplaceActivityEntityType
from app.audit.model import AuditRecord as Receipt
from app.audit.model import AuditRecordSubject
from app.authorization import policy
from app.business_terms.models.term import BusinessTerm
from app.core.database.types import String
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.domains.service import get_domain_or_404
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, visibility_clause
from app.use_cases.model import UseCase
from app.users.model import User

DomainActivityOperation = Literal["create", "update", "delete"]


class DomainActivityItem(BaseModel):
    """A receipt reference with only the people and catalogue metadata shown in the tab."""

    id: int
    operation: DomainActivityOperation
    timestamp: datetime
    actor_name: str
    actor_username: str | None
    actor_user_id: int | None
    entity_type: MarketplaceActivityEntityType
    entity_id: int
    entity_name: str | None


class DomainActivityPage(BaseModel):
    items: list[DomainActivityItem]
    total: int


def list_domain_activity(
    db: Session,
    viewer: User,
    domain_id: int,
    *,
    operation: DomainActivityOperation | None,
    search: str,
    offset: int,
    limit: int,
) -> DomainActivityPage:
    # Domain governance can see the shared activity. Ordinary readers see their own receipts.
    domain = get_domain_or_404(domain_id, db)
    shared = policy.can_read_shared_data_domain_activity(db, domain, viewer)
    actor = aliased(User)
    term_glossary = aliased(Glossary)
    digits = Receipt.object_id.collate("C").regexp_match(r"^[1-9][0-9]{0,9}$")
    identity = cast(case((digits, Receipt.object_id)), BigInteger)
    live = Receipt.operation != "delete"
    linked_domain = (
        select(AuditRecordSubject.audit_record_id)
        .where(
            AuditRecordSubject.audit_record_id == Receipt.id,
            AuditRecordSubject.subject_type == "data_domain",
            AuditRecordSubject.subject_id == str(domain_id),
        )
        .exists()
    )
    # Use historic domain attribution, including the linked domain on Business Term receipts.
    # A live target must still belong to this domain and be readable to expose its name.
    entity_name = func.coalesce(
        Domain.name, DataProduct.name, BusinessTerm.name, Glossary.name, UseCase.name
    ).label("entity_name")
    statement = (
        select(
            Receipt.id,
            Receipt.operation,
            Receipt.timestamp,
            Receipt.actor_kind,
            Receipt.user_id,
            actor.id.label("actor_user_id"),
            actor.username,
            actor.firstname,
            actor.lastname,
            Receipt.object_type.label("entity_type"),
            identity.label("entity_id"),
            entity_name,
        )
        .select_from(Receipt)
        .outerjoin(
            actor, and_(Receipt.actor_kind == "user", actor.id == Receipt.user_id)
        )
        .outerjoin(
            Domain,
            and_(
                live,
                Receipt.object_type == "domain",
                Domain.id == identity,
                Domain.id == domain_id,
            ),
        )
        .outerjoin(
            DataProduct,
            and_(
                live,
                Receipt.object_type == "data_product",
                DataProduct.id == identity,
                DataProduct.domain_id == domain_id,
            ),
        )
        .outerjoin(
            UseCase,
            and_(
                live,
                Receipt.object_type == "use_case",
                UseCase.id == identity,
                UseCase.domain_id == domain_id,
            ),
        )
        .outerjoin(
            Glossary,
            and_(
                live,
                Receipt.object_type == "glossary",
                Glossary.id == identity,
                Glossary.domain_id == domain_id,
            ),
        )
        .outerjoin(
            BusinessTerm,
            and_(
                live,
                Receipt.object_type == "business_term",
                BusinessTerm.id == identity,
            ),
        )
        .outerjoin(
            term_glossary,
            and_(
                term_glossary.id == BusinessTerm.glossary_id,
                term_glossary.domain_id == domain_id,
            ),
        )
        .where(
            digits,
            Receipt.object_type.in_(
                ("domain", "data_product", "business_term", "glossary", "use_case")
            ),
            Receipt.operation.in_(("create", "update", "delete")),
            or_(Receipt.outcome.is_(None), Receipt.outcome == "success"),
            or_(
                Receipt.event_category.is_(None),
                Receipt.event_category.in_(("mutation", "business")),
            ),
            or_(
                Receipt.data_domain_id == domain_id,
                and_(
                    Receipt.object_type == "domain", Receipt.object_id == str(domain_id)
                ),
                and_(Receipt.object_type == "business_term", linked_domain),
            ),
            or_(
                Receipt.operation == "delete",
                and_(
                    entity_name.is_not(None),
                    or_(
                        Receipt.object_type != "business_term",
                        term_glossary.id.is_not(None),
                    ),
                ),
            ),
        )
    )
    if not shared:
        statement = statement.where(
            Receipt.actor_kind == "user", Receipt.user_id == viewer.id
        )
    glossary_access = visibility_clause(viewer)
    term_access = visibility_clause(viewer, term_glossary)
    if glossary_access is not None and term_access is not None:
        # Private deletions reveal a safe reference only to their actor or administrators.
        private_deletion = and_(
            Receipt.operation == "delete",
            Receipt.actor_kind == "user",
            Receipt.user_id == viewer.id,
        )
        statement = statement.where(
            or_(
                Receipt.object_type.not_in(("glossary", "business_term")),
                private_deletion,
                and_(Receipt.object_type == "glossary", glossary_access),
                and_(
                    Receipt.object_type == "business_term",
                    term_access,
                    reference_visibility_clause(viewer),
                ),
            )
        )

    # Filter the authorized set before counting and paging; deleted names are never searched.
    if operation:
        statement = statement.where(Receipt.operation == operation)
    if search := search.strip():
        entity_label = case(
            (Receipt.object_type == "domain", "Data domain"),
            (Receipt.object_type == "data_product", "Data product"),
            (Receipt.object_type == "business_term", "Business term"),
            (Receipt.object_type == "use_case", "Use case"),
            else_="Glossary",
        )
        statement = statement.where(
            or_(
                *(
                    cast_value.contains(search, autoescape=True)
                    for cast_value in (
                        actor.username,
                        actor.firstname,
                        actor.lastname,
                        func.concat(
                            actor.firstname, " ", actor.lastname, type_=String()
                        ),
                        func.coalesce(entity_name, type_=String()),
                        func.concat(entity_label, " #", identity, type_=String()),
                    )
                )
            )
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    results = db.execute(
        statement.order_by(Receipt.timestamp.desc(), Receipt.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = []
    for row in results:
        # Retain a stable display identity after profile deletion and keep non-users distinct.
        name = " ".join(part for part in (row.firstname, row.lastname) if part).strip()
        name = (
            name
            or row.username
            or (
                f"User #{row.user_id}"
                if row.user_id
                else row.actor_kind.replace("_", " ").capitalize()
            )
        )
        items.append(
            DomainActivityItem(
                id=row.id,
                operation=row.operation,
                timestamp=row.timestamp.replace(tzinfo=UTC),
                actor_name=name,
                actor_username=row.username,
                actor_user_id=row.actor_user_id,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                entity_name=row.entity_name,
            )
        )
    return DomainActivityPage(items=items, total=total)
