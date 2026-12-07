"""Audit the current demo graph using separate business, implementation and consumption measures."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry as m
from app.core.database.session import SessionLocal, engine
from scripts.reference_amlr import COLLECTION_MARKER, KEY_PROPERTY, SEED_KEY
from scripts.reference_domain_architecture import SOURCE_CODES
from scripts.reference_logical_data_models import PHYSICAL_ENTITY_MAPPINGS
from scripts.seed_reference_data import DOMAINS


@dataclass(frozen=True)
class CoverageMeasure:
    """Keep unmapped current records in the denominator and report empty populations as N/A."""

    total: int
    mapped: int
    complete: int
    logical_percent: float | None
    complete_percent: float | None
    unmapped: tuple[str, ...]
    without_complete_chain: tuple[str, ...]


def _percent(numerator: int, denominator: int) -> float | None:
    """An empty population has no measured coverage, rather than an invented perfect score."""
    return round(100 * numerator / denominator, 2) if denominator else None


@dataclass(frozen=True)
class DomainArchitectureCoverage:
    """Expose domain-specific business meaning, operational implementation and recorded consumption."""

    domain_key: str
    domain: str
    objects: CoverageMeasure
    attributes: CoverageMeasure
    logical_models: tuple[str, ...]
    logical_entities: int
    logical_entities_implemented: int
    logical_entity_physical_percent: float | None
    logical_attributes: int
    logical_attributes_implemented: int
    logical_attribute_physical_percent: float | None
    physical_tables: int
    physical_columns: int
    entity_implementations_in_products_percent: float | None
    attribute_implementations_in_products_percent: float | None
    attribute_parent_table_product_context_percent: float | None
    products: int
    consumed_products: int
    consumed_product_percent: float | None
    use_cases: tuple[str, ...]
    tables_in_consumed_products: int
    columns_explicitly_in_consumed_products: int
    columns_with_consumed_parent_context: int
    cde_business_attributes: int
    cde_ordinary_terms: int
    logical_entities_without_implementation: tuple[str, ...]
    logical_attributes_without_implementation: tuple[str, ...]
    product_tables_not_represented: tuple[str, ...]
    shared_attributes_outside_domain_scope: tuple[str, ...]
    violations: tuple[str, ...]

    @property
    def meets_threshold(self) -> bool:
        """Every requested dimension must pass independently; integrity errors always fail validation."""
        percentages = (
            self.objects.logical_percent,
            self.objects.complete_percent,
            self.attributes.logical_percent,
            self.attributes.complete_percent,
            self.logical_entity_physical_percent,
            self.logical_attribute_physical_percent,
        )
        return (
            bool(self.logical_models)
            and self.logical_entities > 0
            and self.logical_attributes > 0
            and not self.violations
            and all(value is None or value >= 80 for value in percentages)
        )


def calculate_domain_coverage(
    db: Session, *, exclude_amlr_demo: bool = False
) -> tuple[DomainArchitectureCoverage, ...]:
    """Read the catalogue in bounded table-wide batches, never one database query per Attribute."""
    domains = {d.name: d for d in db.scalars(select(m.Domain))}
    glossaries = {g.id: g for g in db.scalars(select(m.Glossary))}
    terms = {b.id: b for b in db.scalars(select(m.BusinessTerm))}
    excluded: set[int] = set()
    if exclude_amlr_demo:
        # The runner gates its complete portfolio separately from AMLR's intentional coverage gaps.
        native_ids = set(
            db.scalars(
                select(m.BusinessTermRevision.business_term_id)
                .join(
                    m.BusinessTermRevisionProperty,
                    m.BusinessTermRevisionProperty.revision_id
                    == m.BusinessTermRevision.id,
                )
                .where(
                    m.BusinessTermRevisionProperty.name == KEY_PROPERTY,
                    m.BusinessTermRevisionProperty.value.startswith(
                        f"{SEED_KEY}/", autoescape=True
                    ),
                )
            )
        )
        excluded = {
            term.id
            for term in terms.values()
            if glossaries[term.glossary_id].description.startswith(
                f"{COLLECTION_MARKER}/"
            )
            and (
                term.id in native_ids
                or term.referenced_business_concept_id in native_ids
            )
        }
    models = {x.id: x for x in db.scalars(select(m.LogicalDataModel))}
    entities = {x.id: x for x in db.scalars(select(m.LogicalEntity))}
    attributes = {x.id: x for x in db.scalars(select(m.LogicalAttribute))}
    data_types = {x.id: x for x in db.scalars(select(m.LogicalDataType))}
    sources = {x.id: x for x in db.scalars(select(m.SourceSystem))}
    assets = {x.id: x for x in db.scalars(select(m.Asset))}
    # Qualified identities must resolve to exactly one active physical record in their source.
    qualified_counts = Counter(
        (asset.source_system_id, asset.external_qualified_name)
        for asset in assets.values()
        if asset.status == "active" and asset.external_qualified_name
    )
    asset_types = {x.id: x for x in db.scalars(select(m.AssetType))}
    products = {x.id: x for x in db.scalars(select(m.DataProduct))}
    cases = {x.id: x for x in db.scalars(select(m.UseCase))}
    object_links = list(db.scalars(select(m.BusinessObjectLogicalEntityMapping)))
    attribute_links = list(
        db.scalars(select(m.BusinessAttributeLogicalAttributeMapping))
    )
    entity_links = list(db.scalars(select(m.LogicalEntityAssetMapping)))
    physical_links = list(db.scalars(select(m.LogicalAttributeAssetMapping)))
    direct_links = list(db.scalars(select(m.BusinessTermAssetMapping)))
    cdes = list(db.scalars(select(m.CriticalDataElement)))
    relationship_types = {r.id: r for r in db.scalars(select(m.RelationshipType))}
    asset_relationship_types = {
        r.id: r for r in db.scalars(select(m.AssetRelationshipType))
    }
    containment = {
        (r.source_asset_id, r.target_asset_id)
        for r in db.scalars(select(m.AssetRelationship))
        if asset_relationship_types[r.relationship_type_id].code == "contains"
        and asset_relationship_types[r.relationship_type_id].is_active
    }
    parents: dict[int, set[int]] = defaultdict(set)
    for relation in db.scalars(select(m.BusinessTermRelationship)):
        if (
            relation.state == "published"
            and relationship_types[relation.relationship_type_id].key == "part_of"
        ):
            parents[relation.subject_term_id].add(relation.object_term_id)
    memberships: dict[int, set[int]] = defaultdict(set)
    for link in db.scalars(select(m.DataProductAsset)):
        memberships[link.asset_id].add(link.data_product_id)
    consumers: dict[int, set[int]] = defaultdict(set)
    for link in db.scalars(select(m.DataProductUseCase)):
        consumers[link.data_product_id].add(link.use_case_id)
    physical_types = {
        v.asset_id: v.value_string
        for v in db.scalars(
            select(m.AssetAttributeValue)
            .join(
                m.AssetAttributeType,
                m.AssetAttributeType.id == m.AssetAttributeValue.attribute_type_id,
            )
            .where(m.AssetAttributeType.code == "data_type")
        )
    }

    # Current published business identities, not immutable revisions or blueprint entries, define coverage.
    def current(term: m.BusinessTerm) -> bool:
        return (
            term.current
            and not term.archived
            and term.status == "published"
            and term.published_revision_id is not None
        )

    def live_entity(identifier: int) -> bool:
        entity = entities.get(identifier)
        return (
            entity is not None
            and entity.status == "published"
            and models[entity.logical_data_model_id].status == "published"
        )

    def live_attribute(identifier: int) -> bool:
        attribute = attributes.get(identifier)
        return (
            attribute is not None
            and attribute.status == "published"
            and live_entity(attribute.logical_entity_id)
        )

    entity_refs = {
        (models[e.logical_data_model_id].code, e.code): e.id
        for e in entities.values()
        if live_entity(e.id)
    }
    entity_names = {identifier: key for key, identifier in entity_refs.items()}
    attribute_refs = {
        (*entity_names[a.logical_entity_id], a.code): a.id
        for a in attributes.values()
        if live_attribute(a.id)
    }
    reports: list[DomainArchitectureCoverage] = []
    for definition in DOMAINS:
        domain = domains.get(definition.name)
        if domain is None:
            raise RuntimeError(f"Missing required demo Data Domain {definition.name}.")
        business = {
            b.id: b
            for b in terms.values()
            if current(b)
            and b.id not in excluded
            and glossaries[b.glossary_id].domain_id == domain.id
            and b.kind in {"business_object", "business_attribute"}
        }
        errors: set[str] = set()
        object_targets: dict[int, set[int]] = defaultdict(set)
        attribute_targets: dict[int, set[int]] = defaultdict(set)
        for link in object_links:
            term = terms.get(link.business_term_id)
            if (
                link.status != "active"
                or term is None
                or glossaries[term.glossary_id].domain_id != domain.id
            ):
                continue
            if term.kind != "business_object":
                errors.add(f"Wrong business kind on Object mapping: {term.name}")
            elif term.id in business and live_entity(link.logical_entity_id):
                object_targets[term.id].add(link.logical_entity_id)
        for link in attribute_links:
            term = terms.get(link.business_term_id)
            if (
                link.status != "active"
                or term is None
                or glossaries[term.glossary_id].domain_id != domain.id
            ):
                continue
            if term.kind != "business_attribute":
                errors.add(f"Wrong business kind on Attribute mapping: {term.name}")
            elif term.id in business and live_attribute(link.logical_attribute_id):
                attribute_targets[term.id].add(link.logical_attribute_id)

        # Resolve only live, correctly typed, same-domain physical implementations.
        def valid_asset(
            identifier: int,
            kinds: set[str],
            domain_id: int = domain.id,
            issues: set[str] = errors,
        ) -> bool:
            asset = assets.get(identifier)
            source = (
                sources.get(asset.source_system_id)
                if asset and asset.source_system_id is not None
                else None
            )
            if (
                asset is None
                or source is None
                or asset.effective_domain_id != domain_id
            ):
                return False
            # DAP identities must still resolve to their declared source and physical name after discovery.
            qualified_name = asset.external_qualified_name or ""
            identity_valid = True
            if asset and source and source.code in SOURCE_CODES.values():
                identity_valid = qualified_name.startswith(
                    f"unity_catalog://{quote(source.code, safe='')}/"
                ) and qualified_name.endswith(f"/{quote(asset.name, safe='')}")
                if qualified_counts[source.id, qualified_name] > 1:
                    issues.add(
                        f"Ambiguous physical qualified identity: {source.code}/{qualified_name}"
                    )
                    identity_valid = False
            return bool(
                asset
                and source
                and identity_valid
                and asset.effective_domain_id == domain_id
                and source.is_active
                and asset.status == "active"
                and asset_types[asset.asset_type_id].is_active
                and asset_types[asset.asset_type_id].code in kinds
            )

        for link in entity_links:
            asset = assets.get(link.asset_id)
            source = (
                sources.get(asset.source_system_id)
                if asset and asset.source_system_id is not None
                else None
            )
            if (
                link.status == "active"
                and source
                and asset
                and asset.effective_domain_id == domain.id
                and asset
                and asset_types[asset.asset_type_id].code not in {"table", "view"}
            ):
                errors.add(
                    f"Wrong Entity implementation Asset type: {assets[link.asset_id].name}"
                )
        for link in physical_links:
            asset = assets.get(link.asset_id)
            source = (
                sources.get(asset.source_system_id)
                if asset and asset.source_system_id is not None
                else None
            )
            if (
                link.status == "active"
                and source
                and asset
                and asset.effective_domain_id == domain.id
                and asset
                and asset_types[asset.asset_type_id].code != "column"
            ):
                errors.add(
                    f"Wrong Attribute implementation Asset type: {assets[link.asset_id].name}"
                )
        tables: dict[int, set[int]] = defaultdict(set)
        columns: dict[int, set[int]] = defaultdict(set)
        for link in entity_links:
            if (
                link.status == "active"
                and live_entity(link.logical_entity_id)
                and valid_asset(link.asset_id, {"table", "view"})
            ):
                tables[link.logical_entity_id].add(link.asset_id)
        for link in physical_links:
            if (
                link.status != "active"
                or not live_attribute(link.logical_attribute_id)
                or not valid_asset(link.asset_id, {"column"})
            ):
                continue
            attribute = attributes[link.logical_attribute_id]
            if any(
                (table, link.asset_id) in containment
                and assets[table].source_system_id
                == assets[link.asset_id].source_system_id
                for table in tables[attribute.logical_entity_id]
            ):
                columns[attribute.id].add(link.asset_id)
            else:
                errors.add(
                    f"Column outside its Logical Entity implementations: {attribute.name}/{assets[link.asset_id].name}"
                )
            data_type = (
                data_types.get(attribute.logical_data_type_id)
                if attribute.logical_data_type_id is not None
                else None
            )
            if (
                data_type is None
                or data_type.logical_data_model_id
                != entities[attribute.logical_entity_id].logical_data_model_id
                or physical_types.get(link.asset_id) != data_type.base_data_type
            ):
                errors.add(
                    f"Incompatible datatype: {attribute.name}/{assets[link.asset_id].name}"
                )

        complete_objects = {
            bid
            for bid, targets in object_targets.items()
            if any(tables[eid] for eid in targets)
        }
        complete_attributes: set[int] = set()
        term_assets: dict[int, set[int]] = defaultdict(set)
        for bid, targets in object_targets.items():
            term_assets[bid].update(asset for eid in targets for asset in tables[eid])
        for bid, targets in attribute_targets.items():
            for aid in targets:
                eid = attributes[aid].logical_entity_id
                if any(eid in object_targets[parent] for parent in parents[bid]):
                    term_assets[bid].update(columns[aid])
            if term_assets[bid]:
                complete_attributes.add(bid)
        for link in direct_links:
            if (
                link.business_term_id in business
                and link.asset_id not in term_assets[link.business_term_id]
            ):
                errors.add(
                    f"Contradictory direct mapping: {business[link.business_term_id].name}/{assets[link.asset_id].name}"
                )

        def measure(
            kind: str,
            targets: dict[int, set[int]],
            complete: set[int],
            population: dict[int, m.BusinessTerm] = business,
        ) -> CoverageMeasure:
            records = {
                identifier: term
                for identifier, term in population.items()
                if term.kind == kind
            }
            mapped = sum(bool(targets[identifier]) for identifier in records)
            full = len(records.keys() & complete)
            return CoverageMeasure(
                len(records),
                mapped,
                full,
                _percent(mapped, len(records)),
                _percent(full, len(records)),
                tuple(
                    sorted(
                        t.name
                        for identifier, t in records.items()
                        if not targets[identifier]
                    )
                ),
                tuple(
                    sorted(
                        t.name
                        for identifier, t in records.items()
                        if identifier not in complete
                    )
                ),
            )

        # The implemented portfolio is declared before execution, so missing mappings cannot shrink its denominator.
        declarations = [
            p for p in PHYSICAL_ENTITY_MAPPINGS if p.domain_key == definition.key
        ]
        expected_entities = {(p.model_code, p.entity_code) for p in declarations}
        expected_attributes = {
            (p.model_code, p.entity_code, a.logical_attribute_code)
            for p in declarations
            for a in p.attributes
        }
        eids = {entity_refs[ref] for ref in expected_entities if ref in entity_refs}
        aids = {
            attribute_refs[ref] for ref in expected_attributes if ref in attribute_refs
        }
        implemented_eids = {eid for eid in eids if tables[eid]}
        implemented_aids = {aid for aid in aids if columns[aid]}
        table_ids = {asset for eid in eids for asset in tables[eid]}
        column_ids = {asset for aid in aids for asset in columns[aid]}
        e_products = {
            eid for eid in eids if any(memberships[asset] for asset in tables[eid])
        }
        a_products = {
            aid for aid in aids if any(memberships[asset] for asset in columns[aid])
        }
        # Parent table context is reported separately; it never asserts explicit Column exposure.
        for asset_id in table_ids | column_ids:
            if any(
                products[pid].domain_id != domain.id for pid in memberships[asset_id]
            ):
                errors.add(
                    f"Cross-domain Data Product membership: {assets[asset_id].name}"
                )
        parent_product_columns = {
            column
            for column in column_ids
            if any(
                (table, column) in containment and memberships[table]
                for table in table_ids
            )
        }
        parent_product_aids = {
            aid for aid in aids if columns[aid] & parent_product_columns
        }
        product_ids = {
            pid
            for asset in table_ids | column_ids
            for pid in memberships[asset]
            if products[pid].domain_id == domain.id
        }
        consumed_ids = {pid for pid in product_ids if consumers[pid]}
        case_ids = {cid for pid in consumed_ids for cid in consumers[pid]}
        domain_product_tables = {
            asset
            for asset in memberships
            if valid_asset(asset, {"table", "view"})
            and any(products[pid].domain_id == domain.id for pid in memberships[asset])
        }
        all_entity_attributes = {
            a.id
            for a in attributes.values()
            if a.logical_entity_id in eids and live_attribute(a.id)
        }
        reports.append(
            DomainArchitectureCoverage(
                definition.key,
                domain.name,
                measure("business_object", object_targets, complete_objects),
                measure("business_attribute", attribute_targets, complete_attributes),
                tuple(sorted({model for model, _entity in expected_entities})),
                len(expected_entities),
                len(implemented_eids),
                _percent(len(implemented_eids), len(expected_entities)),
                len(expected_attributes),
                len(implemented_aids),
                _percent(len(implemented_aids), len(expected_attributes)),
                len(table_ids),
                len(column_ids),
                _percent(len(e_products), len(eids)),
                _percent(len(a_products), len(aids)),
                _percent(len(parent_product_aids), len(aids)),
                len(product_ids),
                len(consumed_ids),
                _percent(len(consumed_ids), len(product_ids)),
                tuple(sorted(cases[cid].name for cid in case_ids)),
                sum(
                    any(pid in consumed_ids for pid in memberships[asset])
                    for asset in table_ids
                ),
                sum(
                    any(pid in consumed_ids for pid in memberships[asset])
                    for asset in column_ids
                ),
                sum(
                    any(
                        (table, column) in containment
                        and memberships[table] & consumed_ids
                        for table in table_ids
                    )
                    for column in column_ids
                ),
                sum(
                    c.business_term_id in business
                    and business[c.business_term_id].kind == "business_attribute"
                    for c in cdes
                ),
                sum(
                    c.data_domain_id == domain.id
                    and terms[c.business_term_id].kind == "business_term"
                    for c in cdes
                ),
                tuple(
                    ".".join(ref)
                    for ref in sorted(expected_entities)
                    if ref not in entity_refs or not tables[entity_refs[ref]]
                ),
                tuple(
                    ".".join(ref)
                    for ref in sorted(expected_attributes)
                    if ref not in attribute_refs or not columns[attribute_refs[ref]]
                ),
                tuple(
                    sorted(
                        assets[asset].external_qualified_name or assets[asset].name
                        for asset in domain_product_tables - table_ids
                    )
                ),
                tuple(
                    sorted(
                        f"{models[entities[attributes[aid].logical_entity_id].logical_data_model_id].code}.{entities[attributes[aid].logical_entity_id].code}.{attributes[aid].code}"
                        for aid in all_entity_attributes - aids
                    )
                ),
                tuple(sorted(errors)),
            )
        )
    return tuple(reports)


def validate_domain_coverage(reports: tuple[DomainArchitectureCoverage, ...]) -> None:
    """Name every deficient dimension and missing concept rather than returning a generic threshold failure."""
    failures = [asdict(report) for report in reports if not report.meets_threshold]
    if failures:
        raise RuntimeError(
            "Demo architecture requires at least 80% in each separate coverage dimension:\n"
            + json.dumps(failures, indent=2)
        )


def architecture_snapshot(db: Session) -> dict[str, list[tuple[object, ...]]]:
    """Compare stable identities, governed revisions and mapping rows while allowing scan/evidence timestamps to advance."""
    statements = {
        "domains": select(m.Domain.id, m.Domain.name, m.Domain.parent_domain_id),
        "source_systems": select(
            m.SourceSystem.id, m.SourceSystem.code, m.SourceSystem.data_domain_id
        ),
        "users": select(m.User.id, m.User.username, m.User.is_disabled),
        "business": select(
            m.BusinessTerm.id,
            m.BusinessTerm.glossary_id,
            m.BusinessTerm.name,
            m.BusinessTerm.kind,
            m.BusinessTerm.current,
            m.BusinessTerm.archived,
            m.BusinessTerm.version,
            m.BusinessTerm.published_revision_id,
            m.BusinessTerm.working_revision_id,
        ),
        "business_revisions": select(m.BusinessTermRevision.__table__),
        "business_relationships": select(m.BusinessTermRelationship.__table__),
        "direct_business_assets": select(m.BusinessTermAssetMapping.__table__),
        "logical_models": select(m.LogicalDataModel.__table__),
        "logical_data_types": select(m.LogicalDataType.__table__),
        "logical_model_relationships": select(m.LogicalDataModelRelationship.__table__),
        "logical_entities": select(m.LogicalEntity.__table__),
        "logical_attributes": select(m.LogicalAttribute.__table__),
        "logical_relationships": select(m.LogicalRelationship.__table__),
        "logical_relationship_pairs": select(
            m.LogicalRelationshipAttributePair.__table__
        ),
        "assets": select(
            m.Asset.id,
            m.Asset.source_system_id,
            m.Asset.asset_type_id,
            m.Asset.name,
            m.Asset.status,
            m.Asset.external_id,
            m.Asset.external_qualified_name,
        ),
        "products": select(
            m.DataProduct.id,
            m.DataProduct.name,
            m.DataProduct.domain_id,
            m.DataProduct.family_id,
            m.DataProduct.major_version,
            m.DataProduct.predecessor_id,
            m.DataProduct.environment,
            m.DataProduct.status,
            m.DataProduct.current_published_version,
        ),
        "product_releases": select(m.DataProductRelease.__table__),
        "use_cases": select(m.UseCase.id, m.UseCase.name, m.UseCase.domain_id),
        "product_assets": select(m.DataProductAsset.__table__),
        "product_terms": select(m.DataProductBusinessTerm.__table__),
        "product_use_cases": select(m.DataProductUseCase.__table__),
        "object_mappings": select(m.BusinessObjectLogicalEntityMapping.__table__),
        "attribute_mappings": select(
            m.BusinessAttributeLogicalAttributeMapping.__table__
        ),
        "entity_mappings": select(m.LogicalEntityAssetMapping.__table__),
        "column_mappings": select(m.LogicalAttributeAssetMapping.__table__),
        "business_rules": select(m.BusinessRule.__table__),
    }
    return {
        name: [
            tuple(row)
            for row in db.execute(statement.order_by(statement.selected_columns[0]))
        ]
        for name, statement in statements.items()
    }


def main() -> None:
    """Emit a reproducible read-only report for the explicitly acknowledged test catalogue."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--snapshot-output", type=Path)
    args = parser.parse_args()
    if (
        args.database_name != "marketplace_test"
        or engine.url.database != args.database_name
    ):
        raise SystemExit(
            "Architecture acceptance requires the configured marketplace_test database."
        )
    with SessionLocal() as db:
        db.connection().exec_driver_sql("START TRANSACTION READ ONLY")
        reports = calculate_domain_coverage(db)
        payload = json.dumps([asdict(report) for report in reports], indent=2)
        snapshot = architecture_snapshot(db) if args.snapshot_output else None
        db.rollback()
    if args.output:
        args.output.write_text(payload + "\n")
    if args.snapshot_output:
        args.snapshot_output.write_text(
            json.dumps(snapshot, indent=2, default=str, sort_keys=True) + "\n"
        )
    print(payload)
    validate_domain_coverage(reports)


if __name__ == "__main__":
    main()
