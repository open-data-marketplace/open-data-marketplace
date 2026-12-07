"""Read retained catalog Assets without exposing provider payloads or foreign-domain allocation."""

from collections.abc import Sequence

from fastapi import HTTPException
from sqlalchemy import Select, func, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session, aliased

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.authorization.principal import ApplicationPrincipal
from app.data_products.model import DataProduct, DataProductAsset, DataProductFamily
from app.external_applications.asset_schemas import (
    ApplicationAsset,
    ApplicationAssetFilters,
    ApplicationAssetPage,
    ApplicationAssetParent,
    ApplicationAssetProduct,
)
from app.external_applications.service import current_application
from app.source_systems.model import SourceSystem
from app.source_systems.scan_model import DiscoveredContainer

CONTEXT_LIMIT = 20


def require_reader(db: Session, actor: ApplicationPrincipal) -> None:
    # Catalog lookup reuses the application's existing Product-read capability, without enabling scan submission.
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(403, "Use an external application bearer token")
    current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {"data_product_get"},
    )


def allocation_exists():
    # Draft memberships and retained family claims both reserve an Asset, including when a membership is not readable.
    return (
        select(DataProductAsset.id)
        .where(DataProductAsset.asset_id == Asset.id)
        .exists()
    )


def catalog_assets(catalog_id: int):
    # Follow stored inventory and containment, never Qualified Name prefixes or provider-specific parsing.
    containers = (
        select(DiscoveredContainer.id, DiscoveredContainer.source_system_id)
        .where(
            DiscoveredContainer.id == catalog_id, DiscoveredContainer.kind == "catalog"
        )
        .cte("application_catalog_containers", recursive=True)
    )
    containers = containers.union(
        select(DiscoveredContainer.id, DiscoveredContainer.source_system_id).join(
            containers,
            (DiscoveredContainer.parent_id == containers.c.id)
            & (DiscoveredContainer.source_system_id == containers.c.source_system_id),
        )
    )
    imported = select(DiscoveredContainer.imported_asset_id).join(
        containers, containers.c.id == DiscoveredContainer.id
    )
    assets = (
        select(Asset.id, Asset.source_system_id)
        .where(
            or_(
                Asset.discovery_container_id.in_(select(containers.c.id)),
                Asset.id.in_(imported),
            )
        )
        .cte("application_catalog_assets", recursive=True)
    )
    child = aliased(Asset)
    # UNION DISTINCT terminates even when manually maintained containment contains cycles.
    return assets.union(
        select(child.id, child.source_system_id)
        .join(AssetRelationship, AssetRelationship.target_asset_id == child.id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(assets, assets.c.id == AssetRelationship.source_asset_id)
        .where(
            AssetRelationshipType.code == "contains",
            child.source_system_id == assets.c.source_system_id,
        )
    )


def asset_query(domain_id: int, filters: ApplicationAssetFilters) -> Select:
    # Domain and scan visibility are applied before counts, pagination, parent filtering and contextual reads.
    conditions = [Asset.effective_domain_id == domain_id, Asset.scan_eligible.is_(True)]
    if filters.source_system_id is not None:
        conditions.append(Asset.source_system_id == filters.source_system_id)
    if filters.catalog_id is not None:
        catalog = catalog_assets(filters.catalog_id)
        conditions.append(Asset.id.in_(select(catalog.c.id)))
    if filters.asset_type is not None:
        conditions.append(AssetType.code == filters.asset_type)
    if filters.parent_asset_id is not None:
        parent = aliased(Asset)
        conditions.append(
            select(AssetRelationship.id)
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .join(parent, parent.id == AssetRelationship.source_asset_id)
            .where(
                AssetRelationship.source_asset_id == filters.parent_asset_id,
                AssetRelationship.target_asset_id == Asset.id,
                AssetRelationshipType.code == "contains",
                parent.effective_domain_id == domain_id,
                parent.scan_eligible.is_(True),
            )
            .exists()
        )
    if filters.search.strip():
        term = filters.search.strip()
        conditions.append(
            or_(
                Asset.name.contains(term, autoescape=True),
                Asset.display_name.contains(term, autoescape=True),
            )
        )
    if filters.qualified_name is not None:
        conditions.append(
            Asset.external_qualified_name.collate("C") == filters.qualified_name
        )
    reserved = or_(Asset.product_family_id.is_not(None), allocation_exists())
    if filters.product_usage != "all":
        conditions.append(
            reserved if filters.product_usage == "assigned" else ~reserved
        )
    # An explicit projection prevents lazy loading connection settings, raw provider metadata or full Product records.
    return (
        select(
            Asset.id,
            Asset.name,
            Asset.description,
            AssetType.code.label("asset_type"),
            Asset.external_qualified_name.label("qualified_name"),
            Asset.source_system_id,
            Asset.effective_domain_id.label("effective_domain_id"),
            Asset.status,
            Asset.scan_eligible,
            Asset.first_discovered_at,
            Asset.last_seen_at,
            Asset.metadata_updated_at,
            AssetType.is_active.label("type_active"),
            SourceSystem.is_active.label("source_active"),
            SourceSystem.is_deleting.label("source_deleting"),
            reserved.label("family_claimed"),
            select(DataProductFamily.public_id)
            .where(
                DataProductFamily.id == Asset.product_family_id,
                select(DataProduct.id)
                .where(
                    DataProduct.family_id == DataProductFamily.id,
                    DataProduct.domain_id == domain_id,
                )
                .exists(),
            )
            .scalar_subquery()
            .label("claimed_family_public_id"),
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(*conditions)
    )


def asset_result(row: RowMapping, ambiguous: bool) -> ApplicationAsset:
    # Selection eligibility is advisory and separate from allocation: a claimed table can still be reused by its own family.
    blockers: list[str] = []
    if row["asset_type"] != "table":
        blockers.append("Programmatic publication currently supports tables only.")
    if row["status"] != "active" or not row["type_active"]:
        blockers.append("The Asset and its type must be active.")
    if not row["source_active"] or row["source_deleting"]:
        blockers.append(
            "The Asset must belong to an active Source System that is not being deleted."
        )
    if not row["qualified_name"] or ambiguous:
        blockers.append("Publication requires a unique, nonempty exact Qualified Name.")
    return ApplicationAsset.model_validate(
        {
            **row,
            "publication_blockers": blockers,
            "programmatic_publication_eligible": not blockers,
            "available_for_new_product": not blockers and not row["family_claimed"],
        }
    )


def project_assets(
    rows: Sequence[RowMapping], db: Session, domain_id: int
) -> list[ApplicationAsset]:
    # Context is fetched in batches for this page; no one-request-per-Asset or one-query-per-Product behavior.
    if not rows:
        return []
    qnames = [row["qualified_name"] for row in rows if row["qualified_name"]]
    duplicates = (
        set(
            db.scalars(
                select(Asset.external_qualified_name.collate("C"))
                .where(
                    Asset.scan_eligible.is_(True),
                    Asset.external_qualified_name.collate("C").in_(qnames),
                )
                .group_by(Asset.external_qualified_name.collate("C"))
                .having(func.count() > 1)
            )
        )
        if qnames
        else set()
    )
    items = {
        row["id"]: asset_result(row, row["qualified_name"] in duplicates)
        for row in rows
    }
    memberships = (
        select(
            DataProductAsset.asset_id,
            DataProduct.id,
            DataProduct.family_public_id.label("family_public_id"),
            DataProduct.name,
            DataProduct.major_version,
            DataProduct.environment,
            DataProduct.status,
            DataProduct.current_published_version,
            func.count().over(partition_by=DataProductAsset.asset_id).label("total"),
            func.row_number()
            .over(partition_by=DataProductAsset.asset_id, order_by=DataProduct.id)
            .label("position"),
        )
        .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
        .where(DataProductAsset.asset_id.in_(items), DataProduct.domain_id == domain_id)
        .subquery()
    )
    for row in db.execute(
        select(memberships).where(memberships.c.position <= CONTEXT_LIMIT)
    ).mappings():
        item = items[row["asset_id"]]
        item.products_total = row["total"]
        item.products.append(ApplicationAssetProduct.model_validate(row))
    parents = (
        select(
            AssetRelationship.target_asset_id.label("child_id"),
            Asset.id,
            Asset.name,
            AssetType.code.label("asset_type"),
            Asset.external_qualified_name.label("qualified_name"),
            func.count()
            .over(partition_by=AssetRelationship.target_asset_id)
            .label("total"),
            func.row_number()
            .over(partition_by=AssetRelationship.target_asset_id, order_by=Asset.id)
            .label("position"),
        )
        .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .where(
            AssetRelationship.target_asset_id.in_(items),
            AssetRelationshipType.code == "contains",
            Asset.effective_domain_id == domain_id,
            Asset.scan_eligible.is_(True),
        )
        .subquery()
    )
    for row in db.execute(
        select(parents).where(parents.c.position <= CONTEXT_LIMIT)
    ).mappings():
        item = items[row["child_id"]]
        item.parents_total = row["total"]
        item.parents.append(ApplicationAssetParent.model_validate(row))
    return list(items.values())


def list_assets(
    db: Session, actor: ApplicationPrincipal, filters: ApplicationAssetFilters
) -> ApplicationAssetPage:
    # Listing reads only current retained inventory; it neither scans a provider nor attributes results to a particular job.
    require_reader(db, actor)
    query = asset_query(actor.domain_id, filters)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.execute(
            query.order_by(Asset.id).offset(filters.offset).limit(filters.limit)
        ).mappings()
    )
    return ApplicationAssetPage(
        domain_id=actor.domain_id,
        items=project_assets(rows, db, actor.domain_id),
        total=total,
        offset=filters.offset,
        limit=filters.limit,
    )


def read_asset(
    asset_id: int, db: Session, actor: ApplicationPrincipal
) -> ApplicationAsset:
    # Missing, foreign-domain and scan-excluded Assets all have the same externally visible result.
    require_reader(db, actor)
    if asset_id <= 0:
        raise HTTPException(422, "Asset ID must be positive")
    row = (
        db.execute(
            asset_query(actor.domain_id, ApplicationAssetFilters()).where(
                Asset.id == asset_id
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Asset not found in the application's Data Domain")
    return project_assets([row], db, actor.domain_id)[0]
