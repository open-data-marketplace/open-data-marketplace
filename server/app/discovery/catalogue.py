"""Read-only public projections reuse existing response contracts, never internal serializers."""

from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import (
    BigInteger,
    DateTime,
    case,
    false,
    func,
    literal,
    select,
    union_all,
)
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.assets.schemas import AssetRead
from app.business_terms.models.revision import BusinessTermRevision as Revision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermResponse
from app.classifications.discovery import (
    ClassificationDiscoveryCounts,
    ClassificationDiscoveryFacets,
    ClassificationDiscoveryPage,
    ClassifiedResultItem,
)
from app.classifications.model import ClassificationAssignment
from app.classifications.schemas import ClassificationDiscoveryFilters
from app.core.database.base import Base
from app.core.database.types import String as CatalogueString
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.schemas import DataProductResponse
from app.discovery.asset_metadata import overview_metadata
from app.discovery.visibility import MODELS, PublicVisibility
from app.domains.model import Domain
from app.domains.schemas import DomainResponse
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_read_options
from app.glossaries.schemas import GlossaryResponse
from app.search.schemas import (
    SearchCounts,
    SearchFacets,
    SearchFilterOption,
    SearchResponse,
    SearchResultItem,
    SearchStatusOption,
)
from app.tags.models import TagAssignment

Record = TypeVar("Record", bound=Base)


class PublicCatalogue:
    def __init__(self, db: Session):
        # One request shares the inheritance relation and uses no actor or synthetic account.
        self.db = db
        self.visibility = PublicVisibility()

    def require(self, kind: str, identity: int) -> None:
        # Always validate the source as well as every destination before revealing relationships.
        self.visibility.require(self.db, kind, identity)

    def record(self, model: type[Record], kind: str, identity: int) -> Record:
        # Keep public-source validation and missing-row handling together for every serializer.
        self.require(kind, identity)
        row = self.db.get(model, identity, options=[reference_read_options(None)])
        if row is None:
            raise HTTPException(404, "Public metadata not found")
        return row

    def query(self, kind: str):
        # ORM predicates apply before pagination, aggregation and response construction.
        return (
            select(MODELS[kind])
            .where(self.visibility.clause(kind))
            .options(reference_read_options(None))
        )

    def count(self, statement) -> int:
        # Counts are evaluated over the already-filtered selection.
        return (
            self.db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        )

    def domain(self, row: Domain) -> DomainResponse:
        # Preserve navigable public hierarchy without revealing an undiscoverable parent.
        parent = row.parent_domain_id
        if (
            parent is not None
            and self.db.scalar(self.visibility.ids("domain").where(Domain.id == parent))
            is None
        ):
            parent = None
        return DomainResponse.model_validate(row).model_copy(
            update={"parent_domain_id": parent}
        )

    def glossary(self, row: Glossary) -> GlossaryResponse:
        # A private parent is never named or linked through its public child.
        parent = row.glossary_parent_id
        if (
            parent is not None
            and self.db.scalar(
                self.visibility.ids("glossary").where(Glossary.id == parent)
            )
            is None
        ):
            parent = None
        return GlossaryResponse.model_validate(row).model_copy(
            update={"glossary_parent_id": parent}
        )

    def term(
        self, row: BusinessTerm, revision: Revision | None = None
    ) -> BusinessTermResponse:
        # Working names, definitions, revisions and properties must never escape through a published identity.
        revision = revision or self.db.get(
            Revision, row.effective_published_revision_id
        )
        assert revision is not None
        return BusinessTermResponse.model_validate(row).model_copy(
            update={
                "name": revision.name,
                "definition": (
                    row.reference_definition
                    if row.is_imported and row.reference_definition is not None
                    else revision.definition
                ),
                "original_definition": (
                    revision.definition if row.is_imported else None
                ),
                "status": "published",
                "working_revision_id": None,
                "current": True,
                "version": revision.revision_number,
            }
        )

    def product(self, row) -> DataProductResponse:
        # The existing catalogue DTO omits source credentials and internal audit payloads.
        return DataProductResponse.model_validate(row)

    def asset(self, row: Asset | AssetRead) -> AssetRead:
        # Catalogue discovery does not disclose connector paths or arbitrary JSON; owners are public.
        return AssetRead.model_validate(row).model_copy(
            update={
                "metadata_json": None,
                "external_id": None,
                "external_qualified_name": None,
                "external_url": None,
                "source_system_id": None,
            }
        )

    def asset_overview(self, row: Asset | AssetRead) -> AssetRead:
        # Public overview cards include technical identity and collected display evidence, without connector settings.
        return AssetRead.model_validate(row).model_copy(
            update={
                "metadata_json": overview_metadata(row.metadata_json),
                "external_url": None,
            }
        )

    def search_relation(self, *, include_tags: bool = False, tag_id: int | None = None):
        # One approved corpus also backs classification and Tag scoped discovery.
        statements = []
        kinds = (
            "domain",
            "data_product",
            "glossary",
            "business_term",
            "data_asset",
            "critical_data_element",
        ) + (("tag",) if include_tags else ())
        for kind in kinds:
            model = MODELS[kind]
            name = model.__table__.c.get("name", literal(""))
            description = model.__table__.c.get("description", literal(""))
            domain = model.__table__.c.get("domain_id", literal(None))
            state = model.__table__.c.get("status", literal(None))
            statement = select(
                model.id.label("id"),
                name.label("title"),
                description.label("description"),
                domain.label("domain_id"),
                state.label("status"),
                model.updated_at,
                literal(kind).label("entity_type"),
            ).where(self.visibility.clause(kind))
            if kind == "domain":
                statement = select(
                    model.id.label("id"),
                    model.name.label("title"),
                    description.label("description"),
                    model.id.label("domain_id"),
                    literal(None).label("status"),
                    model.updated_at,
                    literal(kind).label("entity_type"),
                ).where(self.visibility.clause(kind))
            elif kind == "data_product":
                statement = select(
                    model.id.label("id"),
                    model.name.label("title"),
                    model.definition.label("description"),
                    model.domain_id,
                    model.status,
                    model.updated_at,
                    literal(kind).label("entity_type"),
                ).where(self.visibility.clause(kind))
            elif kind in {"business_term", "critical_data_element"}:
                statement = select(
                    model.id.label("id"),
                    Revision.name.label("title"),
                    func.coalesce(
                        BusinessTerm.reference_definition, Revision.definition
                    ).label("description"),
                    Glossary.domain_id,
                    literal(
                        "published" if kind == "business_term" else "APPROVED"
                    ).label("status"),
                    model.updated_at,
                    literal(kind).label("entity_type"),
                ).select_from(model)
                if kind == "critical_data_element":
                    statement = statement.join(
                        BusinessTerm,
                        BusinessTerm.id == CriticalDataElement.business_term_id,
                    )
                statement = (
                    statement.join(Glossary, Glossary.id == BusinessTerm.glossary_id)
                    .join(
                        Revision,
                        Revision.id == BusinessTerm.effective_published_revision_id,
                    )
                    .where(self.visibility.clause(kind))
                )
            # Collection intent survives the shared Glossary storage and public projection.
            statement = statement.add_columns(
                (
                    case((Glossary.is_collection.is_(True), "collection"), else_=None)
                    if kind == "glossary"
                    else literal(None)
                ).label("entity_subtype")
            )
            if tag_id is not None:
                statement = statement.where(
                    model.id.in_(
                        select(TagAssignment.entity_id).where(
                            TagAssignment.entity_type == kind,
                            TagAssignment.tag_id == tag_id,
                        )
                    )
                )
            # Missing catalogue fields need explicit types before PostgreSQL unions their projections.
            projected = statement.subquery()
            statements.append(
                select(
                    *(
                        column.cast(BigInteger).label(column.key)
                        if column.key in {"id", "domain_id"}
                        else column.cast(DateTime).label(column.key)
                        if column.key == "updated_at"
                        else column.cast(CatalogueString)
                        .collate("marketplace_ai_ci")
                        .label(column.key)
                        for column in projected.c
                    )
                )
            )
        return union_all(*statements).subquery()

    def classified_search(
        self, code: str, filters: ClassificationDiscoveryFilters
    ) -> ClassificationDiscoveryPage:
        # Keep the effective Classification join inside the visible public catalogue.
        public = self.search_relation(include_tags=True)
        effective = self.visibility.effective
        query = (
            select(public)
            .join(
                effective,
                (effective.c.target_id == public.c.id)
                & (effective.c.target_type == func.upper(public.c.entity_type)),
            )
            .where(
                public.c.entity_type.in_(
                    ["data_product", "data_asset", "critical_data_element", "tag"]
                )
            )
        )
        if code != "PUBLIC":
            query = query.where(false())
        if filters.search:
            query = query.where(
                public.c.title.icontains(filters.search, autoescape=True)
                | public.c.description.icontains(filters.search, autoescape=True)
            )
        # Different catalogue families can share an ID. Check both keys without adding rows.
        # Match the case-sensitive Assignment key when PostgreSQL hashes the catalogue kind.
        direct = (
            select(ClassificationAssignment.id)
            .where(
                ClassificationAssignment.target_type
                == func.upper(public.c.entity_type).collate("C"),
                ClassificationAssignment.target_id == public.c.id,
            )
            .exists()
        )
        if filters.mode == "direct" or filters.classification_origin == "direct":
            query = query.where(direct)
        elif filters.classification_origin == "inherited":
            query = query.where(effective.c.is_inherited == 1)
        if filters.domain_ids:
            query = query.where(public.c.domain_id.in_(filters.domain_ids))
        if filters.source_system_ids or filters.owner_ids:
            query = query.where(false())
        if filters.asset_types:
            query = query.where(
                public.c.entity_type == "data_asset",
                public.c.id.in_(
                    select(Asset.id)
                    .join(AssetType, AssetType.id == Asset.asset_type_id)
                    .where(AssetType.code.in_(filters.asset_types))
                ),
            )
        base = query.subquery()
        grouped = dict(
            self.db.execute(
                select(base.c.entity_type, func.count()).group_by(base.c.entity_type)
            ).all()
        )
        if filters.entity_type:
            query = query.where(public.c.entity_type == filters.entity_type)
        if filters.content_types:
            query = query.where(public.c.entity_type.in_(filters.content_types))
        order = {
            "updated": public.c.updated_at.desc(),
            "name-asc": public.c.title.asc(),
            "name-desc": public.c.title.desc(),
        }[filters.sort]
        # Only the page needs origin flags. Counts and facets keep their existing scopes.
        rows = self.db.execute(
            query.add_columns(
                case((direct, "PUBLIC")).label("direct_classification"),
                (effective.c.is_inherited == 1).label("is_inherited"),
            )
            .order_by(order, public.c.id, public.c.entity_type)
            .offset(filters.offset)
            .limit(filters.limit)
        ).mappings()
        # Only approved context names appear in filter options; personal/source facets stay absent.
        domain_options = [
            SearchFilterOption(id=identity, label=name, count=count)
            for identity, name, count in self.db.execute(
                select(Domain.id, Domain.name, func.count())
                .join(base, base.c.domain_id == Domain.id)
                .where(self.visibility.clause("domain"))
                .group_by(Domain.id, Domain.name)
                .order_by(Domain.name)
            )
        ]
        asset_options = [
            SearchStatusOption(value=code, count=count)
            for code, count in self.db.execute(
                select(AssetType.code, func.count())
                .join(Asset, Asset.asset_type_id == AssetType.id)
                .join(
                    base, (base.c.id == Asset.id) & (base.c.entity_type == "data_asset")
                )
                .group_by(AssetType.code)
                .order_by(AssetType.code)
            )
        ]
        return ClassificationDiscoveryPage(
            query=filters.search,
            total=self.count(query),
            counts=ClassificationDiscoveryCounts(
                data_assets=grouped.get("data_asset", 0),
                data_products=grouped.get("data_product", 0),
                critical_data_elements=grouped.get("critical_data_element", 0),
                tags=grouped.get("tag", 0),
                business_terms=0,
                domains=0,
                use_cases=0,
                glossaries=0,
                users=0,
            ),
            results=[
                ClassifiedResultItem(
                    **dict(row),
                    effective_classification="PUBLIC",
                )
                for row in rows
            ],
            facets=ClassificationDiscoveryFacets(
                domains=domain_options,
                source_systems=[],
                owners=[],
                statuses=[],
                asset_types=asset_options,
            ),
        )

    def search(
        self,
        q: str,
        *,
        entity_type: str | None = None,
        content_types: list[str] | None = None,
        domain_ids: list[int] | None = None,
        application_domain_ids: list[int] | None = None,
        statuses: list[str] | None = None,
        owner_ids: list[int] | None = None,
        source_system_ids: list[int] | None = None,
        offset: int = 0,
        limit: int = 20,
        tag_id: int | None = None,
    ) -> SearchResponse:
        # All discovery surfaces use SQL-filtered approved identities, including counts and suggestions.
        public = self.search_relation(tag_id=tag_id)
        conditions = []
        if q.strip():
            conditions.append(
                public.c.title.icontains(q.strip(), autoescape=True)
                | public.c.description.icontains(q.strip(), autoescape=True)
            )
        if domain_ids:
            conditions.append(public.c.domain_id.in_(domain_ids))
        if statuses:
            conditions.append(public.c.status.in_(statuses))
        if owner_ids or source_system_ids or application_domain_ids:
            # Private identities and source configuration are never filterable public metadata.
            conditions.append(false())
        base = select(public).where(*conditions)
        grouped = dict(
            self.db.execute(
                select(public.c.entity_type, func.count())
                .where(*conditions)
                .group_by(public.c.entity_type)
            ).all()
        )
        counts = SearchCounts(
            data_assets=grouped.get("data_asset", 0),
            data_products=grouped.get("data_product", 0),
            business_terms=grouped.get("business_term", 0),
            domains=grouped.get("domain", 0),
            glossaries=grouped.get("glossary", 0),
            critical_data_elements=grouped.get("critical_data_element", 0),
            use_cases=0,
            users=0,
        )
        if entity_type:
            base = base.where(public.c.entity_type == entity_type)
        if content_types:
            base = base.where(public.c.entity_type.in_(content_types))
        # Facets use the filtered approved corpus; no hidden name or count is consulted.
        facet_rows = base.subquery()
        domains = [
            SearchFilterOption(id=identity, label=name, count=count)
            for identity, name, count in self.db.execute(
                select(Domain.id, Domain.name, func.count())
                .join(facet_rows, facet_rows.c.domain_id == Domain.id)
                .where(self.visibility.clause("domain"))
                .group_by(Domain.id, Domain.name)
                .order_by(Domain.name)
            )
        ]
        status_options = [
            SearchStatusOption(value=value, count=count)
            for value, count in self.db.execute(
                select(facet_rows.c.status, func.count())
                .where(facet_rows.c.status.is_not(None))
                .group_by(facet_rows.c.status)
                .order_by(facet_rows.c.status)
            )
        ]
        # IDs are unique only within one entity type in the combined catalogue.
        rows = self.db.execute(
            base.order_by(public.c.title, public.c.id, public.c.entity_type)
            .offset(offset)
            .limit(limit)
        ).mappings()
        return SearchResponse(
            query=q,
            total=self.count(base),
            counts=counts,
            results=[SearchResultItem.model_validate(dict(row)) for row in rows],
            facets=SearchFacets(
                domains=domains, source_systems=[], owners=[], statuses=status_options
            ),
        )
