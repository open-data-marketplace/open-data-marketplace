"""Unity identities are provider assertions; locators never transfer governance to replacements."""

from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.relationship_service import validate_relationship
from app.assets.source_batch import current_batch, identity_lookup, locator_lookup
from app.connectors.errors import ConnectorIdentityError, ConnectorTypeEvolutionError
from app.connectors.models import DiscoveredAsset

OWNER = "_source_sync"


def _check_metastore(asset: Asset, item: DiscoveredAsset) -> None:
    # A Source cannot transfer an existing object's governance to a different or unverified metastore.
    properties = ((asset.metadata_json or {}).get(OWNER) or {}).get("properties") or {}
    previous = properties.get("metastore_id")
    if previous is not None and previous != (item.metadata_json or {}).get(
        "metastore_id"
    ):
        raise ConnectorIdentityError()


def owned(asset: Asset) -> bool:
    # A connector cannot take over manually registered or differently owned metadata, even with an identical token.
    owner = (asset.metadata_json or {}).get(OWNER)
    return (
        asset.origin == "discovered"
        and isinstance(owner, dict)
        and owner.get("connector_type") == "unity_catalog"
    )


def match(
    db: Session,
    source_id: int,
    run_id: int,
    item: DiscoveredAsset,
    parent: Asset | None,
) -> tuple[Asset | None, str]:
    # Exact canonical tokens are source-local, type-namespaced, case-sensitive provider identities.
    assert item.external_id is not None
    token = item.external_id
    if item.asset_type_code == "column" and parent is not None:
        # A name-only parent may start a new observed generation; its children cannot inherit the prior generation's links.
        if parent.external_id is None:
            raise ConnectorIdentityError()
        column_id = (item.metadata_json or {}).get("column_id")
        token = (
            "uc:column:"
            + ("id:" if column_id is not None else "name:")
            + sha256(
                (
                    parent.external_id
                    + "\0"
                    + (str(column_id) if column_id is not None else item.name)
                ).encode()
            ).hexdigest()
        )
    cached, existing = identity_lookup(db, source_id, token)
    if not cached:
        existing = db.scalar(
            select(Asset).where(
                Asset.source_system_id == source_id,
                Asset.external_id == token,
            )
        )
    if existing is not None and (existing.external_id != token or not owned(existing)):
        # Detect database-collation collisions before the generic upsert can mistake them for this canonical identity.
        raise ConnectorIdentityError()
    name_only = ":name:" in token
    if existing is not None and (not name_only or existing.status != "missing"):
        _check_metastore(existing, item)
        return existing, token
    # Name-only generations stop at an observed deletion; a later same-name object is not proof of reappearance.
    cached, at_name = locator_lookup(db, source_id, item.external_qualified_name)
    if not cached:
        at_name = list(
            db.scalars(
                select(Asset).where(
                    Asset.source_system_id == source_id,
                    Asset.external_qualified_name.collate("C")
                    == item.external_qualified_name,
                )
            )
        )
    current = [
        a
        for a in at_name
        if owned(a)
        and a.status != "missing"
        and ((a.metadata_json or {}).get(OWNER) or {}).get("identity_base") == token
    ]
    if len(current) > 1:
        raise ConnectorIdentityError()
    if current:
        _check_metastore(current[0], item)
        return current[0], current[0].external_id or token
    if existing is not None:
        return None, token + ":g:" + str(run_id)
    # Upgrade earlier connector tokens only when the old stored provider assertion or stable parent proves identity.
    props = item.metadata_json or {}
    native_key = {
        "catalog": "catalog_id",
        "schema": "schema_id",
        "table": "table_id",
        "view": "table_id",
    }.get(item.asset_type_code)
    native = props.get(native_key) if native_key else None
    legacy_tokens: list[str] = [str(native)] if native is not None else []
    if (
        item.asset_type_code == "column"
        and parent is not None
        and props.get("column_id") is None
    ):
        parent_native = (
            ((parent.metadata_json or {}).get(OWNER) or {}).get("properties") or {}
        ).get("table_id")
        if parent_native is not None:
            legacy_tokens.extend(
                [
                    sha256(
                        (str(parent_native) + "\0" + item.name).encode()
                    ).hexdigest(),
                    sha256(item.external_qualified_name.encode()).hexdigest(),
                ]
            )
    if name_only and item.asset_type_code != "column":
        legacy_tokens.append(sha256(item.external_qualified_name.encode()).hexdigest())
    candidates = (
        list(
            db.scalars(
                select(Asset).where(
                    Asset.source_system_id == source_id,
                    Asset.external_id.collate("C").in_(legacy_tokens),
                )
            )
        )
        if legacy_tokens
        else []
    )
    verified = []
    for asset in candidates:
        if not owned(asset):
            continue
        old = ((asset.metadata_json or {}).get(OWNER) or {}).get("properties") or {}
        if native_key and native is not None:
            valid = old.get(native_key) == native and asset.asset_type.code in (
                {"table", "view"}
                if native_key == "table_id"
                else {item.asset_type_code}
            )
        elif item.asset_type_code == "column" and parent is not None:
            valid = (
                db.scalar(
                    select(AssetRelationship.id)
                    .join(AssetRelationshipType)
                    .where(
                        AssetRelationshipType.code == "contains",
                        AssetRelationship.source_asset_id == parent.id,
                        AssetRelationship.target_asset_id == asset.id,
                    )
                )
                is not None
            )
        else:
            valid = asset.asset_type.code == item.asset_type_code and not any(
                old.get(key) is not None
                for key in ("catalog_id", "schema_id", "table_id")
            )
        if valid and (not name_only or asset.status != "missing"):
            _check_metastore(asset, item)
            verified.append(asset)
    if len(verified) > 1:
        raise ConnectorIdentityError()
    if verified:
        from app.assets.history_service import stage_existing

        db.refresh(verified[0], with_for_update={"of": Asset})
        stage_existing(db, verified[0], change_source="scan")
        verified[0].external_id = token
        return verified[0], token
    if name_only and any(
        owned(a) and a.status != "missing" and ":id:" in (a.external_id or "")
        for a in at_name
    ):
        # Losing a previously stable ID is incomplete identity information, never permission to merge by name.
        raise ConnectorIdentityError()
    return None, token


def evolve_type(db: Session, asset: Asset, target: AssetType) -> None:
    # Only table/view evolution is supported, and every existing typed relationship must remain valid.
    if asset.asset_type_id == target.id:
        return
    if {asset.asset_type.code, target.code} != {"table", "view"}:
        raise ConnectorTypeEvolutionError()
    from app.assets.history_service import stage_existing

    stage_existing(db, asset, change_source="scan")
    # Keep the transaction's value population current when the object changes metamodel type.
    batch = current_batch(db, asset.source_system_id)
    relationships = list(
        db.scalars(
            select(AssetRelationship).where(
                or_(
                    AssetRelationship.source_asset_id == asset.id,
                    AssetRelationship.target_asset_id == asset.id,
                )
            )
        )
    )
    old_type, old_id = asset.asset_type, asset.asset_type_id
    try:
        with db.no_autoflush:
            asset.asset_type, asset.asset_type_id = target, target.id
            for edge in relationships:
                source = (
                    asset
                    if edge.source_asset_id == asset.id
                    else db.get_one(Asset, edge.source_asset_id)
                )
                downstream = (
                    asset
                    if edge.target_asset_id == asset.id
                    else db.get_one(Asset, edge.target_asset_id)
                )
                validate_relationship(edge.relationship_type, source, downstream)
    except HTTPException:
        raise ConnectorTypeEvolutionError() from None
    finally:
        asset.asset_type, asset.asset_type_id = old_type, old_id
    owner = (asset.metadata_json or {}).get(OWNER) or {}
    source_codes = owner.get("attributes", {})
    values = list(
        db.scalars(
            select(AssetAttributeValue).where(AssetAttributeValue.asset_id == asset.id)
        )
    )
    definitions = {
        a.id: a
        for a in db.scalars(
            select(AssetAttributeType).where(AssetAttributeType.asset_type_id == old_id)
        )
    }
    targets = {
        a.code: a
        for a in db.scalars(
            select(AssetAttributeType).where(
                AssetAttributeType.asset_type_id == target.id,
                AssetAttributeType.is_active.is_(True),
            )
        )
    }
    retained = []
    for value in values:
        definition = definitions[value.attribute_type_id]
        replacement = targets.get(definition.code)
        if (
            replacement is not None
            and replacement.data_type == definition.data_type
            and (replacement.is_multi_value or value.position == 0)
        ):
            data = {
                column.name: getattr(value, column.name)
                for column in AssetAttributeValue.__table__.columns
            }
            data.update(asset_type_id=target.id, attribute_type_id=replacement.id)
            retained.append(data)
        elif definition.code not in source_codes:
            raise ConnectorTypeEvolutionError()
    # MySQL enforces composite attribute/type FKs immediately; retain compatible values across the atomic type update.
    for value in values:
        db.delete(value)
    db.flush()
    asset.asset_type, asset.asset_type_id = target, target.id
    db.flush()
    retained_values = [AssetAttributeValue(**data) for data in retained]
    db.add_all(retained_values)
    db.flush()
    if batch is not None:
        # Later source attributes and receipt verification must share these converted values, including pending replacements.
        batch.replace_values(asset.id, retained_values)
