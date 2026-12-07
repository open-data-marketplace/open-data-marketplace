"""Seed the source-grounded synthetic AMLR portfolio after the reference catalogue."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.history_service import finalize_history_unit, stage_existing
from app.assets.model import Asset, AssetRelationshipType, AssetType
from app.assets.source_sync_service import (
    find_asset_by_source_identity,
    resolve_asset_type,
    upsert_asset_attributes,
    upsert_asset_from_source,
    upsert_asset_relationship,
)
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms import reference_service
from app.business_terms import service as term_service
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, TermProperty
from app.core.config import application_environment
from app.core.database.base import Base
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.glossaries import service as glossary_service
from app.glossaries.model import Glossary
from app.glossaries.schemas import GlossaryWrite
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.relationships import service as relationship_service
from app.relationships import type_service
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.schemas import RelationshipCreate
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_amlr import (
    ADOPTIONS,
    ATTRIBUTES,
    COLLECTION_MARKER,
    CONCEPTS,
    DISCLAIMER,
    KEY_PROPERTY,
    LOCALIZATIONS,
    OBJECTS,
    SEED_KEY,
    Concept,
    coverage,
    implementation_name,
)
from scripts.reference_catalog import COUNTRIES
from scripts.seed_logical_data_models import _native_type
from scripts.seed_vertical_linkage import _upsert


@dataclass(frozen=True)
class CountrySummary:
    country: str
    collection_id: int
    references: int
    localized_definitions: int
    complete: int
    logical_only: int
    adopted_only: int
    model_id: int
    source_id: int


@dataclass(frozen=True)
class SeedResult:
    dry_run: bool
    authoritative_collection_id: int
    native_ids: dict[str, int]
    concepts_created: int
    references_created: int
    countries: tuple[CountrySummary, ...]


def _authority(db: Session, name: str) -> tuple[Domain, User]:
    # Finish the preceding steward's writes before services bind the next country's actor.
    db.flush()
    domain = db.scalars(
        select(Domain).where(Domain.name == name).with_for_update()
    ).one()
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
        raise RuntimeError(
            f"Enabled Lead Data Steward required for {name}; run the reference seed first."
        )
    return domain, lead


def _collection(db: Session, name: str, domain: Domain, owner: User) -> Glossary:
    marker = f"{COLLECTION_MARKER}/{domain.name.lower().replace(' ', '-')}"
    matches = list(
        db.scalars(
            select(Glossary).where(
                or_(
                    Glossary.name == name,
                    Glossary.description.contains(marker, autoescape=True),
                )
            )
        )
    )
    if matches:
        if (
            len(matches) != 1
            or marker not in matches[0].description
            or matches[0].domain_id != domain.id
            or not matches[0].is_collection
        ):
            raise RuntimeError(
                f"Conflicting or moved AMLR Collection {name!r}; preserved."
            )
        collection = matches[0]
        if collection.glossary_owner_id != owner.id or collection.status != "public":
            raise RuntimeError(
                f"Changed AMLR Collection governance for {name!r}; preserved."
            )
        return collection
    return glossary_service.create_glossary(
        GlossaryWrite(
            name=name,
            description=f"{marker}\n{DISCLAIMER}",
            domain_id=domain.id,
            glossary_owner_id=owner.id,
            is_collection=True,
            status="public",
            allow_incoming_cross_glossary_relationships=True,
            allow_outgoing_cross_glossary_relationships=True,
        ),
        db,
        owner,
        commit=False,
    )


def _native(
    db: Session, collection: Glossary, owner: User, concept: Concept
) -> tuple[BusinessTerm, bool]:
    identity = f"{SEED_KEY}/{concept.key}"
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
                BusinessTermRevisionProperty.value == identity,
            )
            .distinct()
        ).unique()
    )
    kind = "business_object" if concept.parent is None else "business_attribute"
    if matches:
        term = matches[0]
        if (
            len(matches) != 1
            or term.glossary_id != collection.id
            or term.is_imported
            or term.kind != kind
        ):
            raise RuntimeError(
                f"Conflicting AMLR concept identity {identity}; preserved."
            )
        if (
            term.archived
            or term.status != "published"
            or term.working_revision_id is not None
        ):
            raise RuntimeError(
                f"AMLR concept {identity} is archived or under review; preserved."
            )
        return term, False
    if (
        db.scalar(
            select(BusinessTerm.id).where(
                BusinessTerm.glossary_id == collection.id,
                BusinessTerm.name == concept.name,
            )
        )
        is not None
    ):
        raise RuntimeError(f"Unmarked AMLR namesake {concept.name!r}; preserved.")
    return term_service.create_term(
        db,
        BusinessTermCreate(
            glossary_id=collection.id,
            name=concept.name,
            definition=concept.definition,
            kind=kind,
            status="published",
            business_term_owner_id=owner.id,
            properties=[
                TermProperty(name=KEY_PROPERTY, value=identity),
                TermProperty(name="Source provenance", value=concept.source),
                TermProperty(name="Demo context", value=DISCLAIMER),
            ],
        ),
        owner,
        commit=False,
    ), True


def _relationships(
    db: Session,
    collection: Glossary,
    owner: User,
    records: dict[str, BusinessTerm],
    created: set[int],
    *,
    native: bool,
) -> None:
    # Create reviewable local assertions, never duplicate the original's semantic revision.
    type_service.add_starter_types(db, collection.id, owner, commit=False)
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
        if actual.state != "active" or any(
            getattr(actual, f) != getattr(default, f)
            for f in ("label", "inverse_label", "hierarchical", "acyclic", "allow_self")
        ):
            raise RuntimeError(
                f"Customized AMLR relationship type {collection.name}/{default.key}; preserved."
            )
    links: list[tuple[str, str, str]] = []
    for key in records:
        concept = CONCEPTS[key]
        if concept.parent is not None:
            parent = (
                concept.parent
                if native
                else (
                    "legal_entity"
                    if key in {"registration_number", "business_activity_code"}
                    else "customer"
                )
            )
            links.append((key, "part_of", parent))
        elif key != "customer":
            links.append((key, "related_to", "customer"))
    changed: dict[int, BusinessTerm] = {}
    for subject_key, predicate, target_key in links:
        subject = records[subject_key]
        if subject.id not in created:
            continue
        relationship_service.create_relationship(
            db,
            subject.id,
            RelationshipCreate(
                relationship_type_id=types[predicate].id,
                object_term_id=records[target_key].id,
            ),
            owner,
            commit=False,
        )
        changed[subject.id] = subject
    for subject in changed.values():
        assert subject.working_revision_id is not None
        term_service.publish_working_revision(
            db,
            subject.id,
            subject.working_revision_id,
            owner,
            subject.row_version,
            commit=False,
        )


def _references(
    db: Session,
    collection: Glossary,
    owner: User,
    country: str,
    originals: dict[str, BusinessTerm],
) -> tuple[dict[str, BusinessTerm], set[int]]:
    records: dict[str, BusinessTerm] = {}
    created: set[int] = set()
    db.flush()
    # Existing HTTP-facing reference services commit. Savepoint-bound sessions retain their
    # supported lifecycle without allowing those commits to escape the seed transaction.
    with Session(
        bind=db.connection(),
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as imports:
        actor = imports.get_one(User, owner.id)
        for key in ADOPTIONS[country]:
            original = originals[key]
            reference = imports.scalar(
                select(BusinessTerm).where(
                    BusinessTerm.glossary_id == collection.id,
                    BusinessTerm.referenced_business_concept_id == original.id,
                )
            )
            if reference is None:
                bind_audit_context(
                    imports, AuditContext.for_system("seed-loader", source="system")
                )
                reference = reference_service.create_reference(
                    imports, collection.id, original.id, actor
                )
                localized = LOCALIZATIONS[country].get(key)
                if localized is not None:
                    bind_audit_context(
                        imports, AuditContext.for_system("seed-loader", source="system")
                    )
                    reference = reference_service.update_definition(
                        imports,
                        reference.id,
                        localized["definition"],
                        actor,
                        reference.row_version,
                    )
                created.add(reference.id)
            identifier = reference.id
            records[key] = db.get_one(BusinessTerm, identifier)
    return records, created


def _owned[T: Base](
    db: Session,
    model: type[T],
    identity: ColumnElement[bool],
    values: dict[str, object],
) -> T:
    # Seed-owned implementation metadata is immutable on rerun; conflicting human edits abort safely.
    matches = list(db.scalars(select(model).where(identity)))
    if matches:
        if len(matches) != 1 or any(
            getattr(matches[0], k) != v for k, v in values.items()
        ):
            raise RuntimeError(
                f"Changed or ambiguous AMLR {model.__tablename__} identity; preserved."
            )
        return matches[0]
    row = model(**values)
    db.add(row)
    db.flush()
    return row


def _asset(
    db: Session,
    source: SourceSystem,
    asset_type: AssetType,
    identity: str,
    name: str,
    owner: User,
    contains: AssetRelationshipType,
    parent: Asset | None = None,
    data_type: str | None = None,
) -> Asset:
    qualified = f"amlr_demo://{source.code}/{identity}"
    asset = find_asset_by_source_identity(
        db, source.id, external_id=identity, external_qualified_name=qualified
    )
    if asset is not None:
        if (
            asset.asset_type_id != asset_type.id
            or asset.status != "active"
            or asset.external_qualified_name != qualified
            or (asset.metadata_json or {}).get("seed_key") != SEED_KEY
        ):
            raise RuntimeError(f"Changed AMLR Asset identity {qualified}; preserved.")
        # Older seed runs assigned the original owner at creation without retaining the date.
        if asset.data_owner_id == owner.id and asset.data_owner_since is None:
            stage_existing(db, asset)
            asset.data_owner_since = asset.created_at
        return asset
    asset = upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=asset_type,
        name=name,
        external_id=identity,
        external_qualified_name=qualified,
        description=DISCLAIMER,
        metadata_json={"seed_key": SEED_KEY},
    ).asset
    asset.data_owner_id = owner.id
    # Seeded ownership must include its start date so governance measurements can resolve it.
    asset.data_owner_since = datetime.now(UTC).replace(tzinfo=None)
    if data_type is not None:
        upsert_asset_attributes(
            db,
            asset,
            {
                "data_type": data_type,
                "native_type": "varchar(255)" if data_type == "string" else data_type,
            },
        )
    if parent is not None:
        upsert_asset_relationship(
            db, relationship_type=contains, source=parent, target=asset
        )
    return asset


def _implementation(
    db: Session,
    country: str,
    name: str,
    domain: Domain,
    owner: User,
    records: dict[str, BusinessTerm],
) -> tuple[LogicalDataModel, SourceSystem]:
    code = f"amlr-{country}"
    model = _owned(
        db,
        LogicalDataModel,
        or_(
            LogicalDataModel.code == code,
            (LogicalDataModel.external_source == SEED_KEY)
            & (LogicalDataModel.external_key == country),
        ),
        {
            "code": code,
            "name": f"{name} AMLR Implementation",
            "description": DISCLAIMER,
            "data_domain_id": domain.id,
            "status": "published",
            "version": "1.0",
            "external_source": SEED_KEY,
            "external_key": country,
        },
    )
    source = _owned(
        db,
        SourceSystem,
        or_(
            SourceSystem.code == code,
            SourceSystem.name == f"{name} AMLR Synthetic Source",
        ),
        {
            "code": code,
            "name": f"{name} AMLR Synthetic Source",
            "description": f"{COLLECTION_MARKER}\n{DISCLAIMER}",
            "source_type": "other",
            "environment": "demo",
            "data_domain_id": domain.id,
            "application_owner_id": owner.id,
            "is_active": True,
        },
    )
    types = {
        key: resolve_asset_type(db, key)
        for key in ("database", "schema", "table", "column")
    }
    contains = db.scalars(
        select(AssetRelationshipType).where(
            AssetRelationshipType.code == "contains",
            AssetRelationshipType.is_active.is_(True),
        )
    ).one()
    database = _asset(
        db,
        source,
        types["database"],
        "database",
        f"amlr_{country}_demo",
        owner,
        contains,
    )
    schema = _asset(
        db,
        source,
        types["schema"],
        "database/cdd",
        "customer_due_diligence",
        owner,
        contains,
        database,
    )
    entities: dict[str, LogicalEntity] = {}
    tables: dict[str, Asset] = {}
    logical_types: dict[str, LogicalDataType] = {}
    for key in ("customer", "legal_entity"):
        entity = _owned(
            db,
            LogicalEntity,
            (LogicalEntity.logical_data_model_id == model.id)
            & or_(LogicalEntity.code == key, LogicalEntity.external_key == key),
            {
                "logical_data_model_id": model.id,
                "code": key,
                "external_key": key,
                "name": f"{name} {CONCEPTS[key].name}",
                "definition": f"Synthetic local implementation of {CONCEPTS[key].name}.",
                "status": "published",
            },
        )
        entities[key] = entity
        _upsert(
            db,
            BusinessObjectLogicalEntityMapping,
            {"business_term_id": records[key].id, "logical_entity_id": entity.id},
            "EXACT",
            f"{code}/{key}",
        )
        table = _asset(
            db,
            source,
            types["table"],
            f"database/cdd/{key}",
            f"{country}_{key}",
            owner,
            contains,
            schema,
        )
        tables[key] = table
        _upsert(
            db,
            LogicalEntityAssetMapping,
            {"logical_entity_id": entity.id, "asset_id": table.id},
            "EXACT",
            f"{code}/{key}",
        )
    for key, reference in records.items():
        concept = CONCEPTS[key]
        state = coverage(country, key)
        if concept.parent is None or state == "adopted_only":
            continue
        parent_key = (
            "legal_entity"
            if key in {"registration_number", "business_activity_code"}
            else "customer"
        )
        entity = entities[parent_key]
        local_name = implementation_name(country, key)
        base_type = "string" if concept.data_type == "varchar" else concept.data_type
        if concept.data_type not in logical_types:
            logical_types[concept.data_type] = _owned(
                db,
                LogicalDataType,
                (LogicalDataType.logical_data_model_id == model.id)
                & or_(
                    LogicalDataType.code == concept.data_type,
                    LogicalDataType.external_key == concept.data_type,
                ),
                {
                    "logical_data_model_id": model.id,
                    "code": concept.data_type,
                    "external_key": concept.data_type,
                    "name": base_type.title(),
                    "description": DISCLAIMER,
                    "base_data_type": base_type,
                    "default_length": 255 if base_type == "string" else None,
                    "status": "published",
                },
            )
        data_type = logical_types[concept.data_type]
        attribute = _owned(
            db,
            LogicalAttribute,
            (LogicalAttribute.logical_entity_id == entity.id)
            & or_(LogicalAttribute.code == key, LogicalAttribute.external_key == key),
            {
                "logical_entity_id": entity.id,
                "logical_data_type_id": data_type.id,
                "code": key,
                "external_key": key,
                "name": local_name,
                "definition": f"Synthetic local implementation of {concept.name}.",
                "data_type": _native_type(data_type),
                "length": data_type.default_length,
                "status": "published",
            },
        )
        _upsert(
            db,
            BusinessAttributeLogicalAttributeMapping,
            {"business_term_id": reference.id, "logical_attribute_id": attribute.id},
            "EXACT",
            f"{code}/{key}",
        )
        if state == "complete":
            column = _asset(
                db,
                source,
                types["column"],
                f"database/cdd/{parent_key}/{key}",
                local_name,
                owner,
                contains,
                tables[parent_key],
                base_type,
            )
            _upsert(
                db,
                LogicalAttributeAssetMapping,
                {"logical_attribute_id": attribute.id, "asset_id": column.id},
                "EXACT",
                f"{code}/{key}",
            )
    return model, source


def seed(db: Session, *, dry_run: bool = False) -> SeedResult:
    """Keep the new portfolio atomic and additive, including reference-service savepoints."""
    if application_environment() == "PRODUCTION":
        raise RuntimeError("AMLR demo seed cannot run in production.")
    with db.begin() as transaction:
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        domain, owner = _authority(db, "Customer")
        collection = _collection(db, "AMLR", domain, owner)
        originals: dict[str, BusinessTerm] = {}
        created: set[int] = set()
        for concept in (*OBJECTS, *ATTRIBUTES):
            term, added = _native(db, collection, owner, concept)
            originals[concept.key] = term
            if added:
                created.add(term.id)
        _relationships(db, collection, owner, originals, created, native=True)
        summaries: list[CountrySummary] = []
        references_created = 0
        for country in COUNTRIES:
            domain, owner = _authority(db, country.name)
            local = _collection(db, f"{country.name} AMLR Adoption", domain, owner)
            records, added = _references(db, local, owner, country.key, originals)
            references_created += len(added)
            _relationships(db, local, owner, records, added, native=False)
            model, source = _implementation(
                db, country.key, country.name, domain, owner, records
            )
            summaries.append(
                CountrySummary(
                    country.name,
                    local.id,
                    len(records),
                    sum(bool(r.reference_definition) for r in records.values()),
                    sum(coverage(country.key, k) == "complete" for k in records),
                    sum(coverage(country.key, k) == "logical_only" for k in records),
                    sum(coverage(country.key, k) == "adopted_only" for k in records),
                    model.id,
                    source.id,
                )
            )
        db.flush()
        # Settle any repaired ownership evidence before committing the seed transaction.
        finalize_history_unit(db)
        result = SeedResult(
            dry_run,
            collection.id,
            {k: t.id for k, t in originals.items()},
            len(created),
            references_created,
            tuple(summaries),
        )
        if dry_run:
            transaction.rollback()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("AMLR demo seed cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    with SessionLocal() as db:
        result = seed(db, dry_run=args.dry_run)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
