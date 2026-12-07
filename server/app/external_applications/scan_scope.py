"""Bounded persisted catalog selection using the existing application authority rules."""

from collections.abc import Iterator, Sequence

from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import exists, literal_column, or_, select
from sqlalchemy.orm import Session, load_only
from sqlalchemy.sql.elements import ColumnElement

from app.assets.model import Asset
from app.external_applications.scan_authorization import (
    CatalogSource,
    catalog_decision,
    catalog_proof,
    prepare_catalog_source,
    unavailable,
)
from app.external_applications.scan_schemas import ScanScopeItem, ScanScopePage
from app.source_systems.filter_group_model import FilterGroupPolicy
from app.source_systems.model import SourceSystem
from app.source_systems.scan_model import DiscoveredContainer

WINDOW = 200


def explicit_assignment() -> ColumnElement[bool]:
    # Policy-derived values are not explicit; C comparison preserves the live authorizer's exact Python mode checks.
    return or_(
        Asset.data_domain_id.is_not(None),
        Asset.assignment_mode.collate("C") != literal_column("'inherited'"),
    )


def veto_statement(domain_id: int, source_id: int, identifiers: Sequence[int]):
    # Separate exact-root and C-collated descendant probes retain existing case semantics and their indexes.
    catalog = DiscoveredContainer
    incompatible = explicit_assignment() & or_(
        Asset.data_domain_id.is_distinct_from(domain_id),
        Asset.assignment_mode.collate("C").in_(["enterprise_shared", "unassigned"]),
    )
    # Distinct matching expressions keep the two locator collations from borrowing a source-only prefix path.
    root_scope = (Asset.source_system_id + literal_column("0")) == source_id
    descendant_scope = (Asset.source_system_id - literal_column("0")) == source_id
    root = exists().where(
        root_scope,
        incompatible,
        Asset.external_qualified_name
        == catalog.qualified_name.collate("marketplace_ai_ci"),
    )
    locator = Asset.external_qualified_name.collate("C")
    descendant = exists().where(
        descendant_scope,
        incompatible,
        locator >= catalog.qualified_name + "/",
        locator < catalog.qualified_name + "0",
    )
    return (
        select(catalog.id)
        .where(
            catalog.source_system_id == source_id,
            catalog.id.in_(identifiers),
            or_(root, descendant),
        )
        .execution_options(include_excluded_assets=True)
    )


def candidates(db: Session) -> Iterator[CatalogSource]:
    # Structural impossibilities are skipped without exposing names; mappings, not Source defaults, decide the Data Domain.
    cursor = 0
    while identifiers := list(
        db.scalars(
            select(SourceSystem.id)
            .where(
                SourceSystem.id > cursor,
                SourceSystem.is_active.is_(True),
                SourceSystem.is_deleting.is_(False),
                SourceSystem.source_type.in_(
                    ["unity_catalog", "databricks_unity_catalog"]
                ),
                SourceSystem.active_scan_policy_id.is_not(None),
                exists().where(
                    DiscoveredContainer.source_system_id == SourceSystem.id,
                    DiscoveredContainer.kind == "catalog",
                ),
            )
            .order_by(SourceSystem.id)
            .limit(50)
        )
    ):
        for identifier in identifiers:
            cursor = identifier
            try:
                yield prepare_catalog_source(db, identifier)
            except HTTPException as error:
                if error.status_code != 404:
                    raise


def catalogs(db: Session, source_id: int) -> Iterator[list[DiscoveredContainer]]:
    # Keyset windows bound inventory hydration independently of the requested display offset.
    cursor = 0
    while rows := list(
        db.scalars(
            select(DiscoveredContainer)
            .where(
                DiscoveredContainer.source_system_id == source_id,
                DiscoveredContainer.kind == "catalog",
                DiscoveredContainer.id > cursor,
            )
            .options(
                load_only(
                    DiscoveredContainer.source_system_id,
                    DiscoveredContainer.kind,
                    DiscoveredContainer.name,
                    DiscoveredContainer.canonical_identity,
                    DiscoveredContainer.external_id,
                    DiscoveredContainer.qualified_name,
                    DiscoveredContainer.last_seen_at,
                    DiscoveredContainer.diagnostics,
                )
            )
            .order_by(DiscoveredContainer.id)
            .limit(WINDOW)
        )
    ):
        cursor = rows[-1].id
        yield rows


def overrides(
    db: Session, context: CatalogSource, catalog: DiscoveredContainer, domain_id: int
) -> list[JsonValue]:
    # Only page members need exact revision inputs; compact scalar tuples replace whole descendant Asset models.
    common = select(Asset.id, Asset.data_domain_id, Asset.assignment_mode).where(
        explicit_assignment()
    )
    locator = Asset.external_qualified_name.collate("C")
    root = common.where(
        (Asset.source_system_id + literal_column("0")) == context.source.id,
        Asset.external_qualified_name == catalog.qualified_name,
    )
    descendants = common.where(
        (Asset.source_system_id - literal_column("0")) == context.source.id,
        locator >= catalog.qualified_name + "/",
        locator < catalog.qualified_name + "0",
    )
    values: list[JsonValue] = []
    for identifier, domain, mode in db.execute(
        root.union(descendants).execution_options(include_excluded_assets=True)
    ):
        # A concurrent assignment change may veto this page member; it is never silently filtered after pagination.
        if domain != domain_id or mode in {"enterprise_shared", "unassigned"}:
            raise unavailable()
        values.append([identifier, domain, mode])
    return values


def list_scope(db: Session, domain_id: int, offset: int, limit: int) -> ScanScopePage:
    # Exact totals require all candidate decisions; retain only the requested authorized page in Python.
    total = 0
    page: list[tuple[CatalogSource, DiscoveredContainer, int | None]] = []
    for context in candidates(db):
        for window in catalogs(db, context.source.id):
            allowed = []
            for catalog in window:
                try:
                    decision = catalog_decision(context, catalog, domain_id)
                except HTTPException as error:
                    if error.status_code != 404:
                        raise
                    continue
                allowed.append((catalog, decision.group_policy_id))
            if not allowed:
                continue
            blocked = set(
                db.scalars(
                    veto_statement(
                        domain_id,
                        context.source.id,
                        [catalog.id for catalog, _ in allowed],
                    )
                )
            )
            for catalog, group_policy_id in allowed:
                if catalog.id in blocked:
                    continue
                if offset <= total < offset + limit:
                    page.append((context, catalog, group_policy_id))
                total += 1
    group_ids = {group for _, _, group in page if group is not None}
    versions = (
        dict(
            db.execute(
                select(FilterGroupPolicy.id, FilterGroupPolicy.version).where(
                    FilterGroupPolicy.id.in_(group_ids)
                )
            ).all()
        )
        if group_ids
        else {}
    )
    items = []
    for context, catalog, group_id in page:
        if group_id is not None and group_id not in versions:
            raise unavailable()
        proof = catalog_proof(
            context, catalog, domain_id, overrides(db, context, catalog, domain_id)
        )
        items.append(
            ScanScopeItem(
                source_system_id=context.source.id,
                source_system_name=context.source.name,
                catalog_id=catalog.id,
                catalog_name=catalog.name,
                qualified_name=catalog.qualified_name,
                effective_domain_id=domain_id,
                source_policy_id=context.policy.id,
                source_policy_version=context.policy.version,
                group_policy_id=group_id,
                group_policy_version=versions.get(group_id)
                if group_id is not None
                else None,
                scope_revision=proof.revision,
                last_observed_at=catalog.last_seen_at,
            )
        )
    return ScanScopePage(
        domain_id=domain_id, items=items, total=total, offset=offset, limit=limit
    )
