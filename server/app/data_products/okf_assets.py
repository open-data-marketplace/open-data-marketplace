"""Resolve OKF bundle eligibility from the persisted Unity Catalog inventory."""

from collections.abc import Collection
from typing import Literal
from urllib.parse import unquote

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session, aliased

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.source_systems.model import SourceSystem, SourceSystemConnection

DataFormat = Literal["structured", "unstructured"]
BUNDLE_TYPES = ("volume", "directory")
MARKERS = ("index.md", "okf-validation.json")
UNITY_SOURCES = ("unity_catalog", "databricks_unity_catalog")
_ROOT = r"^unity_catalog://[^/]+/[^/]+/[^/]+/:volume:[^/]+"


def relative_locator(locator):
    # The canonical locator already percent-encodes each segment separately.
    return func.regexp_replace(
        locator.collate("C"), r"^unity_catalog://[^/]+/", ""
    ).collate("C")


def eligible(asset=Asset):
    # Two independent direct edges are required. The exact locator also rules out misplaced links.
    volume = aliased(Asset)
    root = func.substring(asset.external_qualified_name.collate("C"), _ROOT).collate(
        "C"
    )
    schema = aliased(Asset)
    schema_locator = func.substring(
        asset.external_qualified_name.collate("C"),
        r"^unity_catalog://[^/]+/[^/]+/[^/]+",
    ).collate("C")
    conditions = [
        asset.status == "active",
        asset.scan_eligible.is_(True),
        asset.marketplace_retired_at.is_(None),
        asset.asset_type.has(
            and_(AssetType.code.in_(BUNDLE_TYPES), AssetType.is_active)
        ),
        asset.source_system.has(
            and_(SourceSystem.is_active, SourceSystem.source_type.in_(UNITY_SOURCES))
        ),
        # A reobserved schema can leave a hidden or deleted volume in historical catalogue rows.
        ~select(schema.id)
        .where(
            schema.source_system_id == asset.source_system_id,
            schema.external_qualified_name.collate("C") == schema_locator,
            schema.asset_type.has(AssetType.code == "schema"),
            schema.last_seen_at > asset.last_seen_at,
        )
        .correlate(asset)
        .exists(),
        select(volume.id)
        .where(
            volume.source_system_id == asset.source_system_id,
            volume.external_qualified_name.collate("C") == root,
            volume.status == "active",
            volume.scan_eligible.is_(True),
            volume.marketplace_retired_at.is_(None),
            volume.asset_type.has(
                and_(AssetType.code == "volume", AssetType.is_active)
            ),
            # Retained catalogue paths are not positive evidence of current bundle availability.
            or_(
                volume.last_seen_at.is_(None), asset.last_seen_at >= volume.last_seen_at
            ),
        )
        .correlate(asset)
        .exists(),
    ]
    for marker in MARKERS:
        file = aliased(Asset)
        conditions.append(
            select(file.id)
            .join(AssetRelationship, AssetRelationship.target_asset_id == file.id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.source_asset_id == asset.id,
                AssetRelationshipType.code == "contains",
                file.source_system_id == asset.source_system_id,
                file.name.collate("C") == marker,
                file.external_qualified_name.collate("C")
                == asset.external_qualified_name + "/" + marker,
                file.status == "active",
                file.scan_eligible.is_(True),
                file.marketplace_retired_at.is_(None),
                # A fresh observation of the root requires a matching observation of each marker.
                or_(
                    asset.last_seen_at.is_(None),
                    file.last_seen_at >= asset.last_seen_at,
                ),
                file.asset_type.has(
                    and_(AssetType.code == "file", AssetType.is_active)
                ),
            )
            .correlate(asset)
            .exists()
        )
    return and_(*conditions)


def locations_overlap(left, right):
    # Encoded slashes cannot cross a path boundary, and case is significant in volume paths.
    return or_(
        left == right,
        func.starts_with(left, right + "/"),
        func.starts_with(right, left + "/"),
    )


def native_volume(asset):
    # The scanner persists the native volume ID on the root, including for directories below it.
    volume = aliased(Asset)
    root = func.substring(asset.external_qualified_name.collate("C"), _ROOT).collate(
        "C"
    )
    return (
        select(
            volume.metadata_json["_source_sync"]["properties"]["volume_id"].as_string()
        )
        .where(
            volume.source_system_id == asset.source_system_id,
            volume.external_qualified_name.collate("C") == root,
            volume.asset_type.has(AssetType.code == "volume"),
        )
        .correlate(asset)
        .limit(1)
        .scalar_subquery()
    )


def inside_volume(asset):
    return func.regexp_replace(
        asset.external_qualified_name.collate("C"), _ROOT, ""
    ).collate("C")


def conflicting_claim(asset=Asset, family_id: int | None = None):
    # Match aliases for the same endpoint without conflating services on one host.
    claimed = aliased(Asset)
    target_connection = aliased(SourceSystemConnection)
    claim_connection = aliased(SourceSystemConnection)
    same_endpoint = (
        select(target_connection.id)
        .where(
            target_connection.source_system_id == asset.source_system_id,
            func.lower(target_connection.host) == func.lower(claim_connection.host),
            target_connection.port == claim_connection.port,
            func.coalesce(
                target_connection.connection_options_json["protocol"].as_string(),
                "https",
            )
            == func.coalesce(
                claim_connection.connection_options_json["protocol"].as_string(),
                "https",
            ),
        )
        .correlate(asset, claim_connection)
        .exists()
    )
    statement = (
        select(claimed.id)
        .outerjoin(
            claim_connection,
            claim_connection.source_system_id == claimed.source_system_id,
        )
        .where(
            claimed.product_family_id.is_not(None),
            claimed.asset_type.has(AssetType.code.in_(BUNDLE_TYPES)),
            or_(
                and_(
                    or_(
                        claimed.source_system_id == asset.source_system_id,
                        same_endpoint,
                    ),
                    locations_overlap(
                        relative_locator(claimed.external_qualified_name),
                        relative_locator(asset.external_qualified_name),
                    ),
                ),
                and_(
                    native_volume(claimed) == native_volume(asset),
                    locations_overlap(inside_volume(claimed), inside_volume(asset)),
                ),
            ),
        )
    )
    if family_id is not None:
        statement = statement.where(claimed.product_family_id != family_id)
    return statement.correlate(asset).exists()


def lock_claims(db: Session) -> None:
    # Parent and child rows differ, so a lock on the selected Asset alone cannot serialize their claims.
    db.execute(text("SELECT pg_advisory_xact_lock(73492716)"))


def require_bundles(
    db: Session, asset_ids: Collection[int], family_id: int | None
) -> None:
    # Validate selected scopes together while retaining the caller's claim lock and transaction.
    if not asset_ids:
        return
    rows = db.execute(
        select(Asset.id, eligible(), conflicting_claim(family_id=family_id))
        .where(Asset.id.in_(asset_ids))
        .order_by(Asset.id)
    ).all()
    if len(rows) != len(set(asset_ids)):
        raise HTTPException(
            422, "Select an active OKF bundle with both publication marker files"
        )
    for _, qualifies, claimed in rows:
        if not qualifies:
            raise HTTPException(
                422, "Select an active OKF bundle with both publication marker files"
            )
        if claimed:
            raise HTTPException(
                409, "An overlapping OKF bundle belongs to another data product family"
            )


def require_bundle(db: Session, asset: Asset, family_id: int | None) -> None:
    # Single-asset edits share the same eligibility and exclusivity checks as bulk publication.
    require_bundles(db, [asset.id], family_id)


def bundle_location(locator: str | None) -> list[str] | None:
    # Use the same encoded namespace as the scanner and decode only after splitting.
    if not locator or not locator.startswith("unity_catalog://"):
        return None
    parts = locator.removeprefix("unity_catalog://").split("/")[1:]
    if len(parts) < 3 or not parts[2].startswith(":volume:"):
        return None
    parts[2] = parts[2].removeprefix(":volume:")
    return [unquote(part) for part in parts]
