"""Maintain application-owned lineage without adopting human or provider evidence."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.assets.ownership_service import resolve_ownership
from app.assets.relationship_service import validate_relationship
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import (
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import ContributionScope, require_contribution
from app.authorization.principal import ApplicationPrincipal
from app.core.database.errors import RETRYABLE_TRANSACTION_STATES, sqlstate
from app.domains.model import Domain
from app.external_applications.graph_schemas import ApplicationRelatedAsset
from app.external_applications.lineage_write_schemas import (
    ApplicationLineageEndpoint,
    ApplicationLineageWrite,
    ApplicationOwnedLineage,
)
from app.external_applications.service import current_application
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility


def authority(
    db: Session, actor: ApplicationPrincipal, *, write: bool
) -> ApplicationPrincipal:
    # Live registration and credential checks precede identity resolution and survive through commit.
    return current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {"asset_read", "lineage_read", *(["lineage_write"] if write else [])},
        lock=write,
    )


def eligible_domain(
    db: Session, asset: Asset, domain_id: int, *, lock: bool = False
) -> bool:
    # Explicit/effective assignment is authoritative; ownership can fill only an unassigned scope.
    if not asset.scan_eligible or asset.status in {"archived", "missing"}:
        return False
    if asset.effective_domain_id is not None:
        return asset.effective_domain_id == domain_id
    ownership = resolve_ownership(asset, db)
    if ownership.effective is None or ownership.conflicts:
        return False
    owner_id = ownership.effective.owner.id
    domain = db.get(
        Domain,
        domain_id,
        populate_existing=True,
        with_for_update={"read": True, "of": Domain} if lock else None,
    )
    if domain is not None and domain.functional_owner_id == owner_id:
        return True
    statement = select(UserDomainResponsibility.id).where(
        UserDomainResponsibility.user_id == owner_id,
        UserDomainResponsibility.domain_id == domain_id,
    )
    if lock:
        statement = statement.with_for_update(read=True)
    return db.scalar(statement.limit(1)) is not None


def resolve_endpoint(
    db: Session, identity: ApplicationLineageEndpoint, actor: ApplicationPrincipal
) -> Asset:
    # Exact case-sensitive locators never fall back to display names, prefixes or another Source.
    statement = (
        select(Asset).order_by(Asset.id).execution_options(populate_existing=True)
    )
    if identity.asset_id is not None:
        statement = statement.where(Asset.id == identity.asset_id)
    if identity.qualified_name is not None:
        statement = statement.where(
            Asset.external_qualified_name.collate("C") == identity.qualified_name
        )
    if identity.source_system_id is not None:
        statement = statement.where(Asset.source_system_id == identity.source_system_id)
    matches = []
    for asset in db.scalars(statement):
        if eligible_domain(db, asset, actor.domain_id):
            matches.append(asset)
            if len(matches) == 2:
                break
    if not matches:
        raise HTTPException(
            404, "Lineage Asset not found in the application's permitted domain"
        )
    if len(matches) != 1:
        raise HTTPException(
            409, "Qualified Name is ambiguous; supply asset_id or source_system_id"
        )
    return matches[0]


def ancestor_ids(db: Session, identifiers: set[int]) -> set[int]:
    # UNION terminates cycles and includes every containment ancestor that may supply inherited ownership.
    ancestors = (
        select(Asset.id)
        .where(Asset.id.in_(identifiers))
        .cte("lineage_ancestors", recursive=True)
    )
    ancestors = ancestors.union(
        select(AssetRelationship.source_asset_id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(ancestors, ancestors.c.id == AssetRelationship.target_asset_id)
        .where(AssetRelationshipType.code == "contains")
    )
    return set(db.scalars(select(ancestors.c.id)))


def locked_assets(
    db: Session, identifiers: set[int], actor: ApplicationPrincipal
) -> dict[int, Asset]:
    # Lock endpoint and inherited-owner records in stable order before rechecking mutable authority.
    locked: dict[int, Asset] = {}
    for _ in range(3):
        required = ancestor_ids(db, identifiers)
        rows = db.scalars(
            select(Asset)
            .where(Asset.id.in_(required))
            .order_by(Asset.id)
            .with_for_update(of=Asset)
            .execution_options(populate_existing=True)
        )
        locked.update((asset.id, asset) for asset in rows)
        if ancestor_ids(db, identifiers) <= locked.keys():
            break
    else:
        raise HTTPException(
            409, "Asset ownership hierarchy changed; retry with current identities"
        )
    # Source defaults participate in effective-domain resolution and cannot change midway through a write.
    source_ids = {
        asset.source_system_id
        for asset in locked.values()
        if asset.source_system_id is not None
    }
    list(
        db.scalars(
            select(SourceSystem)
            .where(SourceSystem.id.in_(source_ids))
            .order_by(SourceSystem.id)
            .with_for_update(read=True, of=SourceSystem)
            .execution_options(populate_existing=True)
        )
    )
    for identifier in identifiers:
        if identifier not in locked or not eligible_domain(
            db, locked[identifier], actor.domain_id, lock=True
        ):
            raise HTTPException(
                404, "Lineage Asset not found in the application's permitted domain"
            )
    return {identifier: locked[identifier] for identifier in identifiers}


def owned(edge: AssetRelationship, actor: ApplicationPrincipal) -> bool:
    # Only the creating application may maintain this edge; no input field can nominate an owner.
    metadata = edge.metadata_json or {}
    return (
        edge.relationship_type.code == "data_flow"
        and metadata.get("origin") == "external_application"
        and metadata.get("application_id") == actor.application_id
    )


def receipt(
    edge: AssetRelationship, assets: dict[int, Asset], actor: ApplicationPrincipal
) -> ApplicationOwnedLineage:
    # Return safe resolved identities rather than the shared edge's arbitrary metadata payload.
    def endpoint(identifier: int) -> ApplicationRelatedAsset:
        # A caller can retain stable IDs even when the requested locator changes later.
        asset = assets[identifier]
        return ApplicationRelatedAsset(
            id=asset.id,
            name=asset.name,
            display_name=asset.display_name,
            asset_type=asset.asset_type.code,
            qualified_name=asset.external_qualified_name,
        )

    metadata = edge.metadata_json or {}
    return ApplicationOwnedLineage(
        id=edge.id,
        application_id=actor.application_id,
        domain_id=actor.domain_id,
        source=endpoint(edge.source_asset_id),
        target=endpoint(edge.target_asset_id),
        description=metadata.get("description", ""),
        transformation=metadata.get("transformation"),
        created_at=edge.created_at,
        updated_at=edge.updated_at,
    )


def require_contributions(
    db: Session, actor: ApplicationPrincipal, assets: dict[int, Asset]
) -> None:
    # Owner-based fallback still respects both the unassigned Asset boundary and the accountable token domain.
    domains = {
        actor.domain_id,
        *(asset.effective_domain_id for asset in assets.values()),
    }
    require_contribution(
        db,
        actor,
        authorized=True,
        action=ContributionAction.RELATIONSHIPS,
        scopes=[
            ContributionScope(ContributionSubject.DATA_ASSET, domain)
            for domain in domains
        ],
    )


def save(
    data: ApplicationLineageWrite, db: Session, actor: ApplicationPrincipal
) -> ApplicationOwnedLineage:
    # Resolve each side independently, then revalidate both under locks before any graph change.
    try:
        actor = authority(db, actor, write=True)
        source = resolve_endpoint(db, data.source, actor)
        target = resolve_endpoint(db, data.target, actor)
        assets = locked_assets(db, {source.id, target.id}, actor)
        # Qualified Names are mutable locators: a concurrent rename must not silently target the old match.
        for identity, asset in (
            (data.source, assets[source.id]),
            (data.target, assets[target.id]),
        ):
            if (
                identity.qualified_name is not None
                and asset.external_qualified_name != identity.qualified_name
            ):
                raise HTTPException(
                    409, "Asset Qualified Name changed; resolve the endpoint again"
                )
            if (
                identity.source_system_id is not None
                and asset.source_system_id != identity.source_system_id
            ):
                raise HTTPException(
                    409, "Asset Source changed; resolve the endpoint again"
                )
        relation_type = db.scalar(
            select(AssetRelationshipType)
            .where(AssetRelationshipType.code == "data_flow")
            .with_for_update(read=True, of=AssetRelationshipType)
        )
        if relation_type is None or not relation_type.is_active:
            raise HTTPException(409, "Data Flow relationship type is unavailable")
        if any(
            not asset.asset_type.is_active
            or asset.asset_type.code not in {"table", "view", "column", "collection"}
            for asset in assets.values()
        ):
            raise HTTPException(
                422,
                "Lineage requires active technical Table, View, Column or Dataset Collection types",
            )
        validate_relationship(relation_type, assets[source.id], assets[target.id])
        require_contributions(db, actor, assets)
        edge = db.scalar(
            select(AssetRelationship)
            .where(
                AssetRelationship.relationship_type_id == relation_type.id,
                AssetRelationship.source_asset_id == source.id,
                AssetRelationship.target_asset_id == target.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if edge is not None and not owned(edge, actor):
            raise HTTPException(
                409, "Lineage already exists and is managed by another producer"
            )
        set_audit_actor(db, actor)
        metadata = {
            "origin": "external_application",
            "application_id": actor.application_id,
            "description": data.description,
            "transformation": data.transformation.model_dump()
            if data.transformation
            else None,
        }
        if edge is None:
            edge = AssetRelationship(
                relationship_type_id=relation_type.id,
                source_asset_id=source.id,
                target_asset_id=target.id,
                metadata_json=metadata,
            )
            db.add(edge)
        else:
            # Preserve additional trusted evidence fields when replacing the application's own description.
            merged = (edge.metadata_json or {}) | metadata
            if edge.metadata_json != merged:
                edge.metadata_json = merged
        db.flush()
        db.refresh(edge)
        result = receipt(edge, assets, actor)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Lineage changed concurrently; read current lineage before retrying"
        ) from None
    except DBAPIError as error:
        # Ownership and scan lock conflicts abort cleanly; retries never expose database internals.
        db.rollback()
        if sqlstate(error) in RETRYABLE_TRANSACTION_STATES:
            raise HTTPException(
                409, "Lineage scope changed concurrently; reconcile and retry"
            ) from None
        raise
    except Exception:
        db.rollback()
        raise


def read(
    edge_id: int, db: Session, actor: ApplicationPrincipal
) -> ApplicationOwnedLineage:
    # Known receipts may include owner-qualified unassigned Assets without widening general Asset discovery.
    actor = authority(db, actor, write=False)
    edge = db.get(AssetRelationship, edge_id, populate_existing=True)
    if edge is None or not owned(edge, actor):
        raise HTTPException(404, "Application lineage not found")
    assets = {}
    for identifier in (edge.source_asset_id, edge.target_asset_id):
        asset = resolve_endpoint(
            db, ApplicationLineageEndpoint(asset_id=identifier), actor
        )
        assets[identifier] = asset
    return receipt(edge, assets, actor)


def delete(edge_id: int, db: Session, actor: ApplicationPrincipal) -> None:
    # Retraction cannot erase another application, human, or provider's graph evidence.
    try:
        actor = authority(db, actor, write=True)
        initial = db.get(AssetRelationship, edge_id, populate_existing=True)
        if initial is None or not owned(initial, actor):
            raise HTTPException(404, "Application lineage not found")
        assets = locked_assets(
            db, {initial.source_asset_id, initial.target_asset_id}, actor
        )
        edge = db.get(
            AssetRelationship, edge_id, populate_existing=True, with_for_update=True
        )
        if (
            edge is None
            or not owned(edge, actor)
            or {edge.source_asset_id, edge.target_asset_id} != assets.keys()
        ):
            raise HTTPException(409, "Lineage changed concurrently")
        if (
            db.scalar(
                select(SourceLineageObservation.id)
                .where(SourceLineageObservation.relationship_id == edge.id)
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(
                409, "Provider observations retain this lineage; it cannot be deleted"
            )
        require_contributions(db, actor, assets)
        set_audit_actor(db, actor)
        db.delete(edge)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Retained evidence prevents lineage deletion"
        ) from None
    except DBAPIError as error:
        # Retraction shares creation's retryable transaction-conflict behavior.
        db.rollback()
        if sqlstate(error) in RETRYABLE_TRANSACTION_STATES:
            raise HTTPException(
                409, "Lineage scope changed concurrently; reconcile and retry"
            ) from None
        raise
    except Exception:
        db.rollback()
        raise
