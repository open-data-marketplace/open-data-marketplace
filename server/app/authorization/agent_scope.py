"""Exact-domain query restrictions protect every record returned during an agent operation."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event, select
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria
from sqlalchemy.sql.selectable import CTE

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.authorization.principal import AgentPrincipal
from app.business_terms.models.term import BusinessTerm
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase, UseCaseBusinessTerm


def agent_asset_scope(domain_id: int) -> CTE:
    """Resolve Product membership and inherited Asset access within the statement."""
    # Core tables keep the authorization query independent of the ORM filters it supplies.
    memberships = DataProductAsset.__table__
    products = DataProduct.__table__
    edges = AssetRelationship.__table__
    relationship_types = AssetRelationshipType.__table__
    product_memberships = memberships.join(
        products, memberships.c.data_product_id == products.c.id
    )
    visible = (
        select(memberships.c.asset_id)
        .select_from(product_memberships)
        .where(products.c.domain_id == domain_id)
        .cte(recursive=True)
    )
    # An explicit Product link in another domain stops inheritance at that child.
    outside_domain = (
        select(memberships.c.asset_id)
        .select_from(product_memberships)
        .where(
            memberships.c.asset_id == edges.c.target_asset_id,
            products.c.domain_id != domain_id,
        )
        .exists()
    )
    inherited = (
        select(edges.c.target_asset_id)
        .select_from(
            visible.join(edges, edges.c.source_asset_id == visible.c.asset_id).join(
                relationship_types,
                edges.c.relationship_type_id == relationship_types.c.id,
            )
        )
        .where(relationship_types.c.code == "contains", ~outside_domain)
    )
    # UNION over just the Asset ID visits shared children once and terminates on cycles.
    return visible.union(inherited)


@contextmanager
def scoped_agent_session(db: Session, principal: AgentPrincipal) -> Iterator[None]:
    # Asset and Source System visibility is evaluated in SQL only when a read needs it.
    visible_assets = agent_asset_scope(principal.domain_id)
    assets = select(visible_assets.c.asset_id)
    asset_table = Asset.__table__
    sources = select(asset_table.c.source_system_id).where(
        asset_table.c.id.in_(assets), asset_table.c.source_system_id.is_not(None)
    )
    # Keep the existing per-operation snapshot for the other catalogue subjects.
    products = list(
        db.scalars(
            select(DataProduct.id).where(DataProduct.domain_id == principal.domain_id)
        )
    )
    cases = list(
        db.scalars(select(UseCase.id).where(UseCase.domain_id == principal.domain_id))
    )
    glossaries = list(
        db.scalars(
            select(Glossary.id).where(
                Glossary.domain_id == principal.domain_id, Glossary.status == "public"
            )
        )
    )
    terms = list(
        db.scalars(
            # A public Collection cannot lend access to a private or cross-domain source.
            select(BusinessTerm.id).where(
                BusinessTerm.glossary_id.in_(glossaries),
                reference_visibility_clause(principal),
            )
        )
    )
    # Lambda predicates adapt to aliases used by lineage and relationship queries as well as root tables.
    domain_id = principal.domain_id
    options = [
        with_loader_criteria(
            Domain, lambda entity: entity.id == domain_id, include_aliases=True
        ),
        with_loader_criteria(
            DataProduct, lambda entity: entity.id.in_(products), include_aliases=True
        ),
        with_loader_criteria(
            # Creation recovery uses a current read; an ID list captured before commit would hide its own result.
            UseCase,
            lambda entity: entity.domain_id == domain_id,
            include_aliases=True,
        ),
        with_loader_criteria(
            Glossary, lambda entity: entity.id.in_(glossaries), include_aliases=True
        ),
        with_loader_criteria(
            BusinessTerm, lambda entity: entity.id.in_(terms), include_aliases=True
        ),
        with_loader_criteria(
            Asset, lambda entity: entity.id.in_(assets), include_aliases=True
        ),
        with_loader_criteria(
            SourceSystem, lambda entity: entity.id.in_(sources), include_aliases=True
        ),
        with_loader_criteria(
            AssetRelationship,
            lambda entity: (
                entity.source_asset_id.in_(assets) & entity.target_asset_id.in_(assets)
            ),
            include_aliases=True,
        ),
        with_loader_criteria(
            DataProductAsset,
            lambda entity: (
                entity.data_product_id.in_(products) & entity.asset_id.in_(assets)
            ),
            include_aliases=True,
        ),
        with_loader_criteria(
            DataProductUseCase,
            lambda entity: (
                entity.data_product_id.in_(products) & entity.use_case_id.in_(cases)
            ),
            include_aliases=True,
        ),
        with_loader_criteria(
            DataProductBusinessTerm,
            lambda entity: (
                entity.data_product_id.in_(products)
                & entity.business_term_id.in_(terms)
            ),
            include_aliases=True,
        ),
        with_loader_criteria(
            UseCaseBusinessTerm,
            lambda entity: (
                entity.use_case_id.in_(cases) & entity.business_term_id.in_(terms)
            ),
            include_aliases=True,
        ),
    ]

    def restrict(execution: ORMExecuteState) -> None:
        # Filtering takes place in SQL before counts, pagination, joins and relationship expansion.
        if execution.is_select:
            execution.statement = execution.statement.options(*options)

    event.listen(db, "do_orm_execute", restrict)
    try:
        yield
    finally:
        # A request-scoped restriction cannot leak into a subsequent human operation.
        event.remove(db, "do_orm_execute", restrict)
