"""Compare a Business Term revision with the next revision a reader may see.

Native comparisons use immutable snapshots and recorded relationship intervals.
Context-only review packages explicitly identify their current shared
display labels, which are not historical semantic snapshots.
"""

from collections import defaultdict
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business_terms import repository
from app.business_terms import service as term_service
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    ComparedRevision,
    DataProductReference,
    DataProductRelationshipChanges,
    PropertyChange,
    RevisionComparisonResponse,
    RevisionEditor,
    TermRelationshipChanges,
    TermRelationshipReference,
    TextFieldChange,
)
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.relationships import repository as relationship_repository
from app.relationships.models.relationship import BusinessTermRelationship
from app.users.model import User

UNCAPTURED_DRAFT = (
    "Data product relationships were not recorded for draft revisions that "
    "were later replaced or discarded."
)
UNCAPTURED_LEGACY = (
    "Data product relationship history was not fully recorded for this revision."
)
UNCAPTURED_TERM_RELATIONSHIPS = (
    "Term relationship history was not fully recorded for this revision."
)


@dataclass(frozen=True)
class _Membership:
    """Which Data Products a revision linked, or why that is unknown."""

    product_ids: frozenset[int]
    unavailable_reason: str | None = None


def _editor(db: Session, user_id: int | None) -> RevisionEditor | None:
    # Show the author the way people are named elsewhere: full name, then account name.
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        return None
    full_name = " ".join(part for part in (user.firstname, user.lastname) if part)
    return RevisionEditor(
        id=user.id, display_name=full_name or user.display_name or user.username
    )


def _compared(db: Session, revision: BusinessTermRevision) -> ComparedRevision:
    # Context-only labels describe shared meaning today, not an independently versioned definition.
    return ComparedRevision(
        id=revision.id,
        is_context_only=revision.is_context_only,
        revision_number=revision.revision_number,
        state=revision.state,
        name=revision.name,
        change_reason=revision.change_reason,
        created_at=revision.created_at,
        created_by=_editor(db, revision.created_by_id),
        creator_application_id=revision.creator_application_id,
        creator_agent_id=revision.creator_agent_id,
        published_at=revision.published_at,
    )


def _properties_by_name(db: Session, revision_id: int) -> dict[str, list[str]]:
    # Properties may repeat a name, so values are grouped in their recorded order.
    grouped: dict[str, list[str]] = defaultdict(list)
    for prop in repository.get_properties(db, revision_id):
        grouped[prop.name].append(prop.value)
    return grouped


def _property_changes(
    db: Session, older: BusinessTermRevision, newer: BusinessTermRevision
) -> list[PropertyChange]:
    # Each named property whose values differ counts as one changed field.
    before = _properties_by_name(db, older.id)
    after = _properties_by_name(db, newer.id)
    names = list(dict.fromkeys([*before, *after]))
    return [
        PropertyChange(
            name=name, before=before.get(name, []), after=after.get(name, [])
        )
        for name in names
        if before.get(name, []) != after.get(name, [])
    ]


def _overwritten_before(
    link: DataProductBusinessTerm, history: list[BusinessTermRevision]
) -> int | None:
    """Revision number before which a re-added link's earlier history was lost.

    A Data Product link row is reused when a removed link is added again, and
    its next publication overwrites the recorded interval. A newly created link
    is always created after the first draft that follows the previously
    published revision, so an older row signals an overwritten interval. That
    earlier interval ended no later than that previously published revision.
    """
    introduced = next((r for r in history if r.id == link.introduced_revision_id), None)
    if introduced is None:
        return None
    previous = [
        r
        for r in history
        if r.published_at is not None and r.revision_number < introduced.revision_number
    ]
    if not previous:
        return None
    first_draft = next(
        r for r in history if r.revision_number > previous[-1].revision_number
    )
    if link.created_at < first_draft.created_at:
        return previous[-1].revision_number
    return None


def _membership(
    term: BusinessTerm,
    revision: BusinessTermRevision,
    links: list[DataProductBusinessTerm],
    history: list[BusinessTermRevision],
) -> _Membership:
    """Reconstruct the Data Products linked at one revision.

    Publication stamps each link with the revision that introduced or retired
    it, so published revisions can be rebuilt from those intervals. The live
    working draft is the published set plus pending draft changes. Replaced or
    discarded drafts kept no link snapshot, so their links are unknown.
    """
    # The working draft: published links minus pending removals plus proposals.
    if revision.id == term.working_revision_id:
        return _Membership(
            frozenset(
                link.data_product_id
                for link in links
                if link.state == "draft"
                or (link.state == "published" and not link.pending_retirement)
            )
        )
    # The currently published revision is exactly the published link set.
    if revision.id == term.published_revision_id:
        return _Membership(
            frozenset(
                link.data_product_id for link in links if link.state == "published"
            )
        )
    if revision.published_at is None:
        return _Membership(frozenset(), UNCAPTURED_DRAFT)

    # An older published revision: rebuild from introduced/retired intervals.
    numbers = {r.id: r.revision_number for r in history}
    present: set[int] = set()
    for link in links:
        introduced = numbers.get(link.introduced_revision_id or 0)
        retired = numbers.get(link.retired_revision_id or 0)
        if introduced is None:
            if link.state != "draft":
                # Links that predate revision tracking have no known start.
                return _Membership(frozenset(), UNCAPTURED_LEGACY)
            continue
        if introduced <= revision.revision_number and (
            retired is None or retired > revision.revision_number
        ):
            present.add(link.data_product_id)
        elif introduced > revision.revision_number:
            lost_before = _overwritten_before(link, history)
            if lost_before is not None and revision.revision_number < lost_before:
                return _Membership(frozenset(), UNCAPTURED_LEGACY)
    return _Membership(frozenset(present))


def _relationship_changes(
    db: Session,
    term: BusinessTerm,
    older: BusinessTermRevision,
    newer: BusinessTermRevision,
    history: list[BusinessTermRevision],
) -> DataProductRelationshipChanges:
    # Compare link sets by stable Data Product id, never by display name.
    links = list(
        db.scalars(
            select(DataProductBusinessTerm)
            .where(DataProductBusinessTerm.business_term_id == term.id)
            .order_by(DataProductBusinessTerm.id)
        )
    )
    before = _membership(term, older, links, history)
    after = _membership(term, newer, links, history)
    reason = before.unavailable_reason or after.unavailable_reason
    if reason is not None:
        return DataProductRelationshipChanges(
            available=False, unavailable_reason=reason
        )
    added = after.product_ids - before.product_ids
    removed = before.product_ids - after.product_ids
    # Product names are not versioned, so the current name labels each stable id.
    names: dict[int, str] = (
        {
            row.id: row.name
            for row in db.execute(
                select(DataProduct.id, DataProduct.name).where(
                    DataProduct.id.in_(added | removed)
                )
            )
        }
        if added or removed
        else {}
    )

    def references(ids: frozenset[int]) -> list[DataProductReference]:
        return sorted(
            (
                DataProductReference(id=i, name=names.get(i, f"Data product {i}"))
                for i in ids
            ),
            key=lambda reference: (reference.name.casefold(), reference.id),
        )

    return DataProductRelationshipChanges(
        available=True, added=references(added), removed=references(removed)
    )


def _term_relationship_membership(
    term: BusinessTerm,
    revision: BusinessTermRevision,
    relationships: list[BusinessTermRelationship],
    numbers: dict[int, int],
) -> set[int] | None:
    # The live working revision includes proposals and excludes pending retirements.
    if revision.id == term.working_revision_id:
        return {
            row.id
            for row in relationships
            if row.state == "draft"
            or (row.state == "published" and not row.pending_retirement)
        }
    if revision.id == term.published_revision_id:
        return {row.id for row in relationships if row.state == "published"}
    if revision.published_at is None:
        return None

    # Published membership starts at introduction and stops at retirement.
    present: set[int] = set()
    for row in relationships:
        if row.state == "draft":
            continue
        introduced = numbers.get(row.introduced_revision_id or 0)
        if introduced is None:
            return None
        if introduced > revision.revision_number:
            continue
        retired = numbers.get(row.retired_revision_id or 0)
        if row.state == "retired" and retired is None:
            return None
        if retired is None or retired > revision.revision_number:
            present.add(row.id)
    return present


def _term_relationship_changes(
    db: Session,
    term: BusinessTerm,
    older: BusinessTermRevision,
    newer: BusinessTermRevision,
    history: list[BusinessTermRevision],
    actor: User,
) -> TermRelationshipChanges:
    # Stable assertion IDs distinguish a reviewed replacement from an unchanged relationship.
    rows = relationship_repository.outgoing_history(db, term.id, actor)
    relationships = [row[0] for row in rows]
    numbers = {revision.id: revision.revision_number for revision in history}
    before = _term_relationship_membership(term, older, relationships, numbers)
    after = _term_relationship_membership(term, newer, relationships, numbers)
    if before is None or after is None:
        return TermRelationshipChanges(
            available=False, unavailable_reason=UNCAPTURED_TERM_RELATIONSHIPS
        )
    added = after - before
    removed = before - after
    # Endpoint names and predicate labels use the same readable catalogue rows as the relationship view.
    references = {
        row.id: TermRelationshipReference(
            id=row.id,
            relationship_type_id=predicate.id,
            type_label=predicate.label,
            object_term_id=target.id,
            object_name=target.name,
            is_critical=row.is_critical,
        )
        for row, _subject, target, predicate in rows
        if row.id in added or row.id in removed
    }
    return TermRelationshipChanges(
        available=True,
        added=[references[identity] for identity in sorted(added)],
        removed=[references[identity] for identity in sorted(removed)],
    )


def compare_with_next_revision(
    db: Session, term_id: int, revision_id: int, actor: User
) -> RevisionComparisonResponse:
    """Compare a revision with the immediately following revision the actor may read.

    Readers who cannot manage the term only see published revisions, so both the
    requested revision and its successor are chosen from that published history;
    unpublished draft content is never disclosed to them.
    """
    term = term_service.readable_term(db, term_id, actor)
    manager = term_service.can_manage(db, term, actor)
    # Revisions are listed newest first; reverse into the revision sequence.
    visible = list(reversed(repository.list_revisions(db, term.id, not manager)))
    index = next((i for i, r in enumerate(visible) if r.id == revision_id), None)
    if index is None:
        raise HTTPException(status_code=404, detail="Revision not found")
    older = visible[index]
    newer = visible[index + 1] if index + 1 < len(visible) else None
    if newer is None:
        return RevisionComparisonResponse(
            business_term_id=term.id,
            older=_compared(db, older),
            newer=None,
            name=None,
            definition=None,
            properties=[],
            data_product_relationships=None,
            changed_field_count=0,
        )

    # Every revision, including ones hidden from this reader, resolves link intervals.
    history = list(reversed(repository.list_revisions(db, term.id, False)))
    name = (
        TextFieldChange(before=older.name, after=newer.name)
        if older.name != newer.name
        else None
    )
    definition = (
        TextFieldChange(before=older.definition, after=newer.definition)
        if older.definition != newer.definition
        else None
    )
    # Reclassification is a reviewed business change even when its definition stays identical.
    kind = (
        TextFieldChange(
            before=older.kind.replace("_", " ").title(),
            after=newer.kind.replace("_", " ").title(),
        )
        if older.kind != newer.kind
        else None
    )
    properties = _property_changes(db, older, newer)
    relationships = _relationship_changes(db, term, older, newer, history)
    term_relationships = _term_relationship_changes(
        db, term, older, newer, history, actor
    )
    return RevisionComparisonResponse(
        business_term_id=term.id,
        older=_compared(db, older),
        newer=_compared(db, newer),
        name=name,
        definition=definition,
        kind=kind,
        properties=properties,
        data_product_relationships=relationships,
        term_relationships=term_relationships,
        changed_field_count=(name is not None)
        + (kind is not None)
        + (definition is not None)
        + len(properties)
        + bool(relationships.added or relationships.removed)
        + bool(term_relationships.added or term_relationships.removed),
    )
