from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.business_terms.models.term import BusinessTerm
from app.data_products.model import DataProduct
from app.glossaries.model import Glossary
from app.semantic_index.model import SemanticEntityType as Entity
from app.use_cases.model import UseCase

from .queue import SemanticIndexEnqueuer


class RelationshipInvalidation:
    def __init__(self, enqueuer: SemanticIndexEnqueuer):
        self.enqueuer = enqueuer

    def endpoints(
        self, db: Session, left: tuple[Entity, int], right: tuple[Entity, int]
    ) -> list[int]:
        """Invalidate both directly stored endpoints; never infer graph neighbours."""
        return [
            self.enqueuer.enqueue_relationship_changed(db, kind, identifier).id
            for kind, identifier in sorted({left, right})
        ]

    def glossary_terms(
        self, db: Session, glossary_id: int, *, after: int = 0, limit: int = 100
    ) -> tuple[int, int]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        identifiers = list(
            db.scalars(
                select(BusinessTerm.id)
                .where(
                    BusinessTerm.glossary_id == glossary_id,
                    BusinessTerm.id > after,
                )
                .order_by(BusinessTerm.id)
                .limit(limit)
            )
        )
        for identifier in identifiers:
            self.enqueuer.enqueue_relationship_changed(
                db, Entity.BUSINESS_TERM, identifier
            )
        return len(identifiers), identifiers[-1] if identifiers else after

    def domain_entities(
        self,
        db: Session,
        domain_id: int,
        entity_type: Entity,
        *,
        after: int = 0,
        limit: int = 100,
    ) -> tuple[int, int]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        model = {
            Entity.DATA_PRODUCT: DataProduct,
            Entity.USE_CASE: UseCase,
            Entity.BUSINESS_TERM: BusinessTerm,
        }[entity_type]
        statement = select(model.id).where(model.id > after)
        if entity_type == Entity.BUSINESS_TERM:
            statement = statement.join(
                Glossary, BusinessTerm.glossary_id == Glossary.id
            ).where(Glossary.domain_id == domain_id)
        else:
            statement = statement.where(
                or_(DataProduct.domain_id == domain_id)
                if model is DataProduct
                else UseCase.domain_id == domain_id
            )
        identifiers = list(db.scalars(statement.order_by(model.id).limit(limit)))
        for identifier in identifiers:
            self.enqueuer.enqueue_relationship_changed(db, entity_type, identifier)
        return len(identifiers), identifiers[-1] if identifiers else after
