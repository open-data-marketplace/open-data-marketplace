"""Shared effective-domain and scan visibility invariants for all catalogue consumers."""

from typing import TYPE_CHECKING, cast

from sqlalchemy import event, inspect
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.assets.model import Asset, AssetRelationship

if TYPE_CHECKING:
    from app.source_systems.model import SourceSystem
    from app.source_systems.scan_schemas import ContainerInput, NamespaceKind


def _assignment_chain(
    db: Session, source: "SourceSystem", name: str | None
) -> list["ContainerInput"]:
    # Namespace syntax is stable within a transaction; authority and domain decisions remain live.
    from app.connectors import create_default_registry
    from app.source_systems.scan_service import chain_for_name

    if not name or "://" not in name:
        return []
    scheme = name.partition("://")[0]
    namespaces = cast(
        "dict[str, tuple[NamespaceKind, ...]]",
        db.info.setdefault("asset_assignment_namespaces", {}),
    )
    if scheme not in namespaces:
        # Resolve optional connector drivers once per session, rather than once for every imported Asset.
        profile = create_default_registry().configuration(scheme)
        namespaces[scheme] = (
            tuple(profile.container_kinds) if profile else ("database",)
        )
    return chain_for_name(source, name, container_kinds=namespaces[scheme])


@event.listens_for(Session, "do_orm_execute")
def eligible_catalogue(state: ORMExecuteState) -> None:
    # Search, agents, exports and Product selectors share the same backend eligibility boundary.
    if (
        state.is_select
        and not state.execution_options.get("include_excluded_assets")
        and not state.session.info.get("include_excluded_assets")
    ):
        state.statement = state.statement.options(
            with_loader_criteria(
                Asset,
                lambda entity: (
                    entity.scan_eligible.is_(True)
                    & entity.marketplace_retired_at.is_(None)
                ),
                include_aliases=True,
            ),
            # Hide edges whose endpoints are outside discovery while retaining the stored relationships.
            with_loader_criteria(
                AssetRelationship,
                AssetRelationship.source_asset.has(
                    Asset.scan_eligible.is_(True)
                    & Asset.marketplace_retired_at.is_(None)
                )
                & AssetRelationship.target_asset.has(
                    Asset.scan_eligible.is_(True)
                    & Asset.marketplace_retired_at.is_(None)
                ),
                include_aliases=True,
            ),
        )


@event.listens_for(Session, "before_flush", insert=True)
def resolve_changed_assignments(
    db: Session, _context: object, _instances: object
) -> None:
    # Generic Asset writes may change explicit domains, but cannot leave effective values stale.
    from fastapi import HTTPException

    from app.source_systems.model import SourceSystem
    from app.source_systems.scan_evaluator import EvaluationPolicy, evaluate
    from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
    from app.source_systems.scan_service import (
        policy_settings,
        resolve_asset,
    )

    # Imported inventory references are validated even for trusted service and worker entry points.
    for container in list(db.new) + list(db.dirty):
        if (
            isinstance(container, DiscoveredContainer)
            and container.imported_asset_id is not None
        ):
            # Bounded import context supplies the same source-ownership validation without one SELECT per inventory row.
            from app.assets.source_batch import current_batch

            batch = current_batch(db, container.source_system_id)
            imported = (
                batch.by_id.get(container.imported_asset_id)
                if batch is not None
                else None
            )
            if imported is None:
                imported = db.get(
                    Asset,
                    container.imported_asset_id,
                    execution_options={"include_excluded_assets": True},
                )
            if (
                imported is None
                or imported.source_system_id != container.source_system_id
            ):
                raise HTTPException(
                    422,
                    "Imported container Asset must belong to the same Source System",
                )
    for asset in list(db.new) + list(db.dirty):
        if not isinstance(asset, Asset):
            continue
        state = inspect(asset)
        if asset.assignment_resolved_at is not None and not any(
            state.attrs[field].history.has_changes()
            for field in (
                "data_domain_id",
                "source_system_id",
                "assignment_mode",
                "external_qualified_name",
                "asset_type_id",
            )
        ):
            continue
        source = (
            db.get(SourceSystem, asset.source_system_id)
            if asset.source_system_id
            else None
        )
        record = (
            db.get(ScanPolicy, source.active_scan_policy_id)
            if source and source.active_scan_policy_id
            else None
        )
        from app.source_systems.filter_group_service import evaluation

        pinned = db.info.get("scan_evaluation")
        decision = evaluate(
            pinned
            if isinstance(pinned, EvaluationPolicy)
            else evaluation(db, source)
            if source is not None
            else policy_settings(db, record),
            _assignment_chain(db, source, asset.external_qualified_name)
            if source
            else [],
            pinned.delegation.source_domain_id
            if isinstance(pinned, EvaluationPolicy) and pinned.delegation is not None
            else source.data_domain_id
            if source
            else None,
        )
        if source is None:
            decision.domain_kind, decision.domain_id = "unassigned", None
        resolve_asset(asset, decision, record.id if record else None)
