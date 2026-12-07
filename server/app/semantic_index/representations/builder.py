from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from pydantic import JsonValue
from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session, aliased

from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.data_issues.model import DataIssue
from app.data_products.model import (
    DataProduct,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.semantic_index.indexing.errors import IndexingCode, IndexingError
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.use_cases.model import UseCase, UseCaseBusinessTerm

from .data_issue import build_context_text, build_core_text, load_source
from .text import FORMAT_VERSION, content_hash, digest, normalize, plain

ENTITY_MODELS = {
    Entity.DATA_PRODUCT: DataProduct,
    Entity.BUSINESS_TERM: BusinessTerm,
    Entity.USE_CASE: UseCase,
    Entity.DATA_ISSUE: DataIssue,
}


@dataclass(frozen=True)
class Representation:
    entity_type: Entity
    entity_id: int
    embedding_type: Kind
    text: str
    content_hash: str
    source_updated_at: datetime
    payload: dict[str, JsonValue]


@dataclass(frozen=True)
class Snapshot:
    representations: tuple[Representation, ...]
    version: str


class SemanticRepresentationBuilder(Protocol):
    def build(
        self,
        db: Session,
        entity_type: Entity,
        entity_id: int,
        requested_types: set[Kind],
        *,
        lock: bool = False,
    ) -> Snapshot: ...


class MarketplaceRepresentationBuilder:
    """Read only public, published metadata; never follow ownership or DUC relations."""

    def __init__(self, settings: WorkerSettings):
        self.settings = settings

    def build(
        self,
        db: Session,
        entity_type: Entity,
        entity_id: int,
        requested_types: set[Kind],
        *,
        lock: bool = False,
    ) -> Snapshot:
        if (
            entity_type not in ENTITY_MODELS
            or not requested_types
            or not requested_types <= set(Kind)
        ):
            raise IndexingError(IndexingCode.REPRESENTATION)
        model = ENTITY_MODELS[entity_type]
        statement = select(model).where(model.id == entity_id)
        entity = db.scalar(statement.with_for_update(of=model) if lock else statement)
        if entity is None:
            return Snapshot((), digest(["absent", entity_type, entity_id]))
        if isinstance(entity, DataIssue):
            return self._build_issue(db, entity, requested_types)
        stamps = [entity.updated_at]
        source_keys: list[object] = [entity_type, entity.id]

        def rows(query: Select):
            # Lock the same bounded source ranges during final freshness validation.
            return db.execute(query.with_for_update() if lock else query).all()

        def related(query: Select, label: str) -> list[str]:
            result: list[str] = []
            for row in rows(query.limit(self.settings.context_max_related_entities)):
                name, updated_at, identifier = row
                source_keys.append([label, identifier, str(updated_at), name])
                stamps.append(updated_at)
                result.append(f"{label}: {plain(name)}")
            return result

        glossary: Glossary | None = None
        if isinstance(entity, BusinessTerm):
            glossary = db.scalar(
                select(Glossary)
                .where(Glossary.id == entity.glossary_id)
                .with_for_update()
                if lock
                else select(Glossary).where(Glossary.id == entity.glossary_id)
            )
            if (
                entity.is_imported
                or entity.archived
                or not entity.published_revision_id
                or glossary is None
                or glossary.status != "public"
            ):
                return Snapshot((), digest(["excluded", entity_type, entity_id]))
            revision = db.get(BusinessTermRevision, entity.published_revision_id)
            if revision is None:
                raise IndexingError(IndexingCode.REPRESENTATION)
            name, definition = revision.name, revision.definition
            domain_id = glossary.domain_id
            status = "published"
            stamps.extend([glossary.updated_at, revision.updated_at])
            core = [f"Business term: {plain(name)}"]
            if plain(definition):
                core.append(f"Definition: {plain(definition)}")
            properties = rows(
                select(
                    BusinessTermRevisionProperty.name,
                    BusinessTermRevisionProperty.value,
                    BusinessTermRevisionProperty.updated_at,
                )
                .where(
                    BusinessTermRevisionProperty.revision_id == revision.id,
                    BusinessTermRevisionProperty.name.in_(
                        ("synonym", "synonyms", "abbreviation", "abbreviations")
                    ),
                )
                .order_by(
                    BusinessTermRevisionProperty.name,
                    BusinessTermRevisionProperty.ordinal,
                )
                .limit(100)
            )
            for key, value, stamp in properties:
                if plain(value):
                    core.append(f"{key.capitalize()}: {plain(value)}")
                    stamps.append(stamp)
        elif isinstance(entity, DataProduct):
            if entity.status != "published":
                return Snapshot((), digest(["excluded", entity_type, entity_id]))
            name, domain_id, status = entity.name, entity.domain_id, entity.status
            core = [f"Data product: {plain(name)}"]
            if plain(entity.definition):
                core.append(f"Description: {plain(entity.definition)}")
        elif isinstance(entity, UseCase):
            if entity.status != "active":
                return Snapshot((), digest(["excluded", entity_type, entity_id]))
            name, domain_id, status = entity.name, entity.domain_id, entity.status
            core = [f"Use case: {plain(name)}"]
            core.extend(
                f"{label}: {plain(value)}"
                for label, value in (
                    ("Description", entity.description),
                    ("Business objective", entity.business_objective),
                )
                if plain(value)
            )
        else:
            raise IndexingError(IndexingCode.REPRESENTATION)
        if not plain(name):
            raise IndexingError(IndexingCode.REPRESENTATION)
        context = [core[0]]
        if Kind.CONTEXT in requested_types:
            domain = rows(
                select(Domain.name, Domain.updated_at, Domain.id).where(
                    Domain.id == domain_id
                )
            )
            for domain_name, stamp, identifier in domain:
                context.append(f"Domain: {plain(domain_name)}")
                stamps.append(stamp)
                source_keys.append(["domain", identifier, domain_name, str(stamp)])
            if glossary is not None:
                context.append(f"Glossary: {plain(glossary.name)}")
            term = aliased(BusinessTerm)
            revision_alias = aliased(BusinessTermRevision)
            # Shared embeddings must not contain private terms, including related context.
            public_terms = (
                select(revision_alias.name, term.updated_at, term.id)
                .join(
                    term,
                    term.published_revision_id == revision_alias.id,
                )
                .join(Glossary, Glossary.id == term.glossary_id)
                .where(
                    term.referenced_business_concept_id.is_(None),
                    term.archived.is_(False),
                    Glossary.status == "public",
                )
            )
            if isinstance(entity, DataProduct):
                context += related(
                    public_terms.join(
                        DataProductBusinessTerm,
                        DataProductBusinessTerm.business_term_id == term.id,
                    )
                    .where(
                        DataProductBusinessTerm.data_product_id == entity_id,
                        DataProductBusinessTerm.state == "published",
                    )
                    .order_by(revision_alias.name, term.id),
                    "Business term",
                )
                context += related(
                    select(UseCase.name, UseCase.updated_at, UseCase.id)
                    .join(
                        DataProductUseCase,
                        DataProductUseCase.use_case_id == UseCase.id,
                    )
                    .where(
                        DataProductUseCase.data_product_id == entity_id,
                        UseCase.status == "active",
                    )
                    .order_by(UseCase.name, UseCase.id),
                    "Use case",
                )
            elif isinstance(entity, UseCase):
                context += related(
                    public_terms.join(
                        UseCaseBusinessTerm,
                        UseCaseBusinessTerm.business_term_id == term.id,
                    )
                    .where(UseCaseBusinessTerm.use_case_id == entity_id)
                    .order_by(revision_alias.name, term.id),
                    "Business term",
                )
                context += related(
                    select(DataProduct.name, DataProduct.updated_at, DataProduct.id)
                    .join(
                        DataProductUseCase,
                        DataProductUseCase.data_product_id == DataProduct.id,
                    )
                    .where(
                        DataProductUseCase.use_case_id == entity_id,
                        DataProduct.status == "published",
                    )
                    .order_by(DataProduct.name, DataProduct.id),
                    "Data product",
                )
            else:
                context += related(
                    select(DataProduct.name, DataProduct.updated_at, DataProduct.id)
                    .join(
                        DataProductBusinessTerm,
                        DataProductBusinessTerm.data_product_id == DataProduct.id,
                    )
                    .where(
                        DataProductBusinessTerm.business_term_id == entity_id,
                        DataProductBusinessTerm.state == "published",
                        DataProduct.status == "published",
                    )
                    .order_by(DataProduct.name, DataProduct.id),
                    "Data product",
                )
                context += related(
                    select(UseCase.name, UseCase.updated_at, UseCase.id)
                    .join(
                        UseCaseBusinessTerm,
                        UseCaseBusinessTerm.use_case_id == UseCase.id,
                    )
                    .where(
                        UseCaseBusinessTerm.business_term_id == entity_id,
                        UseCase.status == "active",
                    )
                    .order_by(UseCase.name, UseCase.id),
                    "Use case",
                )
                context += related(
                    # EXISTS keeps one row per Term without DISTINCT, which cannot be row-locked.
                    public_terms.where(
                        select(BusinessTermRelationship.id)
                        .join(
                            RelationshipType,
                            RelationshipType.id
                            == BusinessTermRelationship.relationship_type_id,
                        )
                        .where(
                            or_(
                                (BusinessTermRelationship.subject_term_id == entity_id)
                                & (BusinessTermRelationship.object_term_id == term.id),
                                (BusinessTermRelationship.object_term_id == entity_id)
                                & (BusinessTermRelationship.subject_term_id == term.id),
                            ),
                            BusinessTermRelationship.state == "published",
                            RelationshipType.state == "active",
                        )
                        .exists()
                    ).order_by(revision_alias.name, term.id),
                    "Related business term",
                )
        payload: dict[str, JsonValue] = {"domain_id": domain_id, "status": status}
        built: list[Representation] = []
        for kind in sorted(requested_types):
            lines = (
                core
                if kind == Kind.CORE
                else context[: 2 + self.settings.context_max_related_entities]
            )
            text = normalize(
                "\n".join(lines), self.settings.representation_max_characters
            )
            built.append(
                Representation(
                    entity_type,
                    entity_id,
                    kind,
                    text,
                    content_hash(
                        entity_type,
                        kind,
                        text,
                        maximum=self.settings.representation_max_characters,
                        related_limit=self.settings.context_max_related_entities,
                        metadata=payload,
                    ),
                    max(stamps).replace(tzinfo=UTC),
                    dict(payload),
                )
            )
        return Snapshot(
            tuple(built),
            digest(
                [
                    FORMAT_VERSION,
                    source_keys,
                    [str(stamp) for stamp in stamps],
                    [
                        (item.embedding_type, item.content_hash, item.payload)
                        for item in built
                    ],
                ]
            ),
        )

    def _build_issue(
        self, db: Session, issue: DataIssue, requested_types: set[Kind]
    ) -> Snapshot:
        """Index every lifecycle stage, including Closed issues whose Resolution may be reused."""
        source, stamps = load_source(db, issue)
        # Only scalar filter metadata is stored beside the vector; narrative stays in PostgreSQL.
        payload: dict[str, JsonValue] = {
            "domain_id": issue.data_domain_id,
            "status": issue.status,
        }
        built: list[Representation] = []
        for kind in sorted(requested_types):
            text = normalize(
                build_core_text(source)
                if kind == Kind.CORE
                else build_context_text(source),
                self.settings.representation_max_characters,
            )
            built.append(
                Representation(
                    Entity.DATA_ISSUE,
                    issue.id,
                    kind,
                    text,
                    content_hash(
                        Entity.DATA_ISSUE,
                        kind,
                        text,
                        maximum=self.settings.representation_max_characters,
                        related_limit=self.settings.context_max_related_entities,
                        metadata=payload,
                    ),
                    max(stamps).replace(tzinfo=UTC),
                    dict(payload),
                )
            )
        return Snapshot(
            tuple(built),
            digest(
                [
                    FORMAT_VERSION,
                    [Entity.DATA_ISSUE, issue.id],
                    [str(stamp) for stamp in stamps],
                    [
                        (item.embedding_type, item.content_hash, item.payload)
                        for item in built
                    ],
                ]
            ),
        )
