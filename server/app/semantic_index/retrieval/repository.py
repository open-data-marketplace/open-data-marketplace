"""Shared SQL visibility and lifecycle projections for every retrieval stage."""

from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from typing import cast

from sqlalchemy import Select, case, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, load_only, raiseload

from app.authorization.experience_access import guest_catalogue_available
from app.authorization.principal import Principal
from app.business_terms.models.revision import BusinessTermRevision as Revision
from app.business_terms.models.revision import BusinessTermRevisionProperty as Property
from app.business_terms.models.term import BusinessTerm
from app.core.database.deadlines import bounded
from app.core.database.errors import sqlstate
from app.core.database.expressions import escape_like_literal
from app.data_products.model import (
    DataProduct,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.search.service import (
    SEARCHABLE_TERM_PROPERTY_NAMES,
    STATUS_VALUES,
    EntityType,
)
from app.semantic_index.indexing.processor import transient_database_error
from app.semantic_index.indexing.resources import offload
from app.semantic_index.model import PUBLIC_ENTITY_TYPES
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.representations.text import plain
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.users.model import User

from .errors import Code, RetrievalError
from .lexical import use_case_keyword_text
from .schemas import (
    AuthorizedRetrievalFilters,
    Candidate,
    DomainSummary,
    KeywordEvidence,
    LoadedEntity,
    RelationshipEvidence,
    RetrievalContext,
)
from .settings import RetrievalSettings

Identity = tuple[Entity, int]
SessionFactory = Callable[[], Session]
ASSOCIATION_TYPES = frozenset(
    {"data_product_use_case", "data_product_business_term", "use_case_business_term"}
)


@dataclass(frozen=True)
class Link:
    target: Identity
    evidence: RelationshipEvidence


class MarketplaceRepository:
    def __init__(self, sessions: SessionFactory, settings: RetrievalSettings):
        self.sessions, self.settings = sessions, settings

    def actor(self, db: Session, context: RetrievalContext) -> User:
        # Revalidate the principal in each authoritative transaction, not a payload role.
        query = (
            select(User)
            .options(
                load_only(User.id, User.role), raiseload(User.domain_responsibilities)
            )
            .where(User.id == context.principal_id, User.is_disabled.is_(False))
        )
        if context.session_version is not None:
            query = query.where(User.session_version == context.session_version)
        actor = db.scalar(self.bounded(query.limit(1)))
        if actor is None:
            raise RetrievalError(Code.AUTHORIZATION)
        return actor

    def read_principal(self, db: Session, context: RetrievalContext) -> Principal:
        # Ordinary retrieval resolves a live User; specialised discovery can supply an authenticated agent.
        return self.actor(db, context)

    def bounded(self, query: Select) -> Select:
        milliseconds = int(self.settings.stage_timeout_seconds * 1000)
        return bounded(query, milliseconds)

    def restrict_glossaries(self, query: Select, actor: Principal) -> Select:
        # Current glossary privacy is enforced before authoritative results leave the database.
        return restrict_to_visible(query, actor)

    def projection(
        self, kind: Entity, filters: AuthorizedRetrievalFilters, actor: Principal
    ) -> Select:
        """Reuse glossary read policy and serve revision content, never draft projections."""
        if kind == Entity.BUSINESS_TERM:
            model = BusinessTerm
            revision_id = (
                func.coalesce(model.published_revision_id, model.working_revision_id)
                if filters.include_drafts
                else model.published_revision_id
            )
            status = case(
                (model.archived.is_(True), "archived"),
                (model.published_revision_id.is_not(None), "published"),
                else_="draft",
            )
            query = (
                select(
                    model.id.label("id"),
                    Revision.name.label("name"),
                    Revision.definition.label("description"),
                    literal("").label("objective"),
                    literal("").label("outcome"),
                    Glossary.name.label("glossary"),
                    Domain.id.label("domain_id"),
                    Domain.name.label("domain_name"),
                    status.label("status"),
                    Revision.id.label("revision_id"),
                )
                .select_from(model)
                .where(model.referenced_business_concept_id.is_(None))
                .join(Glossary, model.glossary_id == Glossary.id)
                .join(Domain, Glossary.domain_id == Domain.id)
                .join(Revision, revision_id == Revision.id)
            )
            query = self.restrict_glossaries(query, actor)
            if not filters.include_archived:
                query = query.where(model.archived.is_(False))
        else:
            model = DataProduct if kind == Entity.DATA_PRODUCT else UseCase
            status = model.status
            query = (
                select(
                    model.id.label("id"),
                    model.name.label("name"),
                    (
                        DataProduct.definition
                        if kind == Entity.DATA_PRODUCT
                        else UseCase.description
                    ).label("description"),
                    (
                        UseCase.business_objective
                        if kind == Entity.USE_CASE
                        else literal("")
                    ).label("objective"),
                    literal("").label("outcome"),
                    literal("").label("glossary"),
                    Domain.id.label("domain_id"),
                    Domain.name.label("domain_name"),
                    status.label("status"),
                    # Non-Term families still share the integer revision identity used by synonym matching.
                    literal(None, type_=Revision.id.type).label("revision_id"),
                )
                .select_from(model)
                .join(Domain, model.domain_id == Domain.id)
            )
            eligible = ["published"] if kind == Entity.DATA_PRODUCT else ["active"]
            if filters.include_drafts:
                eligible += (
                    ["ideation", "design", "build"]
                    if kind == Entity.DATA_PRODUCT
                    else ["proposed"]
                )
            if filters.include_archived:
                eligible += (
                    ["retired", "contained"]
                    if kind == Entity.DATA_PRODUCT
                    else ["retired"]
                )
            query = query.where(status.in_(eligible))
        if isinstance(actor, User) and actor.role == "guest":
            # Use the same filter when hydrating vector hits and when reading related entities.
            query = query.where(guest_catalogue_available(kind.value))
        if kind not in filters.entity_types:
            query = query.where(literal(False))
        if filters.domain_ids is not None:
            query = query.where(Domain.id.in_(filters.domain_ids))
        if filters.statuses is not None:
            supported = (
                {"draft", "published", "archived"}
                if kind == Entity.BUSINESS_TERM
                else set(STATUS_VALUES[cast(EntityType, kind.value)])
            )
            query = query.where(
                status.in_(
                    tuple(value for value in filters.statuses if value in supported)
                )
            )
        if filters.entity_ids is not None:
            query = query.where(model.id.in_(filters.entity_ids))
        return query

    def _synonyms(self, revision):
        return select(Property.value).where(
            Property.revision_id == revision,
            func.lower(Property.name).in_(SEARCHABLE_TERM_PROPERTY_NAMES),
        )

    def keyword(
        self,
        text: str,
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
    ) -> tuple[Candidate, ...]:
        """Match the authorized population before bounding ranked lexical candidates."""
        found: list[tuple[float, str, Entity, int, str, tuple[str, ...]]] = []
        with self.sessions() as db:
            actor = self.read_principal(db, context)
            for kind in filters.entity_types:
                # Eligibility is not a catalogue window: a later exact match must still compete.
                base = self.projection(kind, filters, actor).subquery()
                fields = (
                    base.c.name,
                    base.c.description,
                    base.c.objective,
                    base.c.outcome,
                    base.c.glossary,
                )
                tokens = tuple(dict.fromkeys(text.split()))[:16]
                exact = func.lower(base.c.name) == text.casefold()
                synonym = (
                    self._synonyms(base.c.revision_id)
                    .where(func.lower(Property.value) == text.casefold())
                    .exists()
                )
                phrase = or_(
                    *(
                        column.ilike(f"%{escape_like_literal(text)}%", escape="\\")
                        for column in fields
                    )
                )
                prefix = base.c.name.ilike(f"{escape_like_literal(text)}%", escape="\\")
                overlap = sum(
                    (
                        case(
                            (
                                or_(
                                    *(
                                        column.ilike(
                                            f"%{escape_like_literal(token)}%",
                                            escape="\\",
                                        )
                                        for column in fields
                                    )
                                ),
                                1,
                            ),
                            else_=0,
                        )
                        for token in tokens
                    ),
                    literal(0),
                )
                score = case(
                    (exact, 1000),
                    (synonym, 900),
                    (prefix, 800),
                    (phrase, 700),
                    else_=overlap,
                )
                match = case(
                    (exact, "exact_name"),
                    (synonym, "exact_synonym"),
                    (prefix, "prefix"),
                    (phrase, "phrase"),
                    else_="token_overlap",
                )
                query = (
                    select(
                        base.c.id,
                        base.c.name,
                        score.label("score"),
                        match.label("match"),
                    )
                    .where(score > 0)
                    .order_by(score.desc(), base.c.name, base.c.id)
                    .limit(min(limit, self.settings.keyword_scan_limit))
                )
                if kind == Entity.USE_CASE and tokens:
                    # The indexed superset narrows SQL work, never the eligible catalogue or final match semantics.
                    searchable = use_case_keyword_text(
                        base.c.name, base.c.description, base.c.objective
                    )
                    query = query.where(
                        or_(
                            exact,
                            *(
                                searchable.ilike(
                                    func.marketplace_search_key(
                                        literal(
                                            f"%{escape_like_literal(token)}%"
                                        ).collate("C")
                                    ).collate("C"),
                                    escape="\\",
                                )
                                for token in tokens
                            ),
                        )
                    )
                for row in db.execute(self.bounded(query)):
                    found.append(
                        (
                            float(row.score),
                            str(row.name),
                            kind,
                            int(row.id),
                            str(row.match),
                            ("name",)
                            if row.match in {"exact_name", "prefix"}
                            else ("synonym",)
                            if row.match == "exact_synonym"
                            else ("approved_text",),
                        )
                    )
        found.sort(key=lambda row: (-row[0], row[1].casefold(), row[2], row[3]))
        return tuple(
            Candidate(
                entity_type=kind,
                entity_id=identifier,
                keyword_matches=(
                    KeywordEvidence.model_validate(
                        {
                            "rank": rank,
                            "score": score,
                            "match_type": match,
                            "matched_fields": fields,
                        }
                    ),
                ),
            )
            for rank, (score, _, kind, identifier, match, fields) in enumerate(
                found[:limit], 1
            )
        )

    def load(
        self,
        identities: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        *,
        db: Session | None = None,
    ) -> dict[Identity, LoadedEntity]:
        # Detail tools reuse their transaction so a read never needs a second pool connection.
        return self._load(identities, filters, context, db=db)

    def _load(
        self,
        identities: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        *,
        db: Session | None = None,
    ) -> dict[Identity, LoadedEntity]:
        """Load summaries in three batches plus one bounded revision-property query."""
        result: dict[Identity, LoadedEntity] = {}
        with self.sessions() if db is None else nullcontext(db) as db:
            actor = self.read_principal(db, context)
            revisions: dict[int, Identity] = {}
            for kind in filters.entity_types:
                ids = [
                    identifier
                    for entity_type, identifier in identities
                    if entity_type == kind
                ]
                if not ids:
                    continue
                base = self.projection(kind, filters, actor).subquery()
                for row in db.execute(
                    self.bounded(select(base).where(base.c.id.in_(ids)).limit(len(ids)))
                ):
                    identity = kind, int(row.id)
                    result[identity] = LoadedEntity(
                        entity_type=kind,
                        entity_id=row.id,
                        name=plain(row.name)[:255],
                        description=plain(row.description)[:2000] or None,
                        domain=DomainSummary(id=row.domain_id, name=row.domain_name),
                        status=row.status,
                        url=f"/#{'data-products' if kind == Entity.DATA_PRODUCT else 'use-cases' if kind == Entity.USE_CASE else 'business-terms'}/{row.id}",
                    )
                    if row.revision_id is not None:
                        revisions[row.revision_id] = identity
            if revisions:
                properties = (
                    select(
                        Property.revision_id.label("revision"),
                        Property.value,
                        func.row_number()
                        .over(
                            partition_by=Property.revision_id,
                            order_by=(Property.name, Property.ordinal, Property.id),
                        )
                        .label("position"),
                    )
                    .where(
                        Property.revision_id.in_(tuple(revisions)),
                        func.lower(Property.name).in_(SEARCHABLE_TERM_PROPERTY_NAMES),
                    )
                    .subquery()
                )
                synonyms: dict[Identity, list[str]] = {}
                for row in db.execute(
                    self.bounded(
                        select(properties)
                        .where(properties.c.position <= 100)
                        .limit(100 * len(revisions))
                    )
                ):
                    synonyms.setdefault(revisions[row.revision], []).append(
                        plain(row.value)
                    )
                for identity, values in synonyms.items():
                    result[identity] = result[identity].model_copy(
                        update={"synonyms": tuple(values)}
                    )
        return result

    def relationships(
        self,
        seeds: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
        types: tuple[str, ...] | None = None,
    ) -> tuple[Link, ...]:
        return self._relationships(seeds, filters, context, limit, types)

    def _relationships(
        self,
        seeds: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
        types: tuple[str, ...] | None = None,
        *,
        db: Session | None = None,
    ) -> tuple[Link, ...]:
        """Expand only stored, reviewed depth-one edges; both endpoints must be visible."""
        if not seeds or not filters.entity_types or limit <= 0:
            return ()
        if types is not None and any(
            value not in ASSOCIATION_TYPES and not value.startswith("business_term:")
            for value in types
        ):
            raise RetrievalError(Code.INPUT)
        with self.sessions() if db is None else nullcontext(db) as db:
            actor = self.read_principal(db, context)
            visible = {
                kind: self.projection(kind, filters, actor).subquery()
                for kind in PUBLIC_ENTITY_TYPES
            }
            statements: list[Select] = []
            edges = [
                (
                    DataProductUseCase,
                    Entity.DATA_PRODUCT,
                    DataProductUseCase.data_product_id,
                    Entity.USE_CASE,
                    DataProductUseCase.use_case_id,
                    "data_product_use_case",
                ),
                (
                    DataProductBusinessTerm,
                    Entity.DATA_PRODUCT,
                    DataProductBusinessTerm.data_product_id,
                    Entity.BUSINESS_TERM,
                    DataProductBusinessTerm.business_term_id,
                    "data_product_business_term",
                ),
                (
                    UseCaseBusinessTerm,
                    Entity.USE_CASE,
                    UseCaseBusinessTerm.use_case_id,
                    Entity.BUSINESS_TERM,
                    UseCaseBusinessTerm.business_term_id,
                    "use_case_business_term",
                ),
                (
                    BusinessTermRelationship,
                    Entity.BUSINESS_TERM,
                    BusinessTermRelationship.subject_term_id,
                    Entity.BUSINESS_TERM,
                    BusinessTermRelationship.object_term_id,
                    "business_term",
                ),
            ]
            for model, left, left_id, right, right_id, category in edges:
                for source_kind, source_id, target_kind, target_id, direction in (
                    (left, left_id, right, right_id, "outgoing"),
                    (right, right_id, left, left_id, "incoming"),
                ):
                    seed_ids = [
                        identifier for kind, identifier in seeds if kind == source_kind
                    ]
                    if not seed_ids or target_kind not in filters.entity_types:
                        continue
                    source = self.projection(
                        source_kind,
                        filters.model_copy(
                            update={
                                "entity_types": PUBLIC_ENTITY_TYPES,
                                "statuses": None,
                                "entity_ids": None,
                            }
                        ),
                        actor,
                    ).subquery()
                    target = visible[target_kind].alias()
                    predicate = (
                        func.concat("business_term:", RelationshipType.key)
                        if category == "business_term"
                        else literal(category)
                    )
                    query = (
                        select(
                            literal(source_kind.value).label("source_type"),
                            source_id.label("source_id"),
                            literal(target_kind.value).label("target_type"),
                            target_id.label("target_id"),
                            predicate.label("category"),
                            literal(direction).label("direction"),
                        )
                        .select_from(model)
                        .join(source, source.c.id == source_id)
                        .join(target, target.c.id == target_id)
                        .where(source_id.in_(seed_ids))
                    )
                    if model in {DataProductBusinessTerm, BusinessTermRelationship}:
                        query = query.where(model.state == "published")
                    if model is BusinessTermRelationship:
                        query = query.join(
                            RelationshipType,
                            RelationshipType.id == model.relationship_type_id,
                        ).where(
                            RelationshipType.state == "active", source_id != target_id
                        )
                    if types is not None:
                        query = query.where(predicate.in_(types))
                    statements.append(query)
            if not statements:
                return ()
            edges_query = union_all(*statements).subquery()
            ranked = select(
                edges_query,
                func.row_number()
                .over(
                    partition_by=(edges_query.c.source_type, edges_query.c.source_id),
                    order_by=(
                        edges_query.c.category,
                        edges_query.c.target_type,
                        edges_query.c.target_id,
                        edges_query.c.direction,
                    ),
                )
                .label("position"),
            ).subquery()
            seed_ranks = {identity: rank for rank, identity in enumerate(seeds, 1)}
            query = (
                select(ranked)
                .where(ranked.c.position <= self.settings.relationship_per_seed_limit)
                .order_by(ranked.c.source_type, ranked.c.source_id, ranked.c.position)
                .limit(
                    min(limit, len(seeds) * self.settings.relationship_per_seed_limit)
                )
            )
            links: list[Link] = []
            for row in db.execute(self.bounded(query)):
                seed = Entity(row.source_type), int(row.source_id)
                target_identity = Entity(row.target_type), int(row.target_id)
                if target_identity == seed:
                    continue
                links.append(
                    Link(
                        target_identity,
                        RelationshipEvidence(
                            source_entity_type=seed[0],
                            source_entity_id=seed[1],
                            relationship_type=row.category,
                            direction=row.direction,
                            seed_rank=seed_ranks[seed],
                            weight=0.8
                            if str(row.category).startswith("business_term:")
                            else 1,
                        ),
                    )
                )
            return tuple(
                sorted(
                    links,
                    key=lambda link: (
                        link.evidence.seed_rank,
                        link.target,
                        link.evidence.relationship_type,
                        link.evidence.direction,
                    ),
                )
            )

    def finalize(
        self,
        identities: Sequence[Identity],
        seeds: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
        types: tuple[str, ...] | None = None,
    ) -> tuple[dict[Identity, LoadedEntity], tuple[Link, ...]]:
        # One final repeatable snapshot validates entity visibility and current edges together.
        with self.sessions() as db, db.begin():
            db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            entities = self._load(identities, filters, context, db=db)
            allowed_seeds = tuple(seed for seed in seeds if seed in entities)
            links = self._relationships(
                allowed_seeds, filters, context, limit, types, db=db
            )
            return entities, tuple(link for link in links if link.target in entities)

    async def call[T](self, function: Callable[[], T], code: Code) -> T:
        # Drain thread-owned sessions on cancellation; database statement deadlines bound work.
        from sqlalchemy.exc import DBAPIError, SQLAlchemyError

        try:
            return await offload(function)
        except DBAPIError as error:
            raise RetrievalError(
                code,
                transient=transient_database_error(error) or sqlstate(error) == "57014",
            ) from error
        except SQLAlchemyError as error:
            raise RetrievalError(code) from error

    def ready(self) -> bool:
        with self.sessions() as db:
            db.execute(self.bounded(select(DataProduct.id).limit(1)))
            db.execute(
                self.bounded(select(BusinessTerm.published_revision_id).limit(1))
            )
            db.execute(self.bounded(select(UseCase.id).limit(1)))
        return True
