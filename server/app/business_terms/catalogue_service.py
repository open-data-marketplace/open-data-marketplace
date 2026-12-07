"""Bounded Collection browsing with effective meaning and authoritative origin context."""

from typing import TYPE_CHECKING, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessConceptOrigin,
    BusinessOriginOwner,
    BusinessTermKind,
    BusinessTermPage,
    BusinessTermResponse,
    SourceCollection,
    VirtualReferenceUsage,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import (
    public_visibility_clause,
    reference_read_options,
    reference_visibility_clause,
    visibility_clause,
)
from app.glossaries.service import get_readable_glossary
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.users.model import User

if TYPE_CHECKING:
    from app.discovery.catalogue import PublicCatalogue


def list_page(
    db: Session,
    actor: User | None,
    glossary_id: int,
    *,
    q: str | None,
    archived: bool | None,
    offset: int,
    limit: int,
    kinds: list[BusinessTermKind] | None,
    origins: list[Literal["local", "imported"]] | None,
    statuses: list[Literal["draft", "published", "archived"]] | None,
    owner_id: int | None,
    letter: str | None,
    sort: Literal["name-asc", "name-desc"],
    tag_filter: TagFilter | None = None,
    exclude_id: int | None = None,
    public_catalogue: "PublicCatalogue | None" = None,
    used_in_other_collections: list[bool] | None = None,
) -> BusinessTermPage:
    # Counts and source metadata obey the same ACL as row reads, including private authorities.
    if public_catalogue is not None:
        public_catalogue.require("glossary", glossary_id)
    else:
        assert actor is not None
        get_readable_glossary(db, glossary_id, actor)
    predicates = [
        BusinessTerm.glossary_id == glossary_id,
        reference_visibility_clause(actor),
    ]
    visible = visibility_clause(actor) if actor is not None else None
    if visible is not None:
        predicates.append(visible)
    base = (
        select(BusinessTerm)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(*predicates)
    )
    if public_catalogue is not None:
        base = (
            public_catalogue.query("business_term")
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(BusinessTerm.glossary_id == glossary_id)
        )
    # Only readable targets with effective root concepts contribute to either count or list.
    reference = BusinessTerm.__table__.alias("usage_reference")
    authority = BusinessTerm.__table__.alias("usage_authority")
    target = aliased(Glossary)
    target_visibility = (
        public_visibility_clause(target)
        if actor is None
        else visibility_clause(actor, target)
    )
    usage_query = (
        select(
            authority.c.id.label("concept_id"),
            target.id.label("collection_id"),
            target.name.label("collection_name"),
        )
        .select_from(reference)
        .join(authority, authority.c.id == reference.c.referenced_business_concept_id)
        .join(target, target.id == reference.c.glossary_id)
        .where(
            authority.c.referenced_business_concept_id.is_(None),
            authority.c.glossary_id == glossary_id,
            authority.c.kind.in_(["business_object", "business_attribute"]),
            authority.c.current.is_(True),
            authority.c.archived.is_(False),
            reference.c.glossary_id != authority.c.glossary_id,
        )
    )
    if target_visibility is not None:
        usage_query = usage_query.where(target_visibility)
    if public_catalogue is not None:
        usage_query = usage_query.where(authority.c.published_revision_id.is_not(None))
    usage = usage_query.distinct().subquery("visible_reference_usage")
    usage_totals = (
        select(usage.c.concept_id, func.count().label("collection_count"))
        .group_by(usage.c.concept_id)
        .subquery("reference_usage_counts")
    )
    base = base.outerjoin(usage_totals, usage_totals.c.concept_id == BusinessTerm.id)
    has_usage = func.coalesce(usage_totals.c.collection_count, 0) > 0
    if tag_filter and tag_filter.ids:
        base = base.where(
            tag_predicate(
                TagEntityType.BUSINESS_TERM, BusinessTerm.id.expression, tag_filter
            )
        )
    if exclude_id is not None:
        base = base.where(BusinessTerm.id != exclude_id)
    # Owner options describe the readable Collection, never just the current page.
    owner_ids = base.with_only_columns(BusinessTerm.business_term_owner_id).distinct()
    display_name = func.coalesce(
        func.nullif(
            func.trim(
                func.concat(
                    func.coalesce(User.firstname, ""),
                    " ",
                    func.coalesce(User.lastname, ""),
                )
            ),
            "",
        ),
        User.username,
    )
    owners = [
        BusinessOriginOwner(id=row.id, display_name=row.display_name)
        for row in db.execute(
            select(User.id, display_name.label("display_name"))
            .where(User.id.in_(owner_ids))
            .order_by(display_name, User.id)
        )
    ]
    if q and q.strip():
        base = base.where(
            or_(
                BusinessTerm.name.icontains(q.strip(), autoescape=True),
                BusinessTerm.definition.icontains(q.strip(), autoescape=True),
            )
        )
    if archived is not None:
        base = base.where(BusinessTerm.archived.is_(archived))
    if kinds:
        base = base.where(BusinessTerm.kind.in_(kinds))
    if statuses:
        choices = []
        if "archived" in statuses:
            choices.append(BusinessTerm.archived.is_(True))
        live = [status for status in statuses if status != "archived"]
        if live:
            choices.append(
                BusinessTerm.archived.is_(False) & BusinessTerm.status.in_(live)
            )
        base = base.where(or_(*choices))
    if owner_id is not None:
        base = base.where(BusinessTerm.business_term_owner_id == owner_id)
    first_letter = func.upper(func.substr(func.trim(BusinessTerm.name), 1, 1))
    letters = list(db.scalars(base.with_only_columns(first_letter).distinct()))
    if letter:
        base = base.where(first_letter == letter.upper())
    # Facets retain other active filters but intentionally ignore Origin itself.
    imported = BusinessTerm.referenced_business_concept_id.is_not(None)
    groups = db.execute(
        base.with_only_columns(
            imported.label("imported"),
            has_usage.label("used_in"),
            BusinessTerm.kind,
            BusinessTerm.status,
            BusinessTerm.archived,
            func.count().label("amount"),
        ).group_by(
            imported,
            has_usage,
            BusinessTerm.kind,
            BusinessTerm.status,
            BusinessTerm.archived,
        )
    )
    origin_counts = {"local": 0, "imported": 0}
    used_in_counts = {"used": 0, "unused": 0}
    kind_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    total = 0
    for row in groups:
        origin = "imported" if row.imported else "local"
        matches_origin = not origins or origin in origins
        matches_usage = not used_in_other_collections or (
            not row.imported and row.used_in in used_in_other_collections
        )
        if matches_usage:
            origin_counts[origin] += row.amount
        if matches_origin and not row.imported:
            used_in_counts["used" if row.used_in else "unused"] += row.amount
        if matches_origin and matches_usage:
            total += row.amount
            kind_counts[row.kind] = kind_counts.get(row.kind, 0) + row.amount
            status = "archived" if row.archived else row.status
            status_counts[status] = status_counts.get(status, 0) + row.amount
    if origins and len(set(origins)) == 1:
        base = base.where(imported if origins[0] == "imported" else ~imported)
    if used_in_other_collections:
        base = base.where(~imported)
        if len(set(used_in_other_collections)) == 1:
            base = base.where(has_usage if used_in_other_collections[0] else ~has_usage)
    order = func.lower(BusinessTerm.name)
    terms = list(
        db.scalars(
            base.options(reference_read_options(actor))
            .order_by(order.desc() if sort == "name-desc" else order, BusinessTerm.id)
            .offset(offset)
            .limit(limit)
        )
    )
    # Fetch all lightweight target summaries for this page together; hovering needs no request.
    targets: dict[int, list[SourceCollection]] = {}
    native_ids = [term.id for term in terms if not term.is_imported]
    if native_ids:
        for row in db.execute(
            select(usage)
            .where(usage.c.concept_id.in_(native_ids))
            .order_by(func.lower(usage.c.collection_name), usage.c.collection_id)
        ):
            targets.setdefault(row.concept_id, []).append(
                SourceCollection(id=row.collection_id, name=row.collection_name)
            )
    # One scalar metadata join resolves every source on the page, without adding ORM lazy loads.
    source_ids = {
        term.referenced_business_concept_id for term in terms if term.is_imported
    }
    sources = {}
    if source_ids:
        for row in db.execute(
            select(
                BusinessTerm.id,
                Glossary.id.label("collection_id"),
                Glossary.name.label("collection_name"),
                Domain.id.label("domain_id"),
                Domain.name.label("domain_name"),
                User.id.label("owner_id"),
                display_name.label("owner_name"),
                BusinessTerm.archived,
            )
            .select_from(BusinessTerm)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .join(Domain, Domain.id == Glossary.domain_id)
            .join(User, User.id == BusinessTerm.business_term_owner_id)
            .where(BusinessTerm.id.in_(source_ids))
        ):
            sources[row.id] = BusinessConceptOrigin(
                collection=SourceCollection(
                    id=row.collection_id, name=row.collection_name
                ),
                data_domain=SourceCollection(id=row.domain_id, name=row.domain_name),
                owner=BusinessOriginOwner(id=row.owner_id, display_name=row.owner_name),
                archived=row.archived,
            )
    revisions: dict[int | None, BusinessTermRevision] = {}
    if public_catalogue is not None:
        revisions = {
            revision.id: revision
            for revision in db.scalars(
                select(BusinessTermRevision).where(
                    BusinessTermRevision.id.in_(
                        [term.effective_published_revision_id for term in terms]
                    )
                )
            )
        }
    items = [
        (
            public_catalogue.term(term, revisions[term.effective_published_revision_id])
            if public_catalogue is not None
            else BusinessTermResponse.model_validate(term)
        ).model_copy(
            update={
                "origin": sources.get(term.referenced_business_concept_id),
                "virtual_reference_usage": VirtualReferenceUsage(
                    collection_count=len(targets.get(term.id, [])),
                    collections=targets.get(term.id, []),
                ),
            }
        )
        for term in terms
    ]
    return BusinessTermPage(
        items=items,
        total=total,
        origin_counts=origin_counts,
        used_in_counts=used_in_counts,
        kind_counts=kind_counts,
        status_counts=status_counts,
        owners=owners,
        letters=letters,
    )
