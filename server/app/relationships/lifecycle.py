"""Relationship changes that ride along with a term's working revision.

Kept free of service imports so the term service can call it during publication
and discard without a circular dependency. A relationship edit is only ever a
*proposal* in the subject's working revision; it becomes visible to readers in
the same transaction that publishes that exact revision.
"""

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.authorization.contribution_catalogue import ContributionAction
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.data_products.contributions import require_product_contribution
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.data_products.term_membership import require_term_domain
from app.relationships import repository
from app.relationships.models.relationship import BusinessTermRelationship
from app.users.model import User


def require_content_only_publication(db: Session, term: BusinessTerm) -> None:
    # A content-only application grant cannot activate or retire relationship and Product-link proposals.
    for model, column in (
        (BusinessTermRelationship, BusinessTermRelationship.subject_term_id),
        (DataProductBusinessTerm, DataProductBusinessTerm.business_term_id),
    ):
        pending = db.scalar(
            select(model.id)
            .where(
                column == term.id,
                or_(model.state == "draft", model.pending_retirement.is_(True)),
            )
            .limit(1)
        )
        if pending is not None:
            raise HTTPException(
                409,
                "Draft has pending relationship or Product-link changes; publish it through the human workflow",
            )


def require_product_link_contributions(
    db: Session, term: BusinessTerm, actor: User
) -> None:
    # A Term revision may activate or retire Product context; check before either revision or links are changed.
    products = list(
        db.scalars(
            select(DataProduct)
            .join(DataProductBusinessTerm)
            .where(
                DataProductBusinessTerm.business_term_id == term.id,
                DataProductBusinessTerm.state.in_(("draft", "published")),
                or_(
                    DataProductBusinessTerm.state == "draft",
                    DataProductBusinessTerm.pending_retirement.is_(True),
                ),
            )
            .order_by(DataProduct.id)
            .with_for_update(of=DataProduct)
        )
    )
    if products:
        # The caller has already checked Term governance; do not grant additional Product management authority.
        require_product_contribution(
            db,
            actor,
            ContributionAction.RELATIONSHIPS,
            [product.domain_id for product in products],
        )


def publish_changes(
    db: Session, term: BusinessTerm, revision: BusinessTermRevision, actor_id: int
) -> None:
    for relationship in repository.subject_relationships(
        db, term.id, ("draft", "published")
    ):
        if relationship.state == "draft":
            target = db.get(BusinessTerm, relationship.object_term_id)
            relationship_type = repository.get_type(
                db, relationship.relationship_type_id
            )
            if target is None or target.archived:
                raise HTTPException(
                    status_code=409,
                    detail="A relationship targets an archived business term; "
                    "remove it before publishing",
                )
            if relationship_type is None or relationship_type.state != "active":
                raise HTTPException(
                    status_code=409,
                    detail="A relationship uses a retired type; "
                    "remove it before publishing",
                )
            relationship.state = "published"
            relationship.introduced_revision_id = revision.id
        elif relationship.pending_retirement:
            relationship.state = "retired"
            relationship.pending_retirement = False
            relationship.retired_revision_id = revision.id
        else:
            continue
        relationship.updated_by_id = actor_id
        relationship.updater_application_id = None
        relationship.row_version += 1
    for link in db.scalars(
        select(DataProductBusinessTerm)
        .where(
            DataProductBusinessTerm.business_term_id == term.id,
            DataProductBusinessTerm.state.in_(("draft", "published")),
        )
        .order_by(DataProductBusinessTerm.id)
    ):
        if link.state == "draft":
            # A domain change after proposal cannot publish a cross-domain Product link.
            require_term_domain(db, term, link.data_product_id)
            link.state = "published"
            link.introduced_revision_id = revision.id
            link.retired_revision_id = None
        elif link.pending_retirement:
            link.state = "retired"
            link.pending_retirement = False
            link.retired_revision_id = revision.id
        else:
            continue
        link.updated_by_user_id = actor_id
        link.row_version += 1
    db.flush()


def discard_changes(db: Session, term_id: int, actor_id: int) -> None:
    relationships = repository.subject_relationships(
        db, term_id, ("draft", "published")
    )
    # Release replacement reservations before restoring the original published connections.
    for relationship in relationships:
        if relationship.state == "draft":
            db.delete(relationship)
    db.flush()
    for relationship in relationships:
        if relationship.state == "published" and relationship.pending_retirement:
            relationship.pending_retirement = False
            relationship.updated_by_id = actor_id
            relationship.updater_application_id = None
            relationship.row_version += 1
    for link in db.scalars(
        select(DataProductBusinessTerm)
        .where(
            DataProductBusinessTerm.business_term_id == term_id,
            DataProductBusinessTerm.state.in_(("draft", "published")),
        )
        .order_by(DataProductBusinessTerm.id)
    ):
        if link.state == "draft":
            if link.retired_revision_id is not None:
                link.state = "retired"
                link.updated_by_user_id = actor_id
                link.row_version += 1
            else:
                db.delete(link)
        elif link.pending_retirement:
            link.pending_retirement = False
            link.updated_by_user_id = actor_id
            link.row_version += 1
    db.flush()
