"""Find explicitly defined metadata omissions without changing catalogue records."""

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Select, case, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, aliased

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database.deadlines import bounded
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.mcp.config import settings
from app.mcp.schemas import PaginationMetadata
from app.mcp.service import marketplace_url
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase

GovernanceEntity = Literal[
    "data_product",
    "use_case",
    "domain",
    "data_asset",
    "glossary",
    "business_term",
    "source_system",
]
GapCode = Literal["missing_description", "missing_owner"]


class FindGovernanceGapsInput(BaseModel):
    # Filters narrow the report; human callers keep their private-glossary restrictions.
    model_config = ConfigDict(extra="forbid")
    entity_types: list[GovernanceEntity] | None = Field(
        default=None, min_length=1, max_length=7
    )
    gap_types: list[GapCode] | None = Field(default=None, min_length=1, max_length=2)
    query: str | None = Field(
        default=None, min_length=1, max_length=settings.max_query_length
    )
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0, le=10000)

    @field_validator("query")
    @classmethod
    def nonblank_query(cls, value: str | None) -> str | None:
        # An omitted query checks the whole catalogue; supplied wording must identify a useful name filter.
        if value is not None and not value.strip():
            raise ValueError("Supply name wording or omit query")
        return value.strip() if value is not None else None


class GovernanceGap(BaseModel):
    # A finding states the missing field and the exact business rule, without inventing a quality score.
    code: GapCode
    field: str
    explanation: str


class GovernanceGapFinding(BaseModel):
    # Return stable identities and links so a governance agent can inspect or route the issue separately.
    entity_type: GovernanceEntity
    id: int
    name: str
    domain_id: int | None = None
    domain_name: str | None = None
    gaps: list[GovernanceGap]
    url: str


class FindGovernanceGapsResponse(BaseModel):
    # Totals count distinct matching records; a record with two gaps appears only once.
    items: list[GovernanceGapFinding]
    pagination: PaginationMetadata
    scope: Literal["all_domains"] = "all_domains"
    filters_applied: FindGovernanceGapsInput
    rules: dict[str, str] = Field(
        default_factory=lambda: {
            "missing_description": "The stored description/definition is null, empty or whitespace-only. Applies to all seven supported metadata types.",
            "missing_owner": "Assets have no explicit or inherited Data Owner; Source systems have no Application owner. Other supported types require an owner in the database and are not flagged by this check. Conflicting inherited assignments are not classified as missing ownership.",
        }
    )


def _asset_owners(query: str | None):
    # Reachability is sufficient for a missing-owner check: any nearest ancestor assignment prevents absence.
    # UNION DISTINCT deduplicates root/ancestor pairs, terminates cycles and avoids inventing an inheritance depth.
    roots = select(Asset.id.label("root_id"), Asset.id.label("ancestor_id")).where(
        Asset.data_owner_id.is_(None)
    )
    if query is not None:
        roots = roots.where(
            func.coalesce(Asset.display_name, Asset.name).icontains(
                query, autoescape=True
            )
        )
    ancestors = roots.cte("governance_ancestors", recursive=True)
    node = aliased(Asset)
    ancestors = ancestors.union(
        select(ancestors.c.root_id, AssetRelationship.source_asset_id)
        .select_from(ancestors)
        .join(node, node.id == ancestors.c.ancestor_id)
        .join(
            AssetRelationship,
            AssetRelationship.target_asset_id == ancestors.c.ancestor_id,
        )
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .where(node.data_owner_id.is_(None), AssetRelationshipType.code == "contains")
    )
    assigned = aliased(Asset)
    return (
        select(ancestors.c.root_id)
        .join(assigned, assigned.id == ancestors.c.ancestor_id)
        .where(assigned.data_owner_id.is_not(None))
        .distinct()
        .subquery("governance_owned_assets")
    )


def _projection(
    kind: GovernanceEntity,
    data: FindGovernanceGapsInput,
    selected: set[GapCode],
    actor: Principal | None = None,
) -> Select:
    # Reuse the actual metadata fields; Users have neither description nor owner fields and are not checked.
    models = {
        "data_product": DataProduct,
        "use_case": UseCase,
        "domain": Domain,
        "data_asset": Asset,
        "glossary": Glossary,
        "business_term": BusinessTerm,
        "source_system": SourceSystem,
    }
    model = models[kind].__table__
    name = (
        func.coalesce(Asset.display_name, Asset.name)
        if kind == "data_asset"
        else model.c.name
    )
    description = (
        DataProduct.definition
        if kind == "data_product"
        else BusinessTerm.definition
        if kind == "business_term"
        else model.c.description
    )
    domain_id = literal(None)
    domain_name = literal(None)
    # Required ownership on Domains, Products, Use Cases, Glossaries and Terms cannot be absent under current constraints.
    no_owner = literal(False)
    if kind == "source_system":
        no_owner = SourceSystem.application_owner_id.is_(None)
    statement = select(model.c.id).select_from(model)
    if kind in {"data_product", "use_case", "glossary"}:
        statement = statement.join(Domain, model.c.domain_id == Domain.id)
        domain_id, domain_name = Domain.id, Domain.name
    elif kind == "domain":
        domain_id, domain_name = Domain.id, Domain.name
    elif kind == "business_term":
        revision_id = func.coalesce(
            BusinessTerm.published_revision_id, BusinessTerm.working_revision_id
        )
        statement = (
            statement.join(Glossary, BusinessTerm.glossary_id == Glossary.id)
            .join(Domain, Glossary.domain_id == Domain.id)
            .outerjoin(BusinessTermRevision, BusinessTermRevision.id == revision_id)
        )
        description = func.coalesce(
            BusinessTermRevision.definition, BusinessTerm.definition
        )
        name = func.coalesce(BusinessTermRevision.name, BusinessTerm.name)
        domain_id, domain_name = Domain.id, Domain.name
        statement = statement.where(BusinessTerm.current.is_(True))
    elif kind == "data_asset" and "missing_owner" in selected:
        owned = _asset_owners(data.query)
        statement = statement.outerjoin(owned, owned.c.root_id == Asset.id)
        no_owner = Asset.data_owner_id.is_(None) & owned.c.root_id.is_(None)
    # Human governance reports must not expose hidden glossary or term identities.
    if (
        actor is not None
        and not isinstance(actor, AgentPrincipal)
        and kind in {"glossary", "business_term"}
    ):
        statement = restrict_to_visible(statement, actor)
    # POSIX whitespace includes tabs/newlines; non-empty markup is still stored description text, not assessed prose quality.
    blank = ~func.regexp_like(
        func.coalesce(description, "").collate("C"), "[^[:space:]]"
    )
    missing_description = blank if "missing_description" in selected else literal(False)
    missing_owner = no_owner if "missing_owner" in selected else literal(False)
    statement = statement.with_only_columns(
        literal(kind).label("entity_type"),
        model.c.id.label("id"),
        name.label("name"),
        domain_id.label("domain_id"),
        domain_name.label("domain_name"),
        case((missing_description, True), else_=False).label("missing_description"),
        case((missing_owner, True), else_=False).label("missing_owner"),
        maintain_column_froms=True,
    ).where(or_(missing_description, missing_owner))
    if data.query is not None:
        statement = statement.where(name.icontains(data.query, autoescape=True))
    return statement


def find_governance_gaps(
    data: FindGovernanceGapsInput, db: Session, actor: Principal | None = None
) -> FindGovernanceGapsResponse:
    # Apply checks and human glossary privacy before counting or pagination.
    types = tuple(dict.fromkeys(data.entity_types or get_args(GovernanceEntity)))
    selected = set(data.gap_types or get_args(GapCode))
    matches = union_all(
        *(_projection(kind, data, selected, actor) for kind in types)
    ).subquery("governance_gaps")
    total = db.scalar(bounded(select(func.count()).select_from(matches), 4000)) or 0
    rows = db.execute(
        bounded(
            select(matches)
            .order_by(matches.c.entity_type, matches.c.id)
            .offset(data.offset)
            .limit(data.limit),
            4000,
        )
    ).mappings()
    items: list[GovernanceGapFinding] = []
    for row in rows:
        # Only the requested omissions are returned; no change is performed and no connection metadata is loaded.
        kind = row["entity_type"]
        gaps: list[GovernanceGap] = []
        if row["missing_description"]:
            gaps.append(
                GovernanceGap(
                    code="missing_description",
                    field="definition"
                    if kind in {"business_term", "data_product"}
                    else "description",
                    explanation="The stored description or definition is null, empty or whitespace-only.",
                )
            )
        if row["missing_owner"]:
            gaps.append(
                GovernanceGap(
                    code="missing_owner",
                    field="data_owner_id"
                    if kind == "data_asset"
                    else "application_owner_id",
                    explanation="No explicit or inherited Data Owner is recorded."
                    if kind == "data_asset"
                    else "No Application owner is recorded.",
                )
            )
        items.append(
            GovernanceGapFinding(
                entity_type=kind,
                id=row["id"],
                name=row["name"],
                domain_id=row["domain_id"],
                domain_name=row["domain_name"],
                gaps=gaps,
                url=marketplace_url(kind, row["id"]),
            )
        )
    return FindGovernanceGapsResponse(
        items=items,
        pagination=PaginationMetadata(
            offset=data.offset,
            limit=data.limit,
            returned=len(items),
            total=total,
            has_more=data.offset + len(items) < total,
        ),
        filters_applied=data,
    )
