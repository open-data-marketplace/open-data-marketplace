from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.orm import Session

from app.activity.model import MarketplaceActivity
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.classifications.definitions import ClassificationTargetType
from app.classifications.repository import delete_for_targets
from app.core.database.locks import lock_transaction
from app.data_products.membership import lock_membership_assets
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.semantic_index.indexing import catalogue
from app.tags.assignment_repository import delete_for_entities
from app.taxonomy.model import TaxonomySourceMapping
from app.use_cases.model import UseCase, UseCaseBusinessTerm


def lock_domain_hierarchy(db: Session) -> dict[int, Domain]:
    # Fence inserts before the fresh hierarchy read so waiting moves also see newly created children.
    lock_transaction(db.connection(), "marketplace:data-domain-hierarchy")
    # Refresh cached parents in one consistent row order after the preceding edit commits.
    domains = db.scalars(
        select(Domain)
        .order_by(Domain.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {domain.id: domain for domain in domains}


def delete_domain_contents(domain_id: int, db: Session) -> None:
    # Lock the hierarchy before resolving descendants, including legacy cycles.
    hierarchy = lock_domain_hierarchy(db)
    domain_ids = {domain_id}
    pending = {domain_id}
    while pending:
        pending = {
            identifier
            for identifier, domain in hierarchy.items()
            if domain.parent_domain_id in pending and identifier not in domain_ids
        }
        domain_ids.update(pending)

    glossary_ids = list(
        db.scalars(select(Glossary.id).where(Glossary.domain_id.in_(domain_ids)))
    )
    term_ids = list(
        db.scalars(
            select(BusinessTerm.id).where(BusinessTerm.glossary_id.in_(glossary_ids))
        )
    )
    revision_ids = list(
        db.scalars(
            select(BusinessTermRevision.id).where(
                BusinessTermRevision.business_term_id.in_(term_ids)
            )
        )
    )
    type_ids = list(
        db.scalars(
            select(RelationshipType.id).where(
                RelationshipType.glossary_id.in_(glossary_ids)
            )
        )
    )
    products = db.execute(
        select(DataProduct.id, DataProduct.family_id)
        .where(DataProduct.domain_id.in_(domain_ids))
        .order_by(DataProduct.id)
        .with_for_update()
    ).all()
    product_ids = [product.id for product in products]
    lock_membership_assets(
        db, family_ids=sorted({product.family_id for product in products})
    )
    use_case_ids = list(
        db.scalars(select(UseCase.id).where(UseCase.domain_id.in_(domain_ids)))
    )

    # Domain deletion physically removes catalogue identities; serialize Tag cleanup with assignment.
    for entity_type, identities in (
        ("business_term", term_ids),
        ("glossary", glossary_ids),
        ("use_case", use_case_ids),
        ("data_product", product_ids),
    ):
        delete_for_entities(db, entity_type, identities)

    # Product designations are polymorphic too; failed domain deletion rolls this cleanup back.
    delete_for_targets(db, ClassificationTargetType.DATA_PRODUCT, product_ids)
    catalogue.domain_changed(db, domain_ids, deleted=True)

    db.execute(
        delete(MarketplaceActivity).where(
            or_(
                *(
                    and_(
                        MarketplaceActivity.entity_type == entity_type,
                        MarketplaceActivity.entity_id.in_(identifiers),
                    )
                    for entity_type, identifiers in (
                        ("domain", domain_ids),
                        ("glossary", glossary_ids),
                        ("business_term", term_ids),
                        ("data_product", product_ids),
                        ("use_case", use_case_ids),
                    )
                )
            )
        )
    )
    db.execute(
        delete(TaxonomySourceMapping).where(
            or_(
                TaxonomySourceMapping.glossary_id.in_(glossary_ids),
                TaxonomySourceMapping.term_id.in_(term_ids),
                TaxonomySourceMapping.relationship_type_id.in_(type_ids),
            )
        )
    )
    db.execute(
        delete(BusinessTermRelationship).where(
            or_(
                BusinessTermRelationship.subject_term_id.in_(term_ids),
                BusinessTermRelationship.object_term_id.in_(term_ids),
            )
        )
    )
    db.execute(
        delete(UseCaseBusinessTerm).where(
            or_(
                UseCaseBusinessTerm.use_case_id.in_(use_case_ids),
                UseCaseBusinessTerm.business_term_id.in_(term_ids),
            )
        )
    )
    db.execute(
        delete(DataProductBusinessTerm).where(
            DataProductBusinessTerm.business_term_id.in_(term_ids)
        )
    )
    # Release live claims explicitly; deleting immutable published entries still fails atomically.
    db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id.in_(product_ids)
        )
    )
    db.execute(delete(DataProduct).where(DataProduct.id.in_(product_ids)))
    db.execute(delete(UseCase).where(UseCase.id.in_(use_case_ids)))
    db.execute(
        update(BusinessTerm)
        .where(BusinessTerm.id.in_(term_ids))
        .values(published_revision_id=None, working_revision_id=None)
    )
    # Domain deletion is the explicit exception to immutable revision history.
    # Bulk operations also break revision cycles without invoking edit guards.
    db.execute(
        update(BusinessTermRevision)
        .where(BusinessTermRevision.id.in_(revision_ids))
        .values(parent_revision_id=None)
    )
    db.execute(
        delete(BusinessTermRevisionProperty).where(
            BusinessTermRevisionProperty.revision_id.in_(revision_ids)
        )
    )
    db.execute(
        delete(BusinessTermRevision).where(BusinessTermRevision.id.in_(revision_ids))
    )
    db.execute(delete(BusinessTerm).where(BusinessTerm.id.in_(term_ids)))
    db.execute(delete(RelationshipType).where(RelationshipType.id.in_(type_ids)))
    db.execute(
        update(Glossary)
        .where(Glossary.glossary_parent_id.in_(glossary_ids))
        .values(glossary_parent_id=None)
    )
    db.execute(delete(Glossary).where(Glossary.id.in_(glossary_ids)))
    db.execute(
        update(Domain).where(Domain.id.in_(domain_ids)).values(parent_domain_id=None)
    )
    db.execute(delete(Domain).where(Domain.id.in_(domain_ids - {domain_id})))
