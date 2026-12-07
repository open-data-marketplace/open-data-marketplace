"""Family-specific search queries preserve catalogue visibility and ranking before aggregation."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.sql import Select

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.authorization.principal import AgentPrincipal, Principal
from app.business_rules.model import BusinessRule
from app.business_rules.repository import latest_statement
from app.business_rules.schemas import BusinessRuleFilters
from app.business_terms.models.revision import BusinessTermRevisionProperty
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.core.database.expressions import catalogue_text, escape_like_literal
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct, DataProductUseCase
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, restrict_to_visible
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.search.schemas import SearchEntityType
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.use_cases.strategy import strategy_filters, strategy_search
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

SEARCHABLE_TERM_PROPERTY_NAMES = (
    "synonym",
    "synonyms",
    "abbreviation",
    "abbreviations",
    "acronym",
    "acronyms",
    "alternative name",
    "alternative names",
)


def _text_match(columns: tuple, term: str):
    # Match the same phrase across each family's supported descriptive fields.
    escaped = escape_like_literal(term)
    return or_(*(column.ilike(f"%{escaped}%", escape="\\") for column in columns))


def _ranking(title, term: str, qualified_name=None, secondary_titles: tuple = ()):
    # Prefer exact names and codes before broader descriptive matches.
    escaped = escape_like_literal(term)
    title_columns = (title, *secondary_titles)
    exact_matches = tuple(
        (func.lower(column) == term.casefold(), 0) for column in title_columns
    )
    prefix_matches = tuple(
        (column.ilike(f"{escaped}%", escape="\\"), 1) for column in title_columns
    )
    title_matches = tuple(
        (column.ilike(f"%{escaped}%", escape="\\"), 2) for column in title_columns
    )
    qualified_contains = (
        qualified_name.ilike(f"%{escaped}%", escape="\\")
        if qualified_name is not None
        else literal(False)
    )
    return case(
        *exact_matches,
        *prefix_matches,
        *title_matches,
        (qualified_contains, 3),
        else_=4,
    )


def _projection(
    entity_type: SearchEntityType,
    *,
    entity_id,
    title,
    subtitle=None,
    description=None,
    domain_id=None,
    domain_name=None,
    source_system_id=None,
    source_system_name=None,
    status=None,
    owner_id=None,
    owner_name=None,
    entity_subtype=None,
    updated_at=None,
    logical_model_id=None,
    application_domain_id=None,
    application_domain_name=None,
) -> tuple:
    # Give every family a compatible result shape for combined results, counts and facets.
    return (
        (
            application_domain_id
            if application_domain_id is not None
            else literal(None)
        ).label("application_domain_id"),
        (
            application_domain_name
            if application_domain_name is not None
            else literal(None)
        ).label("application_domain_name"),
        (logical_model_id if logical_model_id is not None else literal(None)).label(
            "logical_model_id"
        ),
        literal(entity_type).label("entity_type"),
        entity_id.label("id"),
        title.label("title"),
        subtitle.label("subtitle")
        if subtitle is not None
        else literal(None).label("subtitle"),
        description.label("description")
        if description is not None
        else literal(None).label("description"),
        domain_id.label("domain_id")
        if domain_id is not None
        else literal(None).label("domain_id"),
        domain_name.label("domain_name")
        if domain_name is not None
        else literal(None).label("domain_name"),
        source_system_id.label("source_system_id")
        if source_system_id is not None
        else literal(None).label("source_system_id"),
        source_system_name.label("source_system_name")
        if source_system_name is not None
        else literal(None).label("source_system_name"),
        status.label("status") if status is not None else literal(None).label("status"),
        owner_id.label("owner_id")
        if owner_id is not None
        else literal(None).label("owner_id"),
        owner_name.label("owner_name")
        if owner_name is not None
        else literal(None).label("owner_name"),
        entity_subtype.label("entity_subtype")
        if entity_subtype is not None
        else literal(None).label("entity_subtype"),
        updated_at.label("updated_at")
        if updated_at is not None
        else literal(None).label("updated_at"),
    )


@dataclass(frozen=True)
class SearchContext:
    # Each builder receives one checked search scope without owning HTTP, counts or pagination.
    entity_type: SearchEntityType
    term: str
    user: Principal
    domain_ids: Sequence[int] = ()
    application_domain_ids: Sequence[int] = ()
    source_system_ids: Sequence[int] = ()
    statuses: Sequence[str] = ()
    owner_ids: Sequence[int] = ()
    glossary_ids: Sequence[int] = ()
    linked_data_product_ids: Sequence[int] = ()
    strategic_importances: Sequence[str] | None = None
    strategic_drivers: Sequence[str] | None = None
    include_synonyms: bool = False
    global_discovery: bool = False
    tag_id: int | None = None
    catalogue_context: bool = False

    def matches(self, columns: tuple, text: str):
        # Global discovery retains its existing bounded token expansion; ordinary search matches the phrase.
        tokens = (
            tuple(dict.fromkeys(text.split()))[:16] if self.global_discovery else ()
        )
        return or_(
            _text_match(columns, text),
            *(_text_match(columns, token) for token in tokens),
        )


def _owner_name():
    # Computed owner names keep catalogue case/accent matching across every search family.
    return catalogue_text(func.trim(func.concat(User.firstname, " ", User.lastname)))


def _asset_result_statement(
    entity_type: SearchEntityType, *, include_domain: bool = False
) -> Select:
    # Keep the summary fields and their required joins shared with page hydration.
    title = func.coalesce(func.nullif(func.trim(Asset.display_name), ""), Asset.name)
    statement = (
        select(
            *_projection(
                entity_type,
                entity_id=Asset.id,
                title=title,
                subtitle=Asset.external_qualified_name,
                description=Asset.description,
                domain_id=Domain.id if include_domain else None,
                domain_name=Domain.name if include_domain else None,
                application_domain_id=ApplicationDomain.id,
                application_domain_name=ApplicationDomain.name,
                source_system_id=SourceSystem.id,
                source_system_name=SourceSystem.name,
                status=Asset.status,
                entity_subtype=AssetType.code,
                updated_at=Asset.updated_at,
            )
        )
        .select_from(Asset)
        .join(AssetType, Asset.asset_type_id == AssetType.id)
        .outerjoin(SourceSystem, Asset.source_system_id == SourceSystem.id)
        .outerjoin(
            ApplicationDomain,
            SourceSystem.application_domain_id == ApplicationDomain.id,
        )
    )
    if include_domain:
        statement = statement.outerjoin(Domain, Asset.effective_domain_id == Domain.id)
    return statement


def _asset_matches(statement: Select, context: SearchContext) -> Select:
    # Apply the same Asset and Source System restrictions to summaries and ranked IDs.
    fields = (
        Asset.name,
        Asset.display_name,
        Asset.description,
        Asset.external_qualified_name,
    )
    statement = statement.where(context.matches(fields, context.term))
    if context.tag_id is not None or context.catalogue_context:
        # Asset domain context follows its canonical Source System, never a guessed product link.
        statement = statement.where(Asset.status != "archived")
        if context.domain_ids:
            statement = statement.where(
                Asset.effective_domain_id.in_(context.domain_ids)
            )
    if context.application_domain_ids:
        statement = statement.where(
            Asset.source_system_id.in_(
                select(SourceSystem.id).where(
                    SourceSystem.application_domain_id.in_(
                        context.application_domain_ids
                    )
                )
            )
        )
    if context.source_system_ids:
        statement = statement.where(
            Asset.source_system_id.in_(context.source_system_ids)
        )
    return statement


def _asset_rank(title, term: str):
    # Keep the existing technical and display-name precedence for every Asset result.
    return _ranking(
        title,
        term,
        Asset.external_qualified_name,
        secondary_titles=(Asset.name, Asset.display_name),
    ).label("relevance")


def asset_query(context: SearchContext) -> Select | None:
    # Counts, facets and Tag views reuse the full Asset summary shape.
    statement = _asset_result_statement(
        context.entity_type,
        include_domain=context.tag_id is not None or context.catalogue_context,
    )
    rank = _asset_rank(
        statement.selected_columns.title,
        context.term,
    )
    return _asset_matches(statement, context).add_columns(rank)


def ranked_asset_page(context: SearchContext, *, offset: int, limit: int) -> Select:
    # Page eligible matches using only the ordering keys before loading display metadata.
    title = func.coalesce(func.nullif(func.trim(Asset.display_name), ""), Asset.name)
    rank = _asset_rank(title, context.term)
    page = (
        _asset_matches(select(Asset.id, title.label("title"), rank), context)
        .order_by(rank, title, Asset.id)
        .offset(offset)
        .limit(limit)
        .subquery("ranked_asset_page")
    )
    return (
        _asset_result_statement("data_asset")
        .join(page, Asset.id == page.c.id)
        .order_by(page.c.relevance, page.c.title, page.c.id)
    )


def product_query(context: SearchContext) -> Select | None:
    # Build readable product summaries with the family's existing matching and lifecycle rules.
    title = DataProduct.name
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=DataProduct.id,
                title=title,
                description=DataProduct.definition,
                domain_id=Domain.id
                if context.global_discovery
                or context.tag_id is not None
                or context.catalogue_context
                else literal(None),
                domain_name=Domain.name
                if context.global_discovery
                or context.tag_id is not None
                or context.catalogue_context
                else literal(None),
                status=DataProduct.status,
                owner_id=User.id,
                owner_name=_owner_name(),
                updated_at=DataProduct.last_updated,
            )
        )
        .select_from(DataProduct)
        .join(Domain, DataProduct.domain_id == Domain.id)
        .join(User, DataProduct.data_product_owner_id == User.id)
        .where(
            context.matches((title, DataProduct.definition, Domain.name), context.term)
        )
    )
    if context.domain_ids:
        statement = statement.where(DataProduct.domain_id.in_(context.domain_ids))
    if context.statuses:
        statement = statement.where(DataProduct.status.in_(context.statuses))
    if context.owner_ids:
        statement = statement.where(
            DataProduct.data_product_owner_id.in_(context.owner_ids)
        )
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))


def term_query(context: SearchContext) -> Select | None:
    # Build readable term summaries with the family's existing matching and lifecycle rules.
    title = BusinessTerm.name
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=BusinessTerm.id,
                title=title,
                subtitle=Glossary.name,
                description=BusinessTerm.definition,
                domain_id=Domain.id,
                domain_name=Domain.name,
                status=BusinessTerm.status,
                owner_id=User.id,
                owner_name=_owner_name(),
                updated_at=BusinessTerm.updated_at,
            )
        )
        .select_from(BusinessTerm)
        .join(Glossary, BusinessTerm.glossary_id == Glossary.id)
        .join(Domain, Glossary.domain_id == Domain.id)
        .join(User, BusinessTerm.business_term_owner_id == User.id)
        .where(BusinessTerm.archived.is_(False))
    )
    if not context.global_discovery or not isinstance(context.user, AgentPrincipal):
        # Human discovery always honours privacy, including MCP catalogue search.
        statement = restrict_to_visible(statement, context.user)
    else:
        statement = statement.where(reference_visibility_clause(context.user))
    if context.domain_ids:
        statement = statement.where(Glossary.domain_id.in_(context.domain_ids))
    if context.glossary_ids:
        statement = statement.where(BusinessTerm.glossary_id.in_(context.glossary_ids))
    if context.statuses:
        statement = statement.where(BusinessTerm.status.in_(context.statuses))
    if context.owner_ids:
        statement = statement.where(
            BusinessTerm.business_term_owner_id.in_(context.owner_ids)
        )
    term_matches = [
        context.matches((title, BusinessTerm.definition, Glossary.name), context.term)
    ]
    if context.include_synonyms:
        synonym_match = (
            select(BusinessTermRevisionProperty.id)
            .where(
                BusinessTermRevisionProperty.revision_id
                == func.coalesce(
                    BusinessTerm.effective_published_revision_id,
                    BusinessTerm.working_revision_id,
                ),
                func.lower(BusinessTermRevisionProperty.name).in_(
                    SEARCHABLE_TERM_PROPERTY_NAMES
                ),
                BusinessTermRevisionProperty.value.ilike(
                    f"%{escape_like_literal(context.term)}%", escape="\\"
                ),
            )
            .exists()
        )
        term_matches.append(synonym_match)
    statement = statement.where(or_(*term_matches))
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))


def cde_query(context: SearchContext) -> Select | None:
    # Build readable cde summaries with the family's existing matching and lifecycle rules.
    # A designation is discovered through its canonical Term without copying business semantics.
    cde = CriticalDataElement
    title = BusinessTerm.name
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=cde.id,
                title=title,
                subtitle=case(
                    (cde.data_domain_id.is_(None), "Enterprise CDE"),
                    else_="Domain CDE",
                ),
                description=cde.justification,
                domain_id=Domain.id,
                domain_name=func.coalesce(Domain.name, "All domains"),
                status=cde.status,
                owner_id=User.id,
                owner_name=_owner_name(),
                entity_subtype=cde.criticality,
                updated_at=cde.updated_at,
            )
        )
        .select_from(cde)
        .join(BusinessTerm, cde.business_term_id == BusinessTerm.id)
        .join(Glossary, BusinessTerm.glossary_id == Glossary.id)
        .outerjoin(Domain, cde.data_domain_id == Domain.id)
        .outerjoin(User, cde.owner_id == User.id)
        .where(
            BusinessTerm.archived.is_(False),
            context.matches(
                (
                    title,
                    BusinessTerm.definition,
                    cde.justification,
                    cde.business_impact,
                ),
                context.term,
            ),
        )
    )
    # Independent agents cannot turn a readable Term into authority over another designation scope.
    if isinstance(context.user, AgentPrincipal):
        statement = statement.where(cde.data_domain_id == context.user.domain_id)
    # CDE discovery always respects the same glossary visibility as its detail API.
    statement = restrict_to_visible(statement, context.user)
    if context.domain_ids:
        statement = statement.where(cde.data_domain_id.in_(context.domain_ids))
    if context.statuses:
        statement = statement.where(cde.status.in_(context.statuses))
    if context.owner_ids:
        statement = statement.where(cde.owner_id.in_(context.owner_ids))
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))


def logical_query(
    context: SearchContext,
    *,
    concept: type[LogicalDataModel] | type[LogicalEntity] | type[LogicalAttribute],
) -> Select | None:
    # Build readable logical summaries with the family's existing matching and lifecycle rules.
    # Published parents are required too, so hidden Models never leak through their children.
    model = LogicalDataModel
    description = (
        LogicalDataModel.description
        if concept is LogicalDataModel
        else LogicalEntity.definition
        if concept is LogicalEntity
        else LogicalAttribute.definition
    )
    summary_context = concept.code
    if concept is LogicalEntity:
        summary_context = func.concat(concept.code, " · ", model.name)
    elif concept is LogicalAttribute:
        summary_context = func.concat(
            concept.code, " · ", LogicalEntity.name, " → ", model.name
        )
    statement = select(
        *_projection(
            context.entity_type,
            entity_id=concept.id,
            title=concept.name,
            subtitle=summary_context,
            description=description,
            domain_id=Domain.id,
            domain_name=Domain.name,
            status=concept.status,
            updated_at=concept.updated_at,
            logical_model_id=model.id,
            application_domain_id=ApplicationDomain.id,
            application_domain_name=ApplicationDomain.name,
        )
    ).select_from(model)
    if concept is not model:
        statement = statement.join(
            LogicalEntity, LogicalEntity.logical_data_model_id == model.id
        )
        statement = statement.where(LogicalEntity.status == "published")
    if concept is LogicalAttribute:
        statement = statement.join(
            LogicalAttribute, LogicalAttribute.logical_entity_id == LogicalEntity.id
        )
    statement = (
        statement.outerjoin(Domain, model.data_domain_id == Domain.id)
        .outerjoin(
            ApplicationDomain, model.application_domain_id == ApplicationDomain.id
        )
        .where(
            model.status == "published",
            concept.status == "published",
            context.matches((concept.name, concept.code, description), context.term),
        )
    )
    # Governance and application IDs are independent, even if the two tables reuse a number.
    if context.application_domain_ids:
        statement = statement.where(
            model.application_domain_id.in_(context.application_domain_ids)
        )
    if context.domain_ids:
        statement = statement.where(model.data_domain_id.in_(context.domain_ids))
    if isinstance(context.user, AgentPrincipal) and not context.global_discovery:
        statement = statement.where(model.data_domain_id == context.user.domain_id)
    rank = _ranking(concept.name, context.term, secondary_titles=(concept.code,))

    return statement.add_columns(rank.label("relevance"))


def rule_query(context: SearchContext) -> Select | None:
    # Build readable rule summaries with the family's existing matching and lifecycle rules.
    # Choose the latest version before matching; historical wording cannot resurrect an old Rule.
    latest = (
        latest_statement(BusinessRuleFilters())
        .with_only_columns(BusinessRule.id)
        .subquery()
    )
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=BusinessRule.id,
                title=BusinessRule.name,
                subtitle=func.concat(
                    BusinessRule.code, " · Version ", BusinessRule.version
                ),
                description=BusinessRule.description,
                domain_id=Domain.id,
                domain_name=Domain.name,
                status=BusinessRule.status,
                owner_id=User.id,
                owner_name=_owner_name(),
                updated_at=BusinessRule.updated_at,
            )
        )
        .select_from(BusinessRule)
        .join(latest, latest.c.id == BusinessRule.id)
        .join(Domain, Domain.id == BusinessRule.data_domain_id)
        .outerjoin(User, User.id == BusinessRule.owner_id)
        .where(
            context.matches(
                (
                    BusinessRule.name,
                    BusinessRule.code,
                    BusinessRule.rule_key,
                    BusinessRule.description,
                ),
                context.term,
            )
        )
    )
    if context.domain_ids:
        statement = statement.where(BusinessRule.data_domain_id.in_(context.domain_ids))
    if context.statuses:
        statement = statement.where(BusinessRule.status.in_(context.statuses))
    if context.owner_ids:
        statement = statement.where(BusinessRule.owner_id.in_(context.owner_ids))
    if isinstance(context.user, AgentPrincipal) and not context.global_discovery:
        statement = statement.where(
            BusinessRule.data_domain_id == context.user.domain_id
        )
    rank = _ranking(
        BusinessRule.name,
        context.term,
        secondary_titles=(BusinessRule.code, BusinessRule.rule_key),
    )

    return statement.add_columns(rank.label("relevance"))


def domain_query(context: SearchContext) -> Select | None:
    # Build readable domain summaries with the family's existing matching and lifecycle rules.
    title = Domain.name
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=Domain.id,
                title=title,
                description=Domain.description,
                domain_id=Domain.id,
                domain_name=Domain.name,
                owner_id=User.id,
                owner_name=_owner_name(),
                updated_at=Domain.updated_at,
            )
        )
        .select_from(Domain)
        .join(User, Domain.functional_owner_id == User.id)
        .where(context.matches((title, Domain.description), context.term))
    )
    if context.domain_ids:
        statement = statement.where(Domain.id.in_(context.domain_ids))
    if context.owner_ids:
        statement = statement.where(Domain.functional_owner_id.in_(context.owner_ids))
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))


def use_case_query(context: SearchContext) -> Select | None:
    # Build readable use case summaries with the family's existing matching and lifecycle rules.
    title = UseCase.name
    # Match individual saved benefits without duplicating the parent result or changing pagination.
    benefit_match = (
        select(BusinessValue.id)
        .where(
            BusinessValue.use_case_id == UseCase.id,
            context.matches(
                (BusinessValue.name, BusinessValue.description), context.term
            ),
        )
        .exists()
    )
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=UseCase.id,
                title=title,
                description=UseCase.description,
                domain_id=Domain.id,
                domain_name=Domain.name,
                status=UseCase.status,
                owner_id=User.id,
                owner_name=_owner_name(),
                updated_at=UseCase.updated_at,
            )
        )
        .select_from(UseCase)
        .join(Domain, UseCase.domain_id == Domain.id)
        .join(User, UseCase.use_case_owner_id == User.id)
        .where(
            or_(
                context.matches(
                    (
                        title,
                        UseCase.description,
                        UseCase.business_objective,
                        Domain.name,
                        User.username,
                        _owner_name(),
                    ),
                    context.term,
                ),
                benefit_match,
                strategy_search(context.term),
            )
        )
    )
    statement = statement.where(
        *strategy_filters(context.strategic_importances, context.strategic_drivers)
    )
    if context.domain_ids:
        statement = statement.where(UseCase.domain_id.in_(context.domain_ids))
    if context.statuses:
        statement = statement.where(UseCase.status.in_(context.statuses))
    if context.owner_ids:
        statement = statement.where(UseCase.use_case_owner_id.in_(context.owner_ids))
    if context.linked_data_product_ids:
        statement = statement.where(
            select(DataProductUseCase.id)
            .where(
                DataProductUseCase.use_case_id == UseCase.id,
                DataProductUseCase.data_product_id.in_(context.linked_data_product_ids),
            )
            .exists()
        )
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))


def glossary_query(context: SearchContext) -> Select | None:
    # Build readable glossary summaries with the family's existing matching and lifecycle rules.
    title = Glossary.name
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=Glossary.id,
                title=title,
                description=Glossary.description,
                status=Glossary.status
                if context.tag_id is not None or context.catalogue_context
                else None,
                domain_id=Domain.id,
                domain_name=Domain.name,
                owner_id=User.id,
                owner_name=_owner_name(),
                entity_subtype=case(
                    (Glossary.is_collection.is_(True), "collection"), else_=None
                ),
                updated_at=Glossary.updated_at,
            )
        )
        .select_from(Glossary)
        .join(Domain, Glossary.domain_id == Domain.id)
        .join(User, Glossary.glossary_owner_id == User.id)
        .where(context.matches((title, Glossary.description), context.term))
    )
    if not context.global_discovery or not isinstance(context.user, AgentPrincipal):
        # Human discovery always honours privacy, including MCP catalogue search.
        statement = restrict_to_visible(statement, context.user)
    if context.domain_ids:
        statement = statement.where(Glossary.domain_id.in_(context.domain_ids))
    if context.owner_ids:
        statement = statement.where(Glossary.glossary_owner_id.in_(context.owner_ids))
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))


def user_query(context: SearchContext) -> Select | None:
    # Build readable user summaries with the family's existing matching and lifecycle rules.
    title = func.coalesce(
        func.nullif(func.trim(func.concat(User.firstname, " ", User.lastname)), ""),
        User.username,
    )
    primary_domain_id = (
        select(UserDomainResponsibility.domain_id)
        .where(UserDomainResponsibility.user_id == User.id)
        .order_by(UserDomainResponsibility.domain_id)
        .limit(1)
        .scalar_subquery()
    )
    statement = (
        select(
            *_projection(
                context.entity_type,
                entity_id=User.id,
                title=title,
                subtitle=User.username,
                domain_id=Domain.id,
                domain_name=Domain.name,
                updated_at=User.updated_at,
            )
        )
        .select_from(User)
        .outerjoin(Domain, Domain.id == primary_domain_id)
        .where(
            context.matches(
                (User.username, User.firstname, User.lastname, title), context.term
            )
        )
    )
    # People profiles are catalogue content; independent agents still need explicit discovery authority.
    if not context.global_discovery and isinstance(context.user, AgentPrincipal):
        return None
    if context.domain_ids:
        statement = statement.where(
            select(UserDomainResponsibility.id)
            .where(
                UserDomainResponsibility.user_id == User.id,
                UserDomainResponsibility.domain_id.in_(context.domain_ids),
            )
            .exists()
        )
    rank = _ranking(title, context.term)

    return statement.add_columns(rank.label("relevance"))
