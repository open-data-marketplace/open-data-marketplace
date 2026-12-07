"""Add six Objects and eighteen Attributes per reference Data Domain after existing demo seeds.

uv run python -m scripts.seed_business_layer --database-name marketplace --dry-run
uv run python -m scripts.seed_business_layer --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms import service as term_service
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, TermProperty
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.glossaries import service as glossary_service
from app.glossaries.model import Glossary
from app.glossaries.schemas import GlossaryWrite
from app.relationships import service as relationship_service
from app.relationships import type_service
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.policy import can_create_relationship_between
from app.relationships.schemas import RelationshipCreate
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_business_layer import MODELS, DomainModel
from scripts.reference_catalog import CATALOG
from scripts.seed_reference_data import DOMAINS

SEED_KEY = "marketplace-business-layer-v1"
KEY_PROPERTY = "Business layer seed key"
DISCLAIMER = "Synthetic demonstration model with illustrative rules and examples for a fictional insurer."


@dataclass(frozen=True)
class DomainContext:
    """Resolve existing domain authority and vocabulary before writing any model data."""

    domain: Domain
    lead: User
    anchors: dict[str, BusinessTerm]


@dataclass(frozen=True)
class DomainSummary:
    """Report actual model identities and effective relationship counts per domain."""

    domain: str
    collection: str
    objects: tuple[str, ...]
    attributes: tuple[str, ...]
    published_relationships: int


@dataclass(frozen=True)
class SeedResult:
    """Separate additions from existing content and explain preserved human decisions."""

    dry_run: bool
    collections_created: int
    objects_created: int
    attributes_created: int
    relationship_types_created: int
    relationships_created: int
    preserved: tuple[str, ...]
    domains: tuple[DomainSummary, ...]


def validate_definitions() -> None:
    """Require complete, connected domain models grounded in the reference vocabulary."""
    if {m.domain_key for m in MODELS} != {d.key for d in DOMAINS} or len(MODELS) != len(
        DOMAINS
    ):
        raise RuntimeError(
            "Business models must cover each reference Data Domain exactly once."
        )
    for model in MODELS:
        object_keys = {o.key for o in model.objects}
        attribute_keys = {a.key for a in model.attributes}
        names = [o.name for o in model.objects] + [a.name for a in model.attributes]
        anchors = {name for g in CATALOG[model.domain_key] for name, _ in g.terms}
        if (
            len(model.objects) != 6
            or len(model.attributes) != 18
            or len(object_keys) != 6
            or len(attribute_keys) != 18
            or bool(object_keys & attribute_keys)
            or len(set(names)) != 24
            or {a.object_key for a in model.attributes} != object_keys
            or any(
                o.anchor not in anchors or not o.definition.strip()
                for o in model.objects
            )
            or any(
                not a.definition.strip() or not a.example.strip()
                for a in model.attributes
            )
            or not {model.attribute_link[0], model.attribute_link[2]} <= attribute_keys
            or model.attribute_link[1]
            not in {t.key for t in type_service.STARTER_TYPES}
        ):
            raise RuntimeError(
                f"Invalid six-Object/eighteen-Attribute model for {model.domain_key}."
            )
        # A connected object model prevents isolated demo entities with cosmetic links only.
        connected = {model.objects[0].key}
        for _ in model.objects:
            for source, predicate, target in model.object_links:
                if (
                    source not in object_keys
                    or target not in object_keys
                    or source == target
                ):
                    raise RuntimeError(
                        "Object links must connect distinct declared Objects."
                    )
                if predicate not in {t.key for t in type_service.STARTER_TYPES}:
                    raise RuntimeError(
                        "Use only the existing Business Term relationship types."
                    )
                if source in connected or target in connected:
                    connected.update((source, target))
        if connected != object_keys or len(set(model.object_links)) != len(
            model.object_links
        ):
            raise RuntimeError(
                f"Disconnected or duplicate Object links in {model.domain_key}."
            )


def _resolve_contexts(db: Session) -> dict[str, DomainContext]:
    """Lock canonical domains and reuse their enabled Lead Data Stewards and scoped terms."""
    domains = list(
        db.scalars(
            select(Domain)
            .where(Domain.name.in_([d.name for d in DOMAINS]))
            .order_by(Domain.id)
            .with_for_update(of=Domain)
        )
    )
    expected = {d.name for d in DOMAINS}
    if {d.name for d in domains} != expected or len(domains) != len(expected):
        raise RuntimeError(
            f"Expected exactly one of each reference Data Domain: {', '.join(sorted(expected))}. "
            "Resolve missing or duplicate reference domains before seeding."
        )
    contexts: dict[str, DomainContext] = {}
    for definition in DOMAINS:
        domain = next(d for d in domains if d.name == definition.name)
        lead = db.scalar(
            select(User)
            .join(UserDomainResponsibility, UserDomainResponsibility.user_id == User.id)
            .where(
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.role == "lead_data_steward",
                User.is_disabled.is_(False),
            )
            .order_by(User.username)
        )
        if lead is None:
            raise RuntimeError(f"Enabled Lead Data Steward required for {domain.name}.")
        model = next(m for m in MODELS if m.domain_key == definition.key)
        anchors: dict[str, BusinessTerm] = {}
        for name in {o.anchor for o in model.objects}:
            glossary_name = next(
                g.name
                for g in CATALOG[definition.key]
                if any(n == name for n, _ in g.terms)
            )
            matches = list(
                db.scalars(
                    select(BusinessTerm)
                    .join(Glossary)
                    .where(
                        Glossary.domain_id == domain.id,
                        Glossary.name == glossary_name,
                        BusinessTerm.name == name,
                    )
                )
            )
            if (
                len(matches) != 1
                or matches[0].archived
                or matches[0].kind != "business_term"
            ):
                raise RuntimeError(
                    f"Expected existing unarchived Business Term {domain.name}/{glossary_name}/{name}."
                )
            anchors[name] = matches[0]
        contexts[definition.key] = DomainContext(domain, lead, anchors)
    return contexts


def _collection(db: Session, context: DomainContext, key: str) -> tuple[Glossary, bool]:
    """Create a dedicated Collection without renaming or promoting an existing Glossary."""
    name = f"{context.domain.name} Business Model"
    marker = f"[{SEED_KEY}:{key}]"
    matches = list(
        db.scalars(
            select(Glossary).where(
                Glossary.domain_id == context.domain.id,
                (Glossary.name == name)
                | Glossary.description.contains(marker, autoescape=True),
            )
        )
    )
    if matches:
        if (
            len(matches) != 1
            or marker not in matches[0].description
            or not matches[0].is_collection
        ):
            raise RuntimeError(
                f"Conflicting or reclassified Collection {name!r}; existing content was preserved."
            )
        glossary_service.require_manage(db, matches[0], context.lead)
        return matches[0], False
    return glossary_service.create_glossary(
        GlossaryWrite(
            name=name,
            description=f"{marker} {DISCLAIMER} {context.domain.description}",
            domain_id=context.domain.id,
            glossary_owner_id=context.lead.id,
            is_collection=True,
            allow_incoming_cross_glossary_relationships=True,
            allow_outgoing_cross_glossary_relationships=True,
        ),
        db,
        context.lead,
        commit=False,
    ), True


def _records(
    db: Session,
    model: DomainModel,
    collection: Glossary,
    lead: User,
) -> tuple[dict[str, BusinessTerm], set[int]]:
    """Find seed identities in immutable history so later renames never create duplicates."""
    records: dict[str, BusinessTerm] = {}
    created: set[int] = set()
    definitions = [(o, "business_object") for o in model.objects] + [
        (a, "business_attribute") for a in model.attributes
    ]
    for definition, kind in definitions:
        key = f"{SEED_KEY}/{model.domain_key}/{kind}/{definition.key}"
        matches = list(
            db.scalars(
                select(BusinessTerm)
                .join(
                    BusinessTermRevision,
                    BusinessTermRevision.business_term_id == BusinessTerm.id,
                )
                .join(
                    BusinessTermRevisionProperty,
                    BusinessTermRevisionProperty.revision_id == BusinessTermRevision.id,
                )
                .where(
                    BusinessTermRevisionProperty.name == KEY_PROPERTY,
                    BusinessTermRevisionProperty.value == key,
                )
                .distinct()
            ).unique()
        )
        if len(matches) > 1 or (matches and matches[0].glossary_id != collection.id):
            raise RuntimeError(
                f"Conflicting or moved seed identity {key!r}; no replacement was created."
            )
        if matches:
            records[definition.key] = matches[0]
            continue
        # Refuse to adopt a human-created namesake simply because its label matches the plan.
        if (
            db.scalar(
                select(BusinessTerm.id).where(
                    BusinessTerm.glossary_id == collection.id,
                    BusinessTerm.name == definition.name,
                )
            )
            is not None
        ):
            raise RuntimeError(
                f"Unmarked namesake {definition.name!r} in {collection.name!r}."
            )
        properties = [
            TermProperty(name=KEY_PROPERTY, value=key),
            TermProperty(name="Demo context", value=DISCLAIMER),
        ]
        if kind == "business_attribute":
            attribute = next(a for a in model.attributes if a.key == definition.key)
            properties.append(
                TermProperty(name="Fictional example", value=attribute.example)
            )
        term = term_service.create_term(
            db,
            BusinessTermCreate(
                glossary_id=collection.id,
                name=definition.name,
                definition=definition.definition,
                kind="business_object"
                if kind == "business_object"
                else "business_attribute",
                status="published",
                business_term_owner_id=lead.id,
                properties=properties,
            ),
            lead,
            commit=False,
        )
        records[definition.key] = term
        created.add(term.id)
    return records, created


def _link_plan(
    model: DomainModel,
    records: dict[str, BusinessTerm],
    anchors: dict[str, BusinessTerm],
) -> list[tuple[BusinessTerm, str, BusinessTerm]]:
    """Attach characteristics, connect entities and ground them in existing terminology."""
    plan = [
        (records[a.key], "part_of", records[a.object_key]) for a in model.attributes
    ]
    plan.extend((records[s], p, records[t]) for s, p, t in model.object_links)
    plan.extend(
        (records[o.key], "related_to", anchors[o.anchor]) for o in model.objects
    )
    # Characteristic dependencies retain the direction declared by the domain model.
    source, predicate, target = model.attribute_link
    plan.append((records[source], predicate, records[target]))
    return plan


def _relationships(
    db: Session,
    context: DomainContext,
    collection: Glossary,
    model: DomainModel,
    records: dict[str, BusinessTerm],
    preserved: list[str],
) -> tuple[int, int]:
    """Publish only relationship revisions created here; never publish somebody else's draft."""
    kit = type_service.add_starter_types(db, collection.id, context.lead, commit=False)
    types = {
        t.key: t
        for t in db.scalars(
            select(RelationshipType).where(
                RelationshipType.glossary_id == collection.id
            )
        )
    }
    for default in type_service.STARTER_TYPES:
        actual = types[default.key]
        if any(
            getattr(actual, field) != getattr(default, field)
            for field in (
                "label",
                "inverse_label",
                "hierarchical",
                "acyclic",
                "allow_self",
            )
        ):
            raise RuntimeError(
                f"Customized relationship type {collection.name}/{default.key}; no definition was overwritten."
            )
    eligible = {
        r.id
        for r in records.values()
        if not r.archived
        and r.working_revision_id is None
        and r.published_revision_id is not None
        and term_service.can_manage(db, r, context.lead)
    }
    expected_kinds = {records[o.key].id: "business_object" for o in model.objects} | {
        records[a.key].id: "business_attribute" for a in model.attributes
    }
    eligible = {
        r.id
        for r in records.values()
        if r.id in eligible and r.kind == expected_kinds[r.id]
    }
    for record in records.values():
        if record.id not in eligible:
            preserved.append(
                f"{context.domain.name}: preserved archived, reclassified, unmanageable or in-review record {record.name}"
            )
    changed: dict[int, BusinessTerm] = {}
    count = 0
    for subject, predicate, target in _link_plan(model, records, context.anchors):
        relationship_type = types[predicate]
        existing = list(
            db.scalars(
                select(BusinessTermRelationship).where(
                    BusinessTermRelationship.subject_term_id == subject.id,
                    BusinessTermRelationship.relationship_type_id
                    == relationship_type.id,
                    BusinessTermRelationship.object_term_id == target.id,
                )
            )
        )
        if existing:
            if not any(
                r.state == "published" and not r.pending_retirement for r in existing
            ):
                preserved.append(
                    f"{context.domain.name}: preserved draft/retired relationship {subject.name} {predicate} {target.name}"
                )
            continue
        target_glossary = db.get(Glossary, target.glossary_id)
        if (
            subject.id not in eligible
            or target.archived
            or relationship_type.state != "active"
            or target_glossary is None
            or not can_create_relationship_between(collection, target_glossary)
            or (
                target.id in expected_kinds and target.kind != expected_kinds[target.id]
            )
        ):
            preserved.append(
                f"{context.domain.name}: skipped protected relationship {subject.name} {predicate} {target.name}"
            )
            continue
        relationship_service.create_relationship(
            db,
            subject.id,
            RelationshipCreate(
                relationship_type_id=relationship_type.id, object_term_id=target.id
            ),
            context.lead,
            commit=False,
        )
        changed[subject.id] = subject
        count += 1
    # Publishing one exact revision per changed subject also makes its new assertions effective.
    for subject in changed.values():
        assert subject.working_revision_id is not None
        term_service.publish_working_revision(
            db,
            subject.id,
            subject.working_revision_id,
            context.lead,
            subject.row_version,
            commit=False,
        )
    return kit.created_count, count


def seed(db: Session, *, dry_run: bool = False) -> SeedResult:
    """Apply the complete overlay atomically, or exercise the same path and roll it back."""
    if application_environment() == "PRODUCTION":
        raise RuntimeError("Business layer demo seed cannot run in production.")
    validate_definitions()
    collections_created = objects_created = attributes_created = types_created = (
        links_created
    ) = 0
    preserved: list[str] = []
    summaries: list[DomainSummary] = []
    with db.begin() as transaction:
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        contexts = _resolve_contexts(db)
        for model in MODELS:
            context = contexts[model.domain_key]
            collection, added = _collection(db, context, model.domain_key)
            collections_created += int(added)
            records, created = _records(db, model, collection, context.lead)
            objects_created += sum(
                r.id in created for r in records.values() if r.kind == "business_object"
            )
            attributes_created += sum(
                r.id in created
                for r in records.values()
                if r.kind == "business_attribute"
            )
            added_types, added_links = _relationships(
                db, context, collection, model, records, preserved
            )
            types_created += added_types
            links_created += added_links
            relationships = list(
                db.scalars(
                    select(BusinessTermRelationship).where(
                        BusinessTermRelationship.subject_term_id.in_(
                            [r.id for r in records.values()]
                        ),
                        BusinessTermRelationship.state == "published",
                        BusinessTermRelationship.pending_retirement.is_(False),
                    )
                )
            )
            summaries.append(
                DomainSummary(
                    context.domain.name,
                    collection.name,
                    tuple(
                        r.name for r in records.values() if r.kind == "business_object"
                    ),
                    tuple(
                        r.name
                        for r in records.values()
                        if r.kind == "business_attribute"
                    ),
                    len(relationships),
                )
            )
        result = SeedResult(
            dry_run,
            collections_created,
            objects_created,
            attributes_created,
            types_created,
            links_created,
            tuple(preserved),
            tuple(summaries),
        )
        if dry_run:
            transaction.rollback()
    return result


def main() -> None:
    """Require an exact development database acknowledgement for preview and confirmed writes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name", required=True, help="acknowledge configured DB_NAME"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and roll back all model changes",
    )
    mode.add_argument(
        "--confirm", action="store_true", help="commit the additive demo model"
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Business layer demo seed cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    with SessionLocal() as db:
        result = seed(db, dry_run=args.dry_run)
    print(json.dumps(asdict(result), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
