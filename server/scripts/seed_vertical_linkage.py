"""Add curated vertical mappings after all catalogue seeds, without creating metadata."""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict, dataclass

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.default_metamodel import CONTAINS_CODE
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
    LogicalMappingType,
)
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.source_systems.model import SourceSystem
from scripts.demo_architecture_coverage import (
    DomainArchitectureCoverage,
    calculate_domain_coverage,
)
from scripts.reference_business_layer import MODELS as BUSINESS_MODELS
from scripts.reference_logical_data_models import MODELS as LOGICAL_MODELS
from scripts.reference_vertical_linkage import VERTICAL_LINKS
from scripts.seed_application_domains_and_daps import DEFINITIONS as DAPS
from scripts.seed_business_layer import KEY_PROPERTY, SEED_KEY
from scripts.seed_dap_technical_assets import DOMAIN_ASSETS, _qualified_name
from scripts.seed_reference_data import DOMAINS

logger = logging.getLogger(__name__)
type Mapping = (
    BusinessObjectLogicalEntityMapping
    | BusinessAttributeLogicalAttributeMapping
    | LogicalEntityAssetMapping
    | LogicalAttributeAssetMapping
)


@dataclass(frozen=True)
class DomainCoverage:
    domain: str
    object_mappings: int
    attribute_mappings: int
    entity_asset_mappings: int
    attribute_asset_mappings: int
    complete_objects: int
    complete_attributes: int
    objects_with_three_attribute_chains: int
    objects_without_logical_mapping: tuple[str, ...]
    attributes_without_logical_mapping: tuple[str, ...]
    entities_without_physical_implementation: tuple[str, ...]
    attributes_without_physical_implementation: tuple[str, ...]
    source_systems: tuple[str, ...]
    cross_domain_implementations: tuple[str, ...]
    cross_source_system_implementations: tuple[str, ...]
    gaps: tuple[str, ...]


@dataclass(frozen=True)
class SeedResult:
    dry_run: bool
    minimum_met: bool
    mappings_created: dict[str, int]
    domains: tuple[DomainCoverage, ...]
    architecture: tuple[DomainArchitectureCoverage, ...] = ()


class CoverageError(RuntimeError):
    """Expose the complete failed coverage report while the transaction rolls back."""

    def __init__(self, result: SeedResult) -> None:
        self.result = result
        super().__init__(
            "Vertical linkage minimum not met (80% logical and complete-chain coverage per "
            "Data Domain). Strict seed execution rolls back its mappings. Missing prerequisite metadata must "
            "be supplied separately, or explicitly acknowledge --allow-partial.\n"
            + json.dumps(asdict(result), indent=2)
        )


def _upsert(
    db: Session,
    model: type[Mapping],
    values: dict[str, int],
    mapping_type: LogicalMappingType,
    context: str,
) -> bool:
    """Reuse identical assertions and refuse to overwrite a steward's type or retirement."""
    existing = db.scalar(
        select(model).where(*(getattr(model, k) == v for k, v in values.items()))
    )
    if existing is not None:
        if existing.status != "active" or existing.mapping_type != mapping_type:
            raise RuntimeError(
                f"Mapping conflict {context}: existing {existing.mapping_type}/"
                f"{existing.status}, expected {mapping_type}/active; preserved."
            )
        return False
    db.add(model(**values, mapping_type=mapping_type, status="active"))
    return True


def _business_records(
    db: Session, domains: dict[str, Domain]
) -> dict[tuple[str, str], BusinessTerm]:
    """Resolve immutable Business Layer seed keys and validate their current governance context."""
    rows = (
        db.execute(
            select(BusinessTerm, BusinessTermRevisionProperty.value)
            .join(
                BusinessTermRevision,
                BusinessTermRevision.business_term_id == BusinessTerm.id,
            )
            .join(
                BusinessTermRevisionProperty,
                BusinessTermRevisionProperty.revision_id == BusinessTermRevision.id,
            )
            .where(BusinessTermRevisionProperty.name == KEY_PROPERTY)
        )
        .unique()
        .all()
    )
    by_key: dict[str, dict[int, BusinessTerm]] = {}
    for term, value in rows:
        by_key.setdefault(value, {})[term.id] = term
    records: dict[tuple[str, str], BusinessTerm] = {}
    for definition in BUSINESS_MODELS:
        for item, kind in (
            *((o, "business_object") for o in definition.objects),
            *((a, "business_attribute") for a in definition.attributes),
        ):
            key = f"{SEED_KEY}/{definition.domain_key}/{kind}/{item.key}"
            candidates = list(by_key.get(key, {}).values())
            if len(candidates) != 1:
                raise RuntimeError(
                    f"Required Business Layer identity {key}: found {len(candidates)}."
                )
            term = candidates[0]
            collection = db.get(Glossary, term.glossary_id)
            if (
                collection is None
                or not collection.is_collection
                or collection.domain_id != domains[definition.domain_key].id
                or term.kind != kind
                or term.archived
                or not term.current
                or term.published_revision_id is None
                or term.status != "published"
            ):
                raise RuntimeError(
                    f"Ineligible or moved Business Layer identity {key}."
                )
            records[(definition.domain_key, item.key)] = term
    return records


def _assert_parent(db: Session, attribute: BusinessTerm, parent: BusinessTerm) -> None:
    """Require the published Attribute part-of Object assertion used by the Business Layer."""
    relationship = db.scalar(
        select(BusinessTermRelationship.id)
        .join(
            RelationshipType,
            RelationshipType.id == BusinessTermRelationship.relationship_type_id,
        )
        .where(
            BusinessTermRelationship.subject_term_id == attribute.id,
            BusinessTermRelationship.object_term_id == parent.id,
            BusinessTermRelationship.owning_glossary_id == parent.glossary_id,
            BusinessTermRelationship.state == "published",
            BusinessTermRelationship.pending_retirement.is_(False),
            RelationshipType.key == "part_of",
            RelationshipType.state == "active",
        )
    )
    if relationship is None:
        raise RuntimeError(
            f"Missing published part_of: {attribute.name} / {parent.name}."
        )


def _asset(
    db: Session, source: SourceSystem, qualified_name: str, type_code: str
) -> Asset | None:
    """Resolve exact qualified identities; a wrong level is corruption, not an optional gap."""
    candidates = list(
        db.scalars(
            select(Asset).where(
                Asset.source_system_id == source.id,
                Asset.external_qualified_name == qualified_name,
            )
        )
    )
    if len(candidates) > 1:
        raise RuntimeError(
            f"Ambiguous physical Asset identity {source.code}/{qualified_name}."
        )
    if not candidates:
        return None
    asset = candidates[0]
    asset_type = db.get(AssetType, asset.asset_type_id)
    if asset_type is None or asset_type.code != type_code:
        raise RuntimeError(
            f"Wrong Asset level for {qualified_name}; expected {type_code}."
        )
    if not asset_type.is_active or asset.status != "active":
        raise RuntimeError(f"Ineligible physical Asset {qualified_name}.")
    return asset


def _assert_containment(db: Session, table: Asset, column: Asset) -> None:
    """Keep every physical attribute implementation under its declared table and Source System."""
    relationship = db.scalar(
        select(AssetRelationship.id)
        .join(AssetRelationshipType)
        .where(
            AssetRelationship.source_asset_id == table.id,
            AssetRelationship.target_asset_id == column.id,
            AssetRelationshipType.code == CONTAINS_CODE,
            AssetRelationshipType.is_active.is_(True),
        )
    )
    if relationship is None or table.source_system_id != column.source_system_id:
        raise RuntimeError(
            f"Missing same-source table-column containment: "
            f"{table.external_qualified_name} / {column.external_qualified_name}."
        )


def _assert_data_type(db: Session, attribute: LogicalAttribute, column: Asset) -> None:
    """Reject physical implementations whose recorded value types cannot represent the concept."""
    data_type = db.get(LogicalDataType, attribute.logical_data_type_id)
    physical_type = db.scalars(
        select(AssetAttributeValue.value_string)
        .join(
            AssetAttributeType,
            AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
        )
        .where(
            AssetAttributeValue.asset_id == column.id,
            AssetAttributeType.code == "data_type",
            AssetAttributeType.is_active.is_(True),
        )
    ).one_or_none()
    if data_type is None or physical_type != data_type.base_data_type:
        raise RuntimeError(
            f"Incompatible or missing data types: {attribute.code} / "
            f"{column.external_qualified_name} ({physical_type})."
        )


def validate_definitions() -> None:
    """Ensure every curated identity exists in prerequisite definitions at the correct semantic level."""
    identities: set[tuple[str, str, str, str]] = set()
    for link in VERTICAL_LINKS:
        identity = (link.domain_key, link.object_key, link.model_code, link.entity_code)
        if identity in identities:
            raise RuntimeError(f"Duplicate curated Business Object {identity}.")
        identities.add(identity)
        business = next(m for m in BUSINESS_MODELS if m.domain_key == link.domain_key)
        if link.object_key not in {o.key for o in business.objects}:
            raise RuntimeError(f"Unknown curated Business Object {identity}.")
        model = next(m for m in LOGICAL_MODELS if m.code == link.model_code)
        entity = next(e for e in model.entities if e.code == link.entity_code)
        attribute_keys: set[str] = set()
        for attribute in link.attributes:
            if (
                attribute.business_key in attribute_keys
                or not any(
                    a.key == attribute.business_key and a.object_key == link.object_key
                    for a in business.attributes
                )
                or attribute.logical_code not in {a.code for a in entity.attributes}
            ):
                raise RuntimeError(f"Invalid curated Attribute {identity}/{attribute}.")
            attribute_keys.add(attribute.business_key)
        if not link.implementations or (
            link.mapping_type != "EXACT" and not link.rationale
        ):
            raise RuntimeError(
                f"Missing physical context or mapping rationale for {identity}."
            )
        for implementation in link.implementations:
            if (implementation.model_code, implementation.entity_code) != (
                link.model_code,
                link.entity_code,
            ):
                raise RuntimeError(f"Wrong physical Entity context for {identity}.")
            dap = next(d for d in DAPS if d.domain_key == implementation.domain_key)
            physical = next(d for d in DOMAIN_ASSETS if d.domain_key == dap.domain_key)
            if implementation.table_name not in {t.name for t in physical.tables}:
                raise RuntimeError(f"Unknown physical Table for {identity}.")


def _assert_direct_paths(
    db: Session, term: BusinessTerm, assets: set[int], context: str
) -> None:
    """Reject contradictory direct evidence without deleting or changing existing assertions."""
    direct = set(
        db.scalars(
            select(BusinessTermAssetMapping.asset_id).where(
                BusinessTermAssetMapping.business_term_id == term.id
            )
        )
    )
    if direct and not direct <= assets:
        raise RuntimeError(
            f"Direct BusinessTermAssetMapping conflict {context}: "
            f"Asset IDs {sorted(direct - assets)} are outside the curated vertical path; preserved."
        )


def validate_coverage(result: SeedResult) -> None:
    """Enforce the requested minimum independently of partial-overlay execution."""
    if not result.minimum_met:
        raise CoverageError(result)


def seed(
    db: Session, *, allow_partial: bool = False, dry_run: bool = False
) -> SeedResult:
    """Resolve and add all valid chains in one shared-session transaction, or roll back everything."""
    if application_environment() == "PRODUCTION":
        raise RuntimeError("Vertical linkage demo seed cannot run in production.")
    validate_definitions()
    created = {"objects": 0, "attributes": 0, "entities": 0, "columns": 0}
    reports: list[DomainCoverage] = []
    with db.begin() as transaction:
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        domains: dict[str, Domain] = {}
        for definition in DOMAINS:
            domain = db.scalars(
                select(Domain)
                .where(Domain.name == definition.name)
                .with_for_update(of=Domain)
            ).one_or_none()
            if domain is None:
                raise RuntimeError(
                    f"Required Data Domain {definition.name} is missing."
                )
            domains[definition.key] = domain
        records = _business_records(db, domains)

        for business_model in BUSINESS_MODELS:
            domain = domains[business_model.domain_key]
            links = [
                p for p in VERTICAL_LINKS if p.domain_key == business_model.domain_key
            ]
            objects: set[int] = set()
            attributes: set[int] = set()
            entity_pairs: set[tuple[int, int]] = set()
            column_pairs: set[tuple[int, int]] = set()
            complete_objects: set[int] = set()
            complete_attributes: set[int] = set()
            rich_objects: set[int] = set()
            missing_entities: set[str] = set()
            missing_attributes: set[str] = set()
            sources: set[str] = set()
            cross_domain: set[str] = set()
            gaps: list[str] = []
            direct_paths: dict[int, tuple[BusinessTerm, set[int]]] = {}
            for link in links:
                context = f"{domain.name}/{records[(link.domain_key, link.object_key)].name}/{link.model_code}.{link.entity_code}"
                model = db.scalars(
                    select(LogicalDataModel).where(
                        LogicalDataModel.code == link.model_code,
                        LogicalDataModel.status == "published",
                    )
                ).one_or_none()
                entity = (
                    db.scalars(
                        select(LogicalEntity).where(
                            LogicalEntity.logical_data_model_id == model.id,
                            LogicalEntity.code == link.entity_code,
                            LogicalEntity.status == "published",
                        )
                    ).one_or_none()
                    if model
                    else None
                )
                if entity is None:
                    raise RuntimeError(f"Required Logical Entity missing: {context}.")
                term = records[(link.domain_key, link.object_key)]
                created["objects"] += _upsert(
                    db,
                    BusinessObjectLogicalEntityMapping,
                    {"business_term_id": term.id, "logical_entity_id": entity.id},
                    link.mapping_type,
                    context,
                )
                objects.add(term.id)
                logical_attributes: dict[str, LogicalAttribute] = {}
                for attribute_link in link.attributes:
                    attribute = db.scalars(
                        select(LogicalAttribute).where(
                            LogicalAttribute.logical_entity_id == entity.id,
                            LogicalAttribute.code == attribute_link.logical_code,
                            LogicalAttribute.status == "published",
                        )
                    ).one_or_none()
                    if attribute is None:
                        raise RuntimeError(
                            f"Required Logical Attribute missing: {context}.{attribute_link.logical_code}."
                        )
                    business_attribute = records[
                        (link.domain_key, attribute_link.business_key)
                    ]
                    _assert_parent(db, business_attribute, term)
                    logical_attributes[attribute_link.logical_code] = attribute
                    created["attributes"] += _upsert(
                        db,
                        BusinessAttributeLogicalAttributeMapping,
                        {
                            "business_term_id": business_attribute.id,
                            "logical_attribute_id": attribute.id,
                        },
                        attribute_link.mapping_type,
                        f"{context}/{business_attribute.name}",
                    )
                    attributes.add(business_attribute.id)

                table_ids: set[int] = set()
                attribute_targets: dict[str, set[int]] = {
                    a.logical_code: set() for a in link.attributes
                }
                for implementation in link.implementations:
                    source = db.scalars(
                        select(SourceSystem).where(
                            SourceSystem.code == implementation.source_system_code,
                            SourceSystem.is_active.is_(True),
                        )
                    ).one_or_none()
                    if source is None:
                        raise RuntimeError(
                            f"Required Source System missing: {context}/{implementation.source_system_code}."
                        )
                    dap = next(
                        d for d in DAPS if d.domain_key == implementation.domain_key
                    )
                    physical_domain = next(
                        d for d in DOMAIN_ASSETS if d.domain_key == dap.domain_key
                    )
                    if source.source_type != "databricks_unity_catalog":
                        raise RuntimeError(
                            f"Source System governance changed: {context}/{source.code}."
                        )
                    table_definition = next(
                        t
                        for t in physical_domain.tables
                        if t.name == implementation.table_name
                    )
                    qualified_name = _qualified_name(
                        source.code,
                        physical_domain.catalog_name,
                        physical_domain.schemas[table_definition.schema_index],
                        table_definition.name,
                    )
                    table = _asset(db, source, qualified_name, "table")
                    if table is None:
                        gaps.append(f"{context}: missing table {qualified_name}")
                        continue
                    sources.add(source.code)
                    if table.effective_domain_id != domain.id:
                        cross_domain.add(f"{context} -> {qualified_name}")
                    created["entities"] += _upsert(
                        db,
                        LogicalEntityAssetMapping,
                        {"logical_entity_id": entity.id, "asset_id": table.id},
                        TypeAdapter(LogicalMappingType).validate_python(
                            implementation.mapping_type
                        ),
                        f"{context}/{qualified_name}",
                    )
                    entity_pairs.add((entity.id, table.id))
                    table_ids.add(table.id)
                    for physical_attribute in implementation.attributes:
                        if (
                            physical_attribute.logical_attribute_code
                            not in logical_attributes
                        ):
                            continue
                        attribute = logical_attributes[
                            physical_attribute.logical_attribute_code
                        ]
                        column_name = (
                            qualified_name
                            + "/"
                            + physical_attribute.physical_attribute_name
                        )
                        column = _asset(db, source, column_name, "column")
                        if column is None:
                            gaps.append(
                                f"{context}.{attribute.code}: missing column {column_name}"
                            )
                            continue
                        _assert_containment(db, table, column)
                        _assert_data_type(db, attribute, column)
                        attribute_link = next(
                            a
                            for a in link.attributes
                            if a.logical_code == attribute.code
                        )
                        created["columns"] += _upsert(
                            db,
                            LogicalAttributeAssetMapping,
                            {
                                "logical_attribute_id": attribute.id,
                                "asset_id": column.id,
                            },
                            attribute_link.physical_mapping_type,
                            f"{context}.{attribute.code}/{column_name}",
                        )
                        column_pairs.add((attribute.id, column.id))
                        attribute_targets[attribute.code].add(column.id)
                direct_paths.setdefault(term.id, (term, set()))[1].update(table_ids)
                if table_ids:
                    complete_objects.add(term.id)
                else:
                    missing_entities.add(context)
                object_attribute_count = 0
                for attribute_link in link.attributes:
                    business_attribute = records[
                        (link.domain_key, attribute_link.business_key)
                    ]
                    targets = attribute_targets[attribute_link.logical_code]
                    direct_paths.setdefault(
                        business_attribute.id, (business_attribute, set())
                    )[1].update(targets)
                    if targets:
                        complete_attributes.add(business_attribute.id)
                        object_attribute_count += 1
                    else:
                        missing_attributes.add(
                            f"{business_attribute.name} -> {link.model_code}.{link.entity_code}.{attribute_link.logical_code}"
                        )
                        gaps.append(
                            f"{context}/{business_attribute.name}: no curated compatible column for "
                            f"{attribute_link.logical_code} in "
                            + ", ".join(
                                f"{p.source_system_code}/{p.table_name}"
                                for p in link.implementations
                            )
                        )
                if object_attribute_count >= 3:
                    rich_objects.add(term.id)
                db.flush()
            # A shared interpretation and a domain projection are both valid explicit evidence paths.
            for record, targets in direct_paths.values():
                _assert_direct_paths(
                    db, record, targets, f"{domain.name}/{record.name}"
                )
            unmapped_objects = tuple(
                o.name
                for o in business_model.objects
                if records[(business_model.domain_key, o.key)].id not in objects
            )
            unmapped_attributes = tuple(
                a.name
                for a in business_model.attributes
                if records[(business_model.domain_key, a.key)].id not in attributes
            )
            gaps.extend(
                f"{domain.name}/{name}: no semantically corresponding Logical Entity in the available logical models"
                for name in unmapped_objects
            )
            gaps.extend(
                f"{domain.name}/{name}: no compatible Logical Attribute in its Object context"
                for name in unmapped_attributes
            )
            # Shared logical concepts may have implementations outside this Object's curated source.
            entity_sources: dict[str, set[str]] = {}
            for entity_code, source_code in db.execute(
                select(LogicalEntity.code, SourceSystem.code)
                .join(
                    LogicalEntityAssetMapping,
                    LogicalEntityAssetMapping.logical_entity_id == LogicalEntity.id,
                )
                .join(Asset, Asset.id == LogicalEntityAssetMapping.asset_id)
                .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
                .where(
                    LogicalEntity.id.in_({entity_id for entity_id, _ in entity_pairs}),
                    LogicalEntityAssetMapping.status == "active",
                    Asset.status == "active",
                    SourceSystem.is_active.is_(True),
                )
            ):
                entity_sources.setdefault(entity_code, set()).add(source_code)
            reports.append(
                DomainCoverage(
                    domain.name,
                    len(objects),
                    len(attributes),
                    len(entity_pairs),
                    len(column_pairs),
                    len(complete_objects),
                    len(complete_attributes),
                    len(rich_objects),
                    unmapped_objects,
                    unmapped_attributes,
                    tuple(sorted(missing_entities)),
                    tuple(sorted(missing_attributes)),
                    tuple(sorted(sources)),
                    tuple(sorted(cross_domain)),
                    tuple(
                        f"{code}: {', '.join(sorted(codes))}"
                        for code, codes in sorted(entity_sources.items())
                        if len(codes) > 1
                    ),
                    tuple(gaps),
                )
            )
            logger.info(
                "Vertical linkage coverage: %s", json.dumps(asdict(reports[-1]))
            )
            for gap in gaps:
                logger.warning("Vertical linkage gap: %s", gap)
        # AMLR's explicitly marked mixed-coverage demonstration has its own acceptance checks.
        # All other current concepts, including non-seed additions, remain in this strict gate.
        db.flush()
        architecture = calculate_domain_coverage(db, exclude_amlr_demo=True)
        violations = [
            f"{report.domain}: {issue}"
            for report in architecture
            for issue in report.violations
        ]
        if violations:
            raise RuntimeError(
                "Demo architecture integrity failed:\n" + "\n".join(violations)
            )
        result = SeedResult(
            dry_run,
            all(report.meets_threshold for report in architecture),
            created,
            tuple(reports),
            architecture,
        )
        if not allow_partial:
            validate_coverage(result)
        if dry_run:
            transaction.rollback()
    return result


def main() -> None:
    """Require deliberate database acknowledgement and explicit acceptance of partial coverage."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Vertical linkage demo seed cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm and not args.dry_run:
        raise SystemExit("Re-run with --confirm or --dry-run.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        with SessionLocal() as db:
            result = seed(db, allow_partial=args.allow_partial, dry_run=args.dry_run)
    except (RuntimeError, ValueError, IntegrityError) as error:
        raise SystemExit(f"Vertical linkage seed stopped: {error}") from None
    print(json.dumps(asdict(result), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
