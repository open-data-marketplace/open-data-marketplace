"""Apply discovered Assets and relationships inside the scan's fenced write unit."""

from collections import Counter

from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import select, true
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.orm import Session

from app.assets import source_sync_service as sync
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetRelationship,
    AssetRelationshipType,
)
from app.assets.relationship_service import validate_relationship
from app.assets.source_batch import current_batch, locator_lookup
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import ContributionScope
from app.connectors.models import (
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
)
from app.source_systems.model import SourceSystem
from app.source_systems.scan_context import RunContext, SyncFailure, namespace_chain
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import SCHEMA_KINDS, ContainerInput, Decision
from app.source_systems.scan_service import resolve_asset, upsert_discovered_container

OWNERSHIP_KEY = "_source_sync"


TYPE_COUNTERS = {
    "catalog": "databases_discovered",
    "database": "databases_discovered",
    "schema": "schemas_discovered",
    "collection": "collections_discovered",
    "field": "fields_discovered",
    "table": "tables_discovered",
    "view": "views_discovered",
    "column": "columns_discovered",
}


def _by_name(
    db: Session, context: RunContext, name: str, *, observed_only: bool = True
) -> Asset | None:
    # Parent locators resolve only objects observed by this run; retained historical names are not identity claims.
    cached, candidates = locator_lookup(db, context.source_id, name)
    if cached:
        candidates = [
            asset
            for asset in candidates
            if (not observed_only or asset.last_seen_at == context.started_at)
            and (
                not observed_only
                or not context.policy.observed_parents_must_be_discovered
                or asset.origin == "discovered"
            )
        ]
        if len(candidates) > 1:
            raise MultipleResultsFound()
        return candidates[0] if candidates else None
    return db.scalars(
        select(Asset)
        .where(
            Asset.source_system_id == context.source_id,
            Asset.external_qualified_name.collate("C") == name,
            Asset.last_seen_at == context.started_at if observed_only else true(),
            Asset.origin == "discovered"
            if observed_only and context.policy.observed_parents_must_be_discovered
            else true(),
        )
        .execution_options(include_excluded_assets=True)
    ).one_or_none()


def apply_asset(
    db: Session,
    context: RunContext,
    item: DiscoveredAsset,
    counts: Counter[str],
    contribution_scopes: list[ContributionScope],
    assignment: tuple[list[ContainerInput], Decision] | None = None,
) -> None:
    # Resolve identity and parent visibility before applying an observed Asset.
    asset_type = sync.resolve_asset_type(db, item.asset_type_code)
    scope_root, external_id = context.policy.identity(item)
    container_type: str | None = None
    parent_name = context.policy.container(item)
    if parent_name is not None:
        parent = _by_name(db, context, parent_name)
        if parent is None or parent.last_seen_at != context.started_at:
            raise SyncFailure(
                "missing_parent", "Discovery must report parents before columns"
            )
        container_type = parent.asset_type.code
    from app.unity_catalog.sync.application import current

    application = current(db)
    if application is None:
        existing, external_id = context.policy.match_asset(
            db,
            context.source_id,
            context.run_id,
            item,
            parent if parent_name is not None else None,
            asset_type,
        )
    else:
        # The accepted claim was rematched in SQL against locked current targets, not trusted from stale classification.
        from app.unity_catalog.connector.identity import evolve_type

        existing, external_id = application.matches[item.external_qualified_name]
        if existing is not None:
            evolve_type(db, existing, asset_type)
            existing.external_id = external_id

    from app.unity_catalog.sync.comparison import check_match

    check_match(db, item, existing, external_id)
    if existing is not None:
        contribution_scopes.extend(
            [
                ContributionScope(
                    CS.CATALOG_SCAN,
                    existing.resolve_domain_id(
                        application.source if application is not None else None
                    ),
                )
            ]
        )
    from app.external_applications.scan_execution import observation

    observation(db, context.run_id, item, existing)
    if existing is not None and existing.last_seen_at == context.started_at:
        raise SyncFailure(
            "duplicate_identity", "Discovery reported a duplicate asset identity"
        )
    # Metadata reuse is separate from mapping evaluation and from accepted-generation presence.
    if application is not None and existing is not None:
        source = application.source
        mapping_chain, mapping_decision = (
            assignment
            if assignment is not None
            else (
                namespace_chain(
                    context, source, item.external_qualified_name, item.asset_type_code
                ),
                None,
            )
        )
        if mapping_decision is None:
            mapping_decision = evaluate(
                context.evaluation, mapping_chain, context.source_domain_id
            )
        owner_name = next(
            (
                node.canonical_identity
                for node in reversed(mapping_chain)
                if node.kind != "table"
            ),
            None,
        )
        mapping_container = (
            application.inventory.get(owner_name) if owner_name else None
        )
        existing = application.prepare_mapping(
            db,
            existing,
            mapping_decision,
            mapping_container.id if mapping_container else None,
        )
    metadata_unchanged = (
        application is not None
        and existing is not None
        and existing.id in application.snapshots
    )
    previous_attributes = {}
    if metadata_unchanged:
        assert application is not None and existing is not None
        if not asset_type.is_active:
            raise HTTPException(status_code=422, detail="Asset type is not active")
        # The locked target and child versions still match the accepted exact comparison; do not rewrite provider content.
        result = sync.UpsertResult(asset=existing, created=False, changed=False)
        application.observe(existing)
    else:
        metadata: dict[str, JsonValue] = (
            dict(existing.metadata_json or {}) if existing else {}
        )
        previous_owner = metadata.get(OWNERSHIP_KEY)
        previous_attributes = (
            previous_owner.get("attributes", {})
            if isinstance(previous_owner, dict)
            else {}
        )
        owner: dict[str, JsonValue] = {
            "connector_type": context.configuration.connector_type,
            "scope_root": scope_root,
            "container_type": container_type,
            "identity_base": context.policy.identity_base(item, external_id),
        }
        description = item.description if existing is None else sync.UNSET
        if context.policy.managed_field_ownership:
            from app.assets.source_metadata import provider_fields

            # Keep existing curated text, unavailable technical values and retained definitions across scans.
            observed = provider_fields(
                previous_owner if isinstance(previous_owner, dict) else {},
                item,
                new=existing is None,
            )
            owner = {**observed, **owner}
            fields = observed["field_ownership"]
            if (
                isinstance(fields, dict)
                and fields.get("description") == "source"
                and "description" in item.model_fields_set
            ):
                description = item.description
        else:
            owner.update(
                properties=item.metadata_json or {}, attributes=item.attributes
            )
        from app.data_products.release_compatibility import connector_schema_facts

        # Health checks use only facts actually reported in this run, never older retained provider values.
        owner["schema_observation"] = {
            "facts": connector_schema_facts(
                {
                    "_source_sync": {
                        "connector_type": context.configuration.connector_type,
                        "properties": item.metadata_json or {},
                        "attributes": item.attributes,
                    }
                },
                item.asset_type_code,
            ),
        }
        metadata[OWNERSHIP_KEY] = owner
        result = sync.upsert_asset_from_source(
            db,
            source_system=db.get_one(SourceSystem, context.source_id),
            asset_type=asset_type,
            name=item.name,
            external_id=external_id,
            external_qualified_name=item.external_qualified_name,
            display_name=item.display_name if existing is None else sync.UNSET,
            description=description,
            external_url=item.external_url
            if item.external_url is not None
            else sync.UNSET,
            metadata_json=metadata,
            seen_at=context.started_at,
            matched=existing
            if current_batch(db, context.source_id) is not None
            else sync.UNSET,
        )
    # Resolve assignments with the pinned policy after identity reconciliation.
    source = db.get_one(SourceSystem, context.source_id)
    # The pinned mapping decision is invariant inside this transaction; live authorization is still checked above.
    if assignment is None:
        chain = namespace_chain(
            context, source, item.external_qualified_name, item.asset_type_code
        )
        decision = evaluate(context.evaluation, chain, context.source_domain_id)
    else:
        chain, decision = assignment
    owner_name = next(
        (node.canonical_identity for node in reversed(chain) if node.kind != "table"),
        None,
    )
    container = (
        application.inventory.get(owner_name)
        if application is not None and owner_name
        else db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == context.source_id,
                DiscoveredContainer.canonical_identity == owner_name,
            )
        )
        if owner_name
        else None
    )
    target_domain = (
        result.asset.data_domain_id
        if result.asset.data_domain_id is not None
        else None
        if result.asset.assignment_mode in {"enterprise_shared", "unassigned"}
        else decision.domain_id
    )
    contribution_scopes.extend([ContributionScope(CS.CATALOG_SCAN, target_domain)])
    counts["domain_changes"] += (
        application.resolve_mapping(
            result.asset, decision, container.id if container else None
        )
        if application is not None
        else resolve_asset(
            result.asset,
            decision,
            context.scan_policy_id,
            container.id if container else None,
        )
    )
    if container is not None and item.asset_type_code in {
        "catalog",
        "database",
        "schema",
    }:
        container.imported_asset_id = result.asset.id
    if item.asset_type_code in SCHEMA_KINDS:

        def apply_inventory() -> None:
            # Inventory may reference only inserted Assets; deferred leaf creations join the same atomic receipt later.
            upsert_discovered_container(
                db,
                context.source_id,
                context.run_id,
                context.started_at,
                item,
                chain,
                asset=result.asset,
                parent=parent if parent_name is not None else None,
            )

        if (
            application is not None
            and application.defer_column_writes
            and item.asset_type_code == "column"
            and result.created
        ):
            application.pending_inventory.append(apply_inventory)
        else:
            apply_inventory()

    def apply_values() -> None:
        # Parent-first Asset resolution precedes typed attributes, receipt validation and counter attribution.
        batch_cache = current_batch(db, context.source_id)
        known = (
            {definition.code for definition in batch_cache.definitions[asset_type.id]}
            if batch_cache is not None and asset_type.id in batch_cache.definitions
            else set(
                db.scalars(
                    select(AssetAttributeType.code).where(
                        AssetAttributeType.asset_type_id == asset_type.id,
                        AssetAttributeType.is_active.is_(True),
                    )
                )
            )
        )
        values = {
            code: value for code, value in item.attributes.items() if code in known
        }
        if not context.policy.managed_field_ownership and isinstance(
            previous_attributes, dict
        ):
            for code in previous_attributes:
                if code in known and code not in values:
                    values[code] = None
        attribute_changes = (
            sync.upsert_asset_attributes(
                db,
                result.asset,
                values,
                on_change=lambda count: counts.update({"attributes_updated": count}),
            )
            if values and not metadata_unchanged
            else False
        )
        counts["assets_discovered"] += 1
        counter = TYPE_COUNTERS.get(item.asset_type_code)
        if counter is not None:
            counts[counter] += 1
        category = (
            "assets_created"
            if result.created
            else (
                "assets_updated"
                if result.changed or attribute_changes
                else "assets_unchanged"
            )
        )
        counts[category] += 1
        from app.unity_catalog.sync.scope_progress import record_scope_asset

        record_scope_asset(db, item, category)
        from app.source_systems.scope_history import record_applied

        record_applied(db, item, category)
        from app.unity_catalog.sync.comparison import after_asset

        after_asset(db, item, result.asset, category)

    if application is None:
        apply_values()
    else:
        application.pending.append(apply_values)


def apply_relationships(
    db: Session,
    context: RunContext,
    batch: DiscoveryBatch,
    counts: Counter[str],
    contribution_scopes: list[ContributionScope],
) -> None:
    edges = list(batch.relationships)
    # Delegated table exclusions also govern their containment and columns, so retain each observed endpoint's kind.
    asset_kinds = {
        item.external_qualified_name: item.asset_type_code for item in batch.assets
    }
    edges.extend(
        DiscoveredRelationship(
            relationship_type_code=item.parent_relationship_type_code,
            source_external_qualified_name=item.parent_external_qualified_name,
            target_external_qualified_name=item.external_qualified_name,
        )
        for item in batch.assets
        if item.parent_external_qualified_name is not None
    )
    seen: set[tuple[str, str, str]] = set()
    for edge in edges:
        key = (
            edge.relationship_type_code,
            edge.source_external_qualified_name,
            edge.target_external_qualified_name,
        )
        if key in seen:
            continue
        seen.add(key)
        batch_cache = current_batch(db, context.source_id)
        relationship_type = (
            batch_cache.relationship_types.get(edge.relationship_type_code)
            if batch_cache is not None
            else None
        )
        if relationship_type is None:
            relationship_type = db.scalar(
                select(AssetRelationshipType).where(
                    AssetRelationshipType.code == edge.relationship_type_code,
                    AssetRelationshipType.is_active.is_(True),
                )
            )
        if relationship_type is None:
            raise SyncFailure(
                "relationship_type_unavailable",
                "Required relationship type is missing or inactive",
            )
        system = db.get_one(SourceSystem, context.source_id)
        if not all(
            evaluate(
                context.evaluation,
                namespace_chain(context, system, name, asset_kinds.get(name)),
                context.source_domain_id,
            ).eligible
            for name in (
                edge.source_external_qualified_name,
                edge.target_external_qualified_name,
            )
        ):
            continue
        source = _by_name(db, context, edge.source_external_qualified_name)
        target = _by_name(db, context, edge.target_external_qualified_name)
        if (
            source is None
            or target is None
            or (
                source.last_seen_at != context.started_at
                or target.last_seen_at != context.started_at
            )
        ):
            raise SyncFailure(
                "unresolved_relationship",
                "Relationship endpoints must be discovered before their relationship",
            )
        contribution_scopes.extend(
            [
                ContributionScope(CS.CATALOG_SCAN, source.resolve_domain_id()),
                ContributionScope(CS.CATALOG_SCAN, target.resolve_domain_id()),
            ]
        )
        cached_edges = batch_cache is not None and target.id in batch_cache.edge_targets
        existing = (
            batch_cache.edges.get((relationship_type.id, source.id, target.id))
            if cached_edges and batch_cache is not None
            else db.scalar(
                select(AssetRelationship).where(
                    AssetRelationship.relationship_type_id == relationship_type.id,
                    AssetRelationship.source_asset_id == source.id,
                    AssetRelationship.target_asset_id == target.id,
                )
            )
        )
        # Existing manual/governance edges are not adopted or rewritten.
        previous_owner = (
            (existing.metadata_json or {}).get(OWNERSHIP_KEY) if existing else None
        )
        owned = existing is None or (
            isinstance(previous_owner, dict)
            and previous_owner.get("source_system_id") == context.source_id
        )
        metadata: dict[str, JsonValue] = (
            dict(existing.metadata_json or {}) if existing else {}
        )
        metadata[OWNERSHIP_KEY] = {
            "source_system_id": context.source_id,
            "connector_type": context.configuration.connector_type,
            "properties": edge.metadata_json or {},
        }
        validate_relationship(relationship_type, source, target)
        if (
            context.policy.replace_owned_containment
            and edge.relationship_type_code == "contains"
        ):
            previous_edges = (
                batch_cache.incoming[target.id]
                if cached_edges and batch_cache is not None
                else list(
                    db.scalars(
                        select(AssetRelationship).where(
                            AssetRelationship.relationship_type_id
                            == relationship_type.id,
                            AssetRelationship.target_asset_id == target.id,
                            AssetRelationship.source_asset_id != source.id,
                        )
                    )
                )
            )
            for previous in list(previous_edges):
                if (
                    previous.relationship_type_id != relationship_type.id
                    or previous.source_asset_id == source.id
                ):
                    continue
                previous_sync = (previous.metadata_json or {}).get(OWNERSHIP_KEY)
                if (
                    isinstance(previous_sync, dict)
                    and previous_sync.get("source_system_id") == context.source_id
                ):
                    # Physical containment follows the verified identity when a provider moves the same object.
                    from app.external_applications.scan_execution import prior_parent

                    prior_parent(db, context.run_id, previous.source_asset)
                    db.delete(previous)
                    if batch_cache is not None:
                        batch_cache.edges.pop(
                            (
                                previous.relationship_type_id,
                                previous.source_asset_id,
                                previous.target_asset_id,
                            ),
                            None,
                        )
                        batch_cache.incoming[target.id] = [
                            row
                            for row in batch_cache.incoming[target.id]
                            if row.id != previous.id
                        ]
        result = sync.upsert_asset_relationship(
            db,
            relationship_type=relationship_type,
            source=source,
            target=target,
            metadata_json=metadata if owned else sync.UNSET,
            matched=existing if cached_edges else sync.UNSET,
        )
        if result.created and batch_cache is not None:
            batch_cache.remember_edge(result.relationship)
        counts["relationships_created"] += int(result.created)
