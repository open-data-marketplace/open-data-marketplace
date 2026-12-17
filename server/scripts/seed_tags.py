"""Add only declared demo Tags and links inside the calling seed transaction."""

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.tags import assignment_repository, repository
from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from app.tags.validation import validate_name
from app.unity_catalog.connector.mapping import qualified_name
from app.use_cases.model import UseCase
from scripts.reference_tags import (
    TAGS,
    assignments,
    validate_definitions,
)
from scripts.seed_unity_catalog_demo import CATALOG_NAME, SOURCE_CODE

BUSINESS_TYPES = tuple(
    kind
    for kind in TagEntityType
    if kind not in {TagEntityType.DATA_ASSET, TagEntityType.CRITICAL_DATA_ELEMENT}
)


@dataclass(frozen=True)
class TagSeedResult:
    # Report additions separately from the deterministic plan so reruns can legitimately create zero rows.
    tags: int = 0
    assignments: int = 0


def resolve_target(
    db: Session,
    entity_type: TagEntityType,
    scope: tuple[str, ...],
    name: str,
    domains: dict[str, int],
) -> int:
    # Only scoped natural keys from the seed definitions may identify targets; numeric IDs are never assumed.
    if entity_type == TagEntityType.DATA_ASSET:
        path = qualified_name(SOURCE_CODE, CATALOG_NAME, *scope, name)
        statement = (
            select(Asset.id)
            .join(SourceSystem)
            .where(
                SourceSystem.code == SOURCE_CODE,
                Asset.external_qualified_name == path,
                Asset.status != "archived",
            )
            # Administrative seed maintenance preserves Tags on retained, excluded source metadata.
            .execution_options(include_excluded_assets=True)
        )
    elif entity_type == TagEntityType.CRITICAL_DATA_ELEMENT:
        statement = (
            select(CriticalDataElement.id)
            .join(BusinessTerm)
            .join(Glossary)
            .where(
                CriticalDataElement.data_domain_id == domains[scope[0]],
                Glossary.domain_id == domains[scope[0]],
                Glossary.name == scope[1],
                BusinessTerm.name == name,
            )
        )
    elif entity_type == TagEntityType.BUSINESS_TERM:
        statement = (
            select(BusinessTerm.id)
            .join(Glossary)
            .where(
                Glossary.domain_id == domains[scope[0]],
                Glossary.name == scope[1],
                BusinessTerm.name == name,
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
            )
        )
    else:
        model = {
            TagEntityType.DATA_PRODUCT: DataProduct,
            TagEntityType.USE_CASE: UseCase,
            TagEntityType.GLOSSARY: Glossary,
        }[entity_type]
        statement = select(model.id).where(
            model.domain_id == domains[scope[0]], model.name == name
        )
    matches = list(db.scalars(statement))
    if len(matches) != 1:
        raise RuntimeError(
            f"Demo seed expected one {entity_type} {scope}/{name!r}; found {len(matches)}. Run its existing entity seed first or resolve the conflicting identity."
        )
    return matches[0]


def seed_tags(db: Session, entity_types: tuple[TagEntityType, ...]) -> TagSeedResult:
    # The established business or technical seed owns commit/rollback, including all Tag additions.
    validate_definitions()
    plan = tuple(item for item in assignments() if item.entity_type in entity_types)
    from scripts.seed_reference_data import DOMAINS

    names = {domain.key: domain.name for domain in DOMAINS}
    domains: dict[str, int] = {}
    for key in sorted(
        {item.scope[0] for item in plan if item.entity_type != TagEntityType.DATA_ASSET}
    ):
        matches = list(db.scalars(select(Domain.id).where(Domain.name == names[key])))
        if len(matches) != 1:
            raise RuntimeError(
                f"Tag seed expected one Data Domain {names[key]!r}; found {len(matches)}. Run scripts.seed_reference_data first."
            )
        domains[key] = matches[0]
    # Resolve every dependency before staging vocabulary or assignments, without scanning unrelated records.
    targets = [
        (item, resolve_target(db, item.entity_type, item.scope, item.name, domains))
        for item in plan
    ]
    tags: dict[str, Tag] = {}
    created = linked = 0
    for definition in TAGS:
        # Resolve the canonical stored name even if a manually maintained Tag uses a different slug.
        name = validate_name(definition.name)
        matches = list(
            db.scalars(
                select(Tag).where(or_(Tag.slug == definition.slug, Tag.name == name))
            )
        )
        if len(matches) > 1:
            raise RuntimeError(
                f"Tag seed has conflicting name/slug identities for {definition.name!r}; no user definitions were overwritten."
            )
        tag = matches[0] if matches else None
        if tag is None:
            tag = Tag(
                name=name,
                slug=definition.slug,
                description=definition.description,
                color=definition.color,
            )
            repository.insert_tag(db, tag)
            created += 1
        # Existing display names, descriptions, colors, slugs and inactive state are user-managed.
        tags[definition.slug] = tag
    for item, identity in targets:
        for slug in item.tags:
            tag = tags[slug]
            existing = db.scalar(
                select(TagAssignment.id).where(
                    TagAssignment.tag_id == tag.id,
                    TagAssignment.entity_type == item.entity_type.value,
                    TagAssignment.entity_id == identity,
                )
            )
            if existing is not None:
                continue
            if not tag.is_active:
                raise RuntimeError(
                    f"Tag seed cannot add an assignment to inactive Tag {tag.name!r}; activate it explicitly before retrying."
                )
            if item.entity_type == TagEntityType.CRITICAL_DATA_ELEMENT:
                designation = db.get(CriticalDataElement, identity)
                if designation is None or designation.status == "RETIRED":
                    raise RuntimeError(
                        f"Tag seed cannot add links to retired CDE {item.name!r}; existing links were preserved."
                    )
            # Trusted demo links carry no fictitious human attribution and grant no editing capabilities.
            assignment_repository.insert_assignment(
                db,
                TagAssignment(
                    tag_id=tag.id,
                    entity_type=item.entity_type.value,
                    entity_id=identity,
                    assigned_by=None,
                ),
            )
            linked += 1
    db.flush()
    return TagSeedResult(created, linked)
