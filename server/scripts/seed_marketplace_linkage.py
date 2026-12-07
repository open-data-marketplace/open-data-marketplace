"""Publish the Marketplace's own data management model over its scanned PostgreSQL Assets.

Run after demo seeding with the same DB_NAME and Source System code:

    uv run python -m scripts.seed_marketplace_linkage --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import BigInteger, Column, Integer, String, func, select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms import service as term_service
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, TermProperty
from app.connectors.postgresql.mapping import qualified_name
from app.core.config import application_environment
from app.core.database.base import Base
from app.core.database.migrations import require_current_revision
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
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.relationships import service as relationship_service
from app.relationships import type_service
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.schemas import RelationshipCreate
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import (
    apply_source_default_assignments,
    update_source_system,
)
from app.users.model import User
from scripts.reference_logical_data_models import (
    LogicalAttributeDefinition,
    LogicalDataModelDefinition,
    LogicalDataTypeDefinition,
    LogicalEntityDefinition,
    LogicalRelationshipDefinition,
)
from scripts.seed_bootstrap import ADMIN_USERNAME, LOCAL_SOURCE_CODE, local_connection
from scripts.seed_logical_data_models import (
    _resolve_attribute,
    _resolve_entity,
    _resolve_logical_relationship,
    _resolve_model,
    _resolve_type,
)
from scripts.seed_reference_data import DOMAINS
from scripts.seed_vertical_linkage import (
    _assert_containment,
    _assert_data_type,
    _asset,
    _upsert,
)

MODEL_CODE = "MARKETPLACE_APPLICATION"
COLLECTION_NAME = "Data Management"
SEED_KEY = "Marketplace data management seed key"
COLLECTION_DESCRIPTION = (
    "Business Objects and Attributes from the Marketplace domain glossary, linked to "
    "the Marketplace Application Logical Data Model and its scanned PostgreSQL Assets."
)


@dataclass(frozen=True)
class Subject:
    """Connect a glossary concept and its defining characteristics to the application design."""

    table: str
    name: str
    definition: str
    attributes: tuple[tuple[str, str, str], ...]


# Curate catalogue and governance concepts from GLOSSARY.md against the ORM mappings.
# Keep implementation machinery and sensitive configuration out of the business model.
SUBJECTS = (
    Subject(
        "domain",
        "Data Domain",
        "A governance scope for data that shares a common meaning or purpose.",
        (
            ("name", "Domain Name", "The name by which the governance scope is known."),
            (
                "parent_domain_id",
                "Parent Data Domain",
                "The optional broader governance scope in the domain hierarchy.",
            ),
        ),
    ),
    Subject(
        "glossary",
        "Business Glossary",
        "A collection of standardized concepts, definitions and relationships in a Data Domain.",
        (
            (
                "name",
                "Glossary Name",
                "The name used to discover the glossary or Collection.",
            ),
            (
                "domain_id",
                "Glossary Data Domain",
                "The Data Domain responsible for the glossary.",
            ),
        ),
    ),
    Subject(
        "business_term",
        "Business Term",
        "A governed vocabulary concept with a stable identity and revision history.",
        (
            (
                "glossary_id",
                "Term Glossary",
                "The glossary or Collection that contains the concept.",
            ),
            (
                "parent_id",
                "Parent Business Term",
                "The optional broader term in the same glossary's hierarchy.",
            ),
        ),
    ),
    Subject(
        "source_system",
        "Source System",
        "A configured platform from which technical Assets originate.",
        (
            (
                "code",
                "Source System Code",
                "The unique code that identifies the Source System.",
            ),
            (
                "data_domain_id",
                "Source Default Data Domain",
                "The default Data Domain for Assets from the source when applicable. An empty value denotes an Enterprise Shared Capability.",
            ),
        ),
    ),
    Subject(
        "asset",
        "Data Asset",
        "A catalogued technical resource, such as a database, table or column.",
        (
            ("name", "Asset Name", "The name of the technical resource."),
            (
                "source_system_id",
                "Asset Source System",
                "The Source System from which the technical resource originates, when recorded.",
            ),
            (
                "effective_data_domain_id",
                "Effective Asset Data Domain",
                "The resolved governance assignment used for filtering, reporting and permissions.",
            ),
        ),
    ),
    Subject(
        "data_product",
        "Data Product",
        "A discoverable collection of Data Assets for consumers.",
        (
            ("name", "Product Name", "The name used to discover the Data Product."),
            (
                "domain_id",
                "Product Data Domain",
                "The Data Domain accountable for the Data Product.",
            ),
        ),
    ),
    Subject(
        "data_product_asset",
        "Data Product Asset Association",
        "A curated link between a Data Product and a technical Asset.",
        (
            (
                "data_product_id",
                "Membership Data Product",
                "The Data Product with the explicit Asset membership.",
            ),
            (
                "asset_id",
                "Membership Data Asset",
                "The technical Asset explicitly included in the Data Product.",
            ),
        ),
    ),
    Subject(
        "data_issue",
        "Data Issue",
        "A shared, versioned record of a data concern accountable to one Data Domain.",
        (
            ("title", "Issue Title", "A concise description of the data concern."),
            (
                "data_domain_id",
                "Issue Data Domain",
                "The Data Domain accountable for handling the concern.",
            ),
        ),
    ),
)

TYPES = (
    LogicalDataTypeDefinition(
        "IDENTIFIER",
        "Identifier",
        "A reference to a stable Marketplace record.",
        "integer",
    ),
    LogicalDataTypeDefinition(
        "LARGE_IDENTIFIER",
        "Large Identifier",
        "A reference to a record with a 64-bit identifier.",
        "bigint",
    ),
    LogicalDataTypeDefinition(
        "TEXT",
        "Text",
        "The name or code used to describe or identify a record.",
        "character varying",
    ),
)


def _source(db: Session, code: str, schema: str) -> SourceSystem:
    # Restrict assignment to the Source System registered by the local PostgreSQL bootstrap.
    source = db.scalars(
        select(SourceSystem)
        .where(SourceSystem.code == code)
        .with_for_update(of=SourceSystem)
    ).one_or_none()
    expected = local_connection(schema_name=schema)
    connection = source.connection if source is not None else None
    if (
        source is None
        or not source.is_active
        or source.source_type != "postgresql"
        or connection is None
        or not connection.is_enabled
        or (
            connection.connector_type,
            connection.host,
            connection.port,
            connection.database_name,
        )
        != (
            expected.connector_type,
            expected.host,
            expected.port,
            expected.database_name,
        )
    ):
        raise RuntimeError(
            "Run reference demo discovery for the configured local PostgreSQL source first."
        )
    return source


def _collection(db: Session, domain: Domain, actor: User) -> Glossary:
    # Keep the application model independent of the existing IT Business Model Collection.
    existing = db.scalars(
        select(Glossary).where(
            Glossary.domain_id == domain.id, Glossary.name == COLLECTION_NAME
        )
    ).one_or_none()
    if existing is not None:
        if not existing.is_collection or existing.description != COLLECTION_DESCRIPTION:
            raise RuntimeError(f"Conflicting Collection {COLLECTION_NAME!r}.")
        return existing
    return glossary_service.create_glossary(
        GlossaryWrite(
            name=COLLECTION_NAME,
            description=COLLECTION_DESCRIPTION,
            domain_id=domain.id,
            glossary_owner_id=domain.functional_owner_id,
            is_collection=True,
        ),
        db,
        actor,
        commit=False,
    )


def _term(
    db: Session,
    collection: Glossary,
    actor: User,
    key: str,
    name: str,
    definition: str,
    *,
    kind: Literal["business_object", "business_attribute"] = "business_object",
) -> BusinessTerm:
    # Identify seed concepts by their revision history and preserve existing editorial work.
    existing = (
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
                BusinessTermRevisionProperty.name == SEED_KEY,
                BusinessTermRevisionProperty.value == key,
            )
            .distinct()
        )
        .unique()
        .one_or_none()
    )
    if existing is not None:
        if (
            existing.glossary_id != collection.id
            or existing.kind != kind
            or existing.archived
            or not existing.current
            or existing.published_revision_id is None
        ):
            raise RuntimeError(f"Unavailable published Business concept {key!r}.")
        return existing
    if (
        db.scalar(
            select(BusinessTerm.id).where(
                BusinessTerm.glossary_id == collection.id, BusinessTerm.name == name
            )
        )
        is not None
    ):
        raise RuntimeError(
            f"Unmarked Business concept {name!r} in {COLLECTION_NAME!r}."
        )
    return term_service.create_term(
        db,
        BusinessTermCreate(
            glossary_id=collection.id,
            name=name,
            definition=definition,
            kind=kind,
            status="published",
            business_term_owner_id=collection.glossary_owner_id,
            properties=[TermProperty(name=SEED_KEY, value=key)],
        ),
        actor,
        commit=False,
    )


def _part_of(
    db: Session,
    actor: User,
    predicate: RelationshipType,
    child: BusinessTerm,
    parent: BusinessTerm,
) -> None:
    # Publish the Business Attribute's membership through the existing revision workflow.
    existing = db.scalars(
        select(BusinessTermRelationship).where(
            BusinessTermRelationship.subject_term_id == child.id,
            BusinessTermRelationship.relationship_type_id == predicate.id,
            BusinessTermRelationship.object_term_id == parent.id,
            BusinessTermRelationship.state == "published",
        )
    ).one_or_none()
    if existing is not None and not existing.pending_retirement:
        return
    if child.working_revision_id is not None or existing is not None:
        raise RuntimeError(
            f"Pending Business Attribute relationship review for {child.name!r}."
        )
    relationship_service.create_relationship(
        db,
        child.id,
        RelationshipCreate(relationship_type_id=predicate.id, object_term_id=parent.id),
        actor,
        commit=False,
    )
    assert child.working_revision_id is not None
    term_service.publish_working_revision(
        db, child.id, child.working_revision_id, actor, child.row_version, commit=False
    )


def _physical(
    db: Session,
    source: SourceSystem,
    level: str,
    *parts: str,
) -> Asset:
    # Bind only active, discovered Assets in the exact local database and application schema.
    locator = qualified_name(source.code, *parts)
    asset = _asset(db, source, locator, level)
    if asset is None or asset.origin != "discovered":
        raise RuntimeError(
            f"Missing discovered {level} {locator!r}. Run the bootstrap scan first."
        )
    return asset


def _attribute(
    column: Column[object], name: str, definition: str
) -> LogicalAttributeDefinition:
    # Read identifier and optionality rules from the same schema declarations the application uses.
    if isinstance(column.type, BigInteger):
        type_code = "LARGE_IDENTIFIER"
    elif isinstance(column.type, Integer):
        type_code = "IDENTIFIER"
    elif isinstance(column.type, String):
        type_code = "TEXT"
    else:
        raise RuntimeError(f"Unsupported Marketplace logical type for {column}.")
    return LogicalAttributeDefinition(
        name,
        column.name,
        definition,
        type_code,
        is_mandatory=not column.nullable,
        is_primary_identifier=column.primary_key,
        is_foreign_identifier=not column.primary_key and bool(column.foreign_keys),
    )


def _relationships(
    db: Session,
    model: LogicalDataModel,
    entities: dict[str, LogicalEntity],
    attributes: dict[tuple[str, str, str], LogicalAttribute],
) -> None:
    # Use declared foreign keys, including self-references, to draw the actual logical relationships.
    for _, table, field in attributes:
        column = Base.metadata.tables[table].c[field]
        # Product membership uses composite database constraints to enforce the family boundary.
        targets = {
            (fk.column.table.name, fk.column.name)
            for fk in column.foreign_keys
            if (MODEL_CODE, fk.column.table.name, fk.column.name) in attributes
        }
        for target, target_field in sorted(targets):
            definition = LogicalRelationshipDefinition(
                MODEL_CODE,
                table,
                MODEL_CODE,
                target,
                attributes[MODEL_CODE, table, field].name,
                "Referenced by",
                f"{entities[table].name} references {entities[target].name} through {attributes[MODEL_CODE, table, field].name}.",
                source_cardinality="ZERO_OR_MANY",
                target_cardinality="ZERO_OR_ONE" if column.nullable else "EXACTLY_ONE",
                source_attribute_code=field,
                target_attribute_code=target_field,
            )
            _resolve_logical_relationship(
                db, model, entities[table], entities[target], definition, attributes
            )


def seed(db: Session, source_code: str = LOCAL_SOURCE_CODE) -> None:
    # Resolve the bootstrap registration and IT governance before creating any representations.
    database = db.scalar(select(func.current_database()))
    schema = db.scalar(select(func.current_schema()))
    if not isinstance(database, str) or not isinstance(schema, str):
        raise RuntimeError(
            "The local PostgreSQL database and schema must be configured."
        )
    namespace = (database, schema)
    source = _source(db, source_code, schema)
    domain = db.scalars(
        select(Domain).where(
            Domain.name == next(item.name for item in DOMAINS if item.key == "it"),
            Domain.parent_domain_id.is_(None),
        )
    ).one()
    actor = db.scalars(select(User).where(User.username == ADMIN_USERNAME)).one()
    bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))

    # Apply the normal Source System default so rerun scans retain IT ownership.
    with source_execution_lock(db, source.id):
        root = _physical(db, source, "database", database)
        schema_asset = _physical(db, source, "schema", *namespace)
        _assert_containment(db, root, schema_asset)
        if source.data_domain_id is None:
            update_source_system(
                source.id,
                SourceSystemUpdate(data_domain_id=domain.id),
                db,
                actor,
                commit=False,
            )
            apply_source_default_assignments(db, source)
        elif source.data_domain_id != domain.id:
            raise RuntimeError(
                "The local Marketplace Source System already belongs to another Data Domain."
            )

        if any(
            asset.effective_domain_id != domain.id for asset in (root, schema_asset)
        ):
            raise RuntimeError(
                "Expected IT ownership for the local Marketplace database and schema."
            )

        # Create the Collection and model once, then connect every declared concept end to end.
        collection = _collection(db, domain, actor)
        type_service.add_starter_types(db, collection.id, actor, commit=False)
        predicate = db.scalars(
            select(RelationshipType).where(
                RelationshipType.glossary_id == collection.id,
                RelationshipType.key == "part_of",
                RelationshipType.state == "active",
            )
        ).one()
        model, created = _resolve_model(
            db,
            LogicalDataModelDefinition(
                "Marketplace Application",
                MODEL_CODE,
                "Core Marketplace catalogue and governance concepts grounded in the application design.",
                "1.0",
                TYPES,
                (),
            ),
        )
        if created:
            model.data_domain_id = domain.id
        elif model.data_domain_id != domain.id:
            raise RuntimeError(
                "The Marketplace logical model has a conflicting Data Domain."
            )
        types = {
            definition.code: _resolve_type(db, model.id, MODEL_CODE, definition)[0]
            for definition in TYPES
        }
        entities: dict[str, LogicalEntity] = {}
        attributes: dict[tuple[str, str, str], LogicalAttribute] = {}

        for ordinal, subject in enumerate(SUBJECTS):
            table = _physical(db, source, "table", *namespace, subject.table)
            _assert_containment(db, schema_asset, table)
            if table.effective_domain_id != domain.id:
                raise RuntimeError(
                    f"Expected IT ownership for {table.external_qualified_name}."
                )
            columns = Base.metadata.tables[subject.table].c
            definition = LogicalEntityDefinition(
                subject.name, subject.table, subject.definition, ()
            )
            entity, _ = _resolve_entity(db, model.id, MODEL_CODE, definition, ordinal)
            entities[subject.table] = entity
            business_object = _term(
                db, collection, actor, subject.table, subject.name, subject.definition
            )
            db.flush()
            _upsert(
                db,
                BusinessObjectLogicalEntityMapping,
                {
                    "business_term_id": business_object.id,
                    "logical_entity_id": entity.id,
                },
                "EXACT",
                subject.table,
            )
            _upsert(
                db,
                LogicalEntityAssetMapping,
                {"logical_entity_id": entity.id, "asset_id": table.id},
                "EXACT",
                subject.table,
            )

            # Carry the technical identifier into the logical model and publish the glossary characteristics.
            fields = (
                (
                    "id",
                    f"{subject.name} Identifier",
                    f"The stable identifier of the {subject.name}.",
                ),
                *subject.attributes,
            )
            for position, (field, name, description) in enumerate(fields):
                key = f"{subject.table}.{field}"
                physical = _physical(
                    db, source, "column", *namespace, subject.table, field
                )
                _assert_containment(db, table, physical)
                if physical.effective_domain_id != domain.id:
                    raise RuntimeError(
                        f"Expected IT ownership for {physical.external_qualified_name}."
                    )
                spec = _attribute(columns[field], name, description)
                attribute, _ = _resolve_attribute(
                    db,
                    entity,
                    MODEL_CODE,
                    definition,
                    spec,
                    types[spec.type_code],
                    position,
                )
                attributes[MODEL_CODE, subject.table, field] = attribute
                _assert_data_type(db, attribute, physical)
                concept = _term(
                    db,
                    collection,
                    actor,
                    key,
                    name,
                    description,
                    kind="business_attribute",
                )
                _part_of(db, actor, predicate, concept, business_object)
                db.flush()
                _upsert(
                    db,
                    BusinessAttributeLogicalAttributeMapping,
                    {
                        "business_term_id": concept.id,
                        "logical_attribute_id": attribute.id,
                    },
                    "EXACT",
                    key,
                )
                _upsert(
                    db,
                    LogicalAttributeAssetMapping,
                    {"logical_attribute_id": attribute.id, "asset_id": physical.id},
                    "EXACT",
                    key,
                )
        _relationships(db, model, entities, attributes)
        # Keep the execution fence through the commit that publishes all three layers.
        db.commit()


def main() -> None:
    # Match the other demo overlays' explicit database acknowledgement and transaction boundary.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--source-system-code", default=LOCAL_SOURCE_CODE)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Marketplace linkage demo seed cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit("Re-run with --confirm to publish the Marketplace linkage.")
    require_current_revision()
    with SessionLocal.begin() as db:
        seed(db, args.source_system_code)
    print("Marketplace application linkage published in Information Technology.")


if __name__ == "__main__":
    main()
