"""Administrator inventory counts, attributed to each entity's canonical domain."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select, union
from sqlalchemy.orm import Session

from app.authorization.policy import require_admin
from app.business_terms.models.term import BusinessTerm
from app.data_products.model import DataProduct
from app.data_use_contracts.models.contract import DataUseContract
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User


class DomainStatisticsCounts(BaseModel):
    # Required non-negative counts distinguish a measured zero from unavailable data.
    users: int = Field(ge=0)
    data_products: int = Field(ge=0)
    use_cases: int = Field(ge=0)
    glossaries: int = Field(ge=0)
    business_terms: int = Field(ge=0)
    data_use_contracts: int = Field(ge=0)


class DomainStatisticsRow(DomainStatisticsCounts):
    # Parent metadata identifies nested domains without rolling child inventory into parents.
    id: int
    name: str
    parent_domain_id: int | None


class DomainStatisticsOverview(BaseModel):
    # Totals deduplicate users who hold responsibilities in several domains.
    checked_at: datetime
    totals: DomainStatisticsCounts
    domains: list[DomainStatisticsRow]


def read_domain_statistics(db: Session, actor: User) -> DomainStatisticsOverview:
    # Governance inventory is an administrator-only view, including private and draft records.
    require_admin(actor)
    domains = db.execute(
        select(Domain.id, Domain.name, Domain.parent_domain_id).order_by(
            Domain.name, Domain.id
        )
    ).all()
    members = union(
        select(
            Domain.id.label("domain_id"), Domain.functional_owner_id.label("user_id")
        ),
        select(UserDomainResponsibility.domain_id, UserDomainResponsibility.user_id),
    ).subquery()
    # Aggregate each inventory independently so joins never multiply unrelated counts.
    queries: dict[str, Select[int, int]] = {
        "users": select(members.c.domain_id, func.count()).group_by(
            members.c.domain_id
        ),
        "data_products": select(DataProduct.domain_id, func.count()).group_by(
            DataProduct.domain_id
        ),
        "use_cases": select(UseCase.domain_id, func.count()).group_by(
            UseCase.domain_id
        ),
        "glossaries": select(Glossary.domain_id, func.count()).group_by(
            Glossary.domain_id
        ),
        "business_terms": select(Glossary.domain_id, func.count())
        .select_from(BusinessTerm)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(BusinessTerm.current.is_(True))
        .group_by(Glossary.domain_id),
        "data_use_contracts": select(UseCase.domain_id, func.count())
        .select_from(DataUseContract)
        .join(UseCase, UseCase.id == DataUseContract.use_case_id)
        .group_by(UseCase.domain_id),
    }
    counts: dict[str, dict[int, int]] = {
        name: {row[0]: row[1] for row in db.execute(query)}
        for name, query in queries.items()
    }
    rows = [
        DomainStatisticsRow(
            id=domain.id,
            name=domain.name,
            parent_domain_id=domain.parent_domain_id,
            **{name: values.get(domain.id, 0) for name, values in counts.items()},
        )
        for domain in domains
    ]
    totals = {name: sum(values.values()) for name, values in counts.items()}
    # A shared owner/steward appears in every assigned domain but only once in the total.
    totals["users"] = (
        db.scalar(select(func.count(func.distinct(members.c.user_id)))) or 0
    )
    return DomainStatisticsOverview(
        checked_at=datetime.now(UTC),
        totals=DomainStatisticsCounts(**totals),
        domains=rows,
    )
