"""Commit catalogue changes and their semantic refresh requests together."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from sqlalchemy import Select, select
from sqlalchemy.orm import InstrumentedAttribute, Session, SessionTransaction

from app.business_terms.models.term import BusinessTerm
from app.data_products.model import (
    DataProduct,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.semantic_index import repository
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.model import SemanticIndexJob
from app.semantic_index.model import SemanticIndexJobReason as Reason
from app.use_cases.model import UseCase, UseCaseBusinessTerm

from .settings import worker_settings

Identity = tuple[Entity, int]
PAGE_SIZE = 200


@dataclass
class PendingChanges:
    # Coalesce repeated service calls only within their current transaction or savepoint.
    transaction: SessionTransaction | None
    jobs: dict[Identity, SemanticIndexJob] = field(default_factory=dict)


def _ids(
    db: Session, statement: Select, column: InstrumentedAttribute[int]
) -> Iterator[int]:
    # Finish each bounded read before queue inserts reuse the same PostgreSQL connection.
    after = 0
    while rows := list(
        db.scalars(
            statement.where(column > after).distinct().order_by(column).limit(PAGE_SIZE)
        )
    ):
        yield from rows
        after = rows[-1]


def _related(db: Session, kind: Entity, identifier: int) -> Iterator[Identity]:
    # Only stored direct associations contribute context; lifecycle filtering happens when rebuilding.
    if kind == Entity.BUSINESS_TERM:
        queries = (
            (
                Entity.DATA_PRODUCT,
                select(DataProductBusinessTerm.data_product_id).where(
                    DataProductBusinessTerm.business_term_id == identifier
                ),
                DataProductBusinessTerm.data_product_id,
            ),
            (
                Entity.USE_CASE,
                select(UseCaseBusinessTerm.use_case_id).where(
                    UseCaseBusinessTerm.business_term_id == identifier
                ),
                UseCaseBusinessTerm.use_case_id,
            ),
            (
                Entity.BUSINESS_TERM,
                select(BusinessTermRelationship.object_term_id).where(
                    BusinessTermRelationship.subject_term_id == identifier
                ),
                BusinessTermRelationship.object_term_id,
            ),
            (
                Entity.BUSINESS_TERM,
                select(BusinessTermRelationship.subject_term_id).where(
                    BusinessTermRelationship.object_term_id == identifier
                ),
                BusinessTermRelationship.subject_term_id,
            ),
        )
    elif kind == Entity.DATA_PRODUCT:
        queries = (
            (
                Entity.BUSINESS_TERM,
                select(DataProductBusinessTerm.business_term_id).where(
                    DataProductBusinessTerm.data_product_id == identifier
                ),
                DataProductBusinessTerm.business_term_id,
            ),
            (
                Entity.USE_CASE,
                select(DataProductUseCase.use_case_id).where(
                    DataProductUseCase.data_product_id == identifier
                ),
                DataProductUseCase.use_case_id,
            ),
        )
    elif kind == Entity.DATA_ISSUE:
        # Issue documents carry their own context; changes never ripple into catalogue neighbours.
        queries = ()
    else:
        queries = (
            (
                Entity.BUSINESS_TERM,
                select(UseCaseBusinessTerm.business_term_id).where(
                    UseCaseBusinessTerm.use_case_id == identifier
                ),
                UseCaseBusinessTerm.business_term_id,
            ),
            (
                Entity.DATA_PRODUCT,
                select(DataProductUseCase.data_product_id).where(
                    DataProductUseCase.use_case_id == identifier
                ),
                DataProductUseCase.data_product_id,
            ),
        )
    for related_kind, statement, column in queries:
        yield from (
            (related_kind, related_id) for related_id in _ids(db, statement, column)
        )


def entities_changed(
    db: Session, identities: Iterable[Identity], *, deleted: bool = False
) -> None:
    """Queue current representations and directly affected context before the caller commits."""
    settings = worker_settings()
    if not settings.indexing_enabled:
        return
    db.flush()
    roots = set(identities)
    affected = roots | {
        neighbour
        for kind, identifier in roots
        for neighbour in _related(db, kind, identifier)
    }
    transaction = db.get_nested_transaction() or db.get_transaction()
    pending = db.info.get("semantic_catalogue_changes")
    if (
        not isinstance(pending, PendingChanges)
        or pending.transaction is not transaction
    ):
        pending = PendingChanges(transaction)
        db.info["semantic_catalogue_changes"] = pending
    for kind, identifier in sorted(affected):
        reason = (
            Reason.DELETE_ENTITY
            if deleted and (kind, identifier) in roots
            else Reason.ENTITY_UPDATED
        )
        existing = pending.jobs.get((kind, identifier))
        if existing is not None:
            # A real deletion wins within this transaction; privacy changes always rebuild current state.
            if reason == Reason.DELETE_ENTITY:
                existing.reason = reason
            continue
        # Insert-only outbox writes avoid locking neighbouring catalogue rows in opposite orders.
        # Separate committed changes retain separate jobs; worker fencing and hashes make retries idempotent.
        pending.jobs[(kind, identifier)] = repository.create_job(
            db,
            entity_type=kind,
            entity_id=identifier,
            requested_embedding_types=tuple(Kind),
            reason=reason,
            max_attempts=settings.worker_max_attempts,
        )


def glossary_changed(db: Session, glossary_id: int) -> None:
    # Renames, moves and privacy changes affect every term and its directly linked public context.
    if not worker_settings().indexing_enabled:
        return
    entities_changed(
        db,
        (
            (Entity.BUSINESS_TERM, identifier)
            for identifier in _ids(
                db,
                select(BusinessTerm.id).where(BusinessTerm.glossary_id == glossary_id),
                BusinessTerm.id,
            )
        ),
    )


def domain_changed(
    db: Session, domain_ids: Iterable[int], *, deleted: bool = False
) -> None:
    # Capture identities and external neighbours before domain deletion removes their associations.
    if not worker_settings().indexing_enabled:
        return
    identifiers = list(domain_ids)
    roots: set[Identity] = set()
    for kind, model in ((Entity.DATA_PRODUCT, DataProduct), (Entity.USE_CASE, UseCase)):
        roots.update(
            (kind, identifier)
            for identifier in _ids(
                db, select(model.id).where(model.domain_id.in_(identifiers)), model.id
            )
        )
    roots.update(
        (Entity.BUSINESS_TERM, identifier)
        for identifier in _ids(
            db,
            select(BusinessTerm.id)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(Glossary.domain_id.in_(identifiers)),
            BusinessTerm.id,
        )
    )
    entities_changed(db, roots, deleted=deleted)


def relationship_type_changed(db: Session, type_id: int) -> None:
    # Retiring or restoring a predicate changes the eligible context of both assertion endpoints.
    if not worker_settings().indexing_enabled:
        return
    endpoints = set()
    for column in (
        BusinessTermRelationship.subject_term_id,
        BusinessTermRelationship.object_term_id,
    ):
        endpoints.update(
            _ids(
                db,
                select(column).where(
                    BusinessTermRelationship.relationship_type_id == type_id
                ),
                column,
            )
        )
    entities_changed(
        db, ((Entity.BUSINESS_TERM, identifier) for identifier in endpoints)
    )
