"""Read-only origin context for the shared Business concept detail experience."""

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    AuthoritativeConcept,
    BusinessOriginOwner,
    BusinessTermOverview,
    BusinessTermReference,
    BusinessTermResponse,
    BusinessTermUsage,
    ReferenceCollectionContext,
    SourceCollection,
)
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships import repository as relationships
from app.relationships.models.relationship import BusinessTermRelationship
from app.use_cases.model import UseCaseBusinessTerm
from app.users.model import User


def enrich_detail(
    db: Session,
    term: BusinessTerm,
    response: BusinessTermResponse,
    actor: User | None,
) -> BusinessTermResponse:
    # Keep native Terms and virtual references on the same authorized detail contract.
    if term.is_imported:
        return enrich_reference(db, term, response)
    if term.kind != "business_term":
        return response
    return enrich_native(db, term, response, actor)


def enrich_native(
    db: Session,
    term: BusinessTerm,
    response: BusinessTermResponse,
    actor: User | None,
) -> BusinessTermResponse:
    # Governance context is loaded together without asking the client for each displayed fact.
    context = db.execute(
        select(
            Glossary.id.label("collection_id"),
            Glossary.name.label("collection_name"),
            Domain.id.label("domain_id"),
            Domain.name.label("domain_name"),
            User.id.label("owner_id"),
            User.firstname,
            User.lastname,
            User.username,
        )
        .select_from(Glossary)
        .join(Domain, Domain.id == Glossary.domain_id)
        .join(User, User.id == term.business_term_owner_id)
        .where(Glossary.id == term.glossary_id)
    ).one()
    edge = BusinessTermRelationship
    subject, neighbour = relationships.Subject, relationships.Object
    outgoing = edge.subject_term_id == term.id
    # Both directions count distinct readable neighbours; drafts and archived meaning stay out.
    neighbours = (
        select(
            case((outgoing, neighbour.id), else_=subject.id).label("id"),
            case((outgoing, neighbour.name), else_=subject.name).label("name"),
            case((outgoing, neighbour.glossary_id), else_=subject.glossary_id).label(
                "glossary_id"
            ),
            case((outgoing, neighbour.kind), else_=subject.kind).label("kind"),
        )
        .select_from(edge)
        .join(subject, subject.id == edge.subject_term_id)
        .join(neighbour, neighbour.id == edge.object_term_id)
        .join(
            relationships.SubjectGlossary,
            relationships.SubjectGlossary.id == subject.glossary_id,
        )
        .join(
            relationships.ObjectGlossary,
            relationships.ObjectGlossary.id == neighbour.glossary_id,
        )
        .where(
            or_(outgoing, edge.object_term_id == term.id),
            relationships.published_visible(actor),
        )
        .distinct()
        .cte("term_neighbours")
    )
    product_count = (
        select(func.count(func.distinct(DataProductBusinessTerm.data_product_id)))
        .join(DataProduct, DataProduct.id == DataProductBusinessTerm.data_product_id)
        .where(
            DataProductBusinessTerm.business_term_id == term.id,
            DataProductBusinessTerm.state == "published",
            DataProduct.status == "published",
        )
        .scalar_subquery()
    )
    use_case_count = (
        select(func.count(UseCaseBusinessTerm.id))
        .where(UseCaseBusinessTerm.business_term_id == term.id)
        .scalar_subquery()
    )
    counts = db.execute(
        select(
            func.count().filter(neighbours.c.kind == "business_term").label("related"),
            func.count()
            .filter(neighbours.c.kind == "business_object")
            .label("objects"),
            func.count()
            .filter(neighbours.c.kind == "business_attribute")
            .label("attributes"),
            product_count.label("products"),
            use_case_count.label("use_cases"),
        )
    ).one()
    # Preview only four semantic neighbours; the existing Relationships page holds the full set.
    related = db.execute(
        select(neighbours.c.id, neighbours.c.name, neighbours.c.glossary_id)
        .where(neighbours.c.kind == "business_term")
        .order_by(func.lower(neighbours.c.name), neighbours.c.id)
        .limit(4)
    ).mappings()
    return response.model_copy(
        update={
            "overview": BusinessTermOverview(
                collection=SourceCollection(
                    id=context.collection_id, name=context.collection_name
                ),
                data_domain=SourceCollection(
                    id=context.domain_id, name=context.domain_name
                ),
                owner=BusinessOriginOwner(
                    id=context.owner_id,
                    display_name=_display_name(
                        context.firstname, context.lastname, context.username
                    ),
                ),
                related_terms=[
                    BusinessTermReference.model_validate(row) for row in related
                ],
                related_term_count=counts.related,
                usage=BusinessTermUsage(
                    business_object_count=counts.objects,
                    business_attribute_count=counts.attributes,
                    data_product_count=counts.products if not term.archived else 0,
                    use_case_count=counts.use_cases if not term.archived else 0,
                ),
            )
        }
    )


def enrich_reference(
    db: Session, term: BusinessTerm, response: BusinessTermResponse
) -> BusinessTermResponse:
    # Call only after both local and authoritative readability have been checked.
    if not term.is_imported:
        return response
    source = term.effective_concept
    if source.is_imported:
        raise HTTPException(
            409, "Virtual references must point directly to an original"
        )
    contexts = {}
    for glossary, domain, owner in db.execute(
        select(Glossary, Domain, User)
        .join(Domain, Domain.id == Glossary.domain_id)
        .join(User, User.id == Glossary.glossary_owner_id)
        .where(Glossary.id.in_({term.glossary_id, source.glossary_id}))
    ):
        contexts[glossary.id] = ReferenceCollectionContext(
            collection=SourceCollection(id=glossary.id, name=glossary.name),
            data_domain=SourceCollection(id=domain.id, name=domain.name),
            collection_owner=_owner(owner),
        )
    owner = db.get(User, source.business_term_owner_id)
    if owner is None or len(contexts) != 2 or response.original_definition is None:
        raise HTTPException(409, "Business reference origin context is incomplete")
    original = contexts[source.glossary_id]
    return response.model_copy(
        update={
            "authoritative_concept": AuthoritativeConcept(
                id=source.id,
                name=response.name,
                definition=response.original_definition,
                collection=original.collection,
                data_domain=original.data_domain,
                owner=_owner(owner),
                status=response.status,
                published_version=response.version
                if response.published_revision_id is not None
                else None,
            ),
            "local_context": contexts[term.glossary_id],
        }
    )


def _owner(user: User) -> BusinessOriginOwner:
    # Display only public identity fields, never credentials or contact details.
    return BusinessOriginOwner(
        id=user.id,
        display_name=_display_name(user.firstname, user.lastname, user.username),
    )


def _display_name(firstname: str | None, lastname: str | None, username: str) -> str:
    return " ".join(filter(None, (firstname, lastname))) or username
