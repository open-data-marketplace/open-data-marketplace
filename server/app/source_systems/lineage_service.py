"""Resolve both eligible endpoints and retain additive, independently audited evidence."""

import json
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from typing import TYPE_CHECKING, get_args

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import or_, select, true
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.relationship_service import validate_relationship
from app.assets.service import _utcnow
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.connectors.base import MetadataConnector
from app.connectors.errors import ConnectorError, ConnectorErrorCode
from app.connectors.lineage import LineageIdentity, LineageProvider
from app.source_systems.execution_lease import LeaseLost, ScanCancelled
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.lineage_schemas import LineageOutcome, SourceLineageSettings
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_service import chain_for_name
from app.source_systems.telemetry import measured_phase

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext

_CONNECTOR_DIAGNOSTICS = frozenset(get_args(ConnectorErrorCode)) - {"test_failed"}


def configure_lineage(
    db: Session, source: SourceSystem, data: SourceLineageSettings
) -> None:
    """Apply validated settings inside the caller's authorized source configuration transaction."""

    from app.connectors import create_default_registry

    if (
        data.fixture is not None
        and not create_default_registry()
        .lineage_capability(source.source_type)
        .fixture_available
    ):
        raise HTTPException(
            422, "This connector does not support an associated lineage file provider"
        )
    source.import_lineage = data.import_lineage
    source.lineage_configuration = data.model_dump(
        mode="json", exclude={"import_lineage"}
    )


def eligible(asset: Asset, source: SourceSystem, context: "RunContext") -> bool:
    # The connector validates canonical identity and requested namespace limits, even for old manual Assets.
    try:
        context.policy.scope_root(asset.external_qualified_name or "")
    except ConnectorError:
        return False
    # Stored visibility and the pinned effective policy must independently permit both endpoints.
    return bool(
        asset.asset_type.code in context.policy.included_types
        and (
            asset.origin == "discovered"
            if context.job_kind == "lineage"
            else context.policy.lineage_identity_observed(asset, context.started_at)
        )
        and asset.scan_eligible
        and asset.status != "missing"
        and evaluate(
            context.evaluation,
            chain_for_name(
                source,
                asset.external_qualified_name,
                asset.asset_type.code,
                container_kinds=context.namespace_kinds,
            ),
            context.source_domain_id,
        ).eligible
    )


def _collect_lineage(
    context: "RunContext",
    connector: MetadataConnector | None,
    factory: Callable[[], Session],
    *,
    metadata_complete: bool,
    is_cancelled: Callable[[], bool],
    require_owner: Callable[[], None],
    adapter: LineageProvider | None = None,
) -> None:
    # Every page commits independently; lineage failures never roll back successful metadata batches.
    outcome = LineageOutcome()
    settings = SourceLineageSettings.model_validate(context.lineage_snapshot or {})
    if context.job_kind == "discovery" or not settings.import_lineage:
        _save_outcome(factory, context, outcome)
        return
    if adapter is not None:
        provider = adapter
    else:
        if connector is None:
            raise ValueError("A lineage adapter is required")
        provider = connector.lineage_provider(settings.fixture)
    capability = provider.capability
    outcome.provider, outcome.label = capability.provider, capability.label
    if not metadata_complete:
        outcome.status = "partial"
        outcome.diagnostics = ["metadata_incomplete_lineage_skipped"]
        _save_outcome(factory, context, outcome)
        return
    if not capability.supported:
        outcome.status, outcome.unsupported_capability = "unsupported", 1
        outcome.diagnostics = ["connector_lineage_unsupported"]
        _save_outcome(factory, context, outcome)
        return
    committed_created = committed_refreshed = 0
    try:
        with factory() as db:
            source = db.get_one(SourceSystem, context.source_id)
            # Existing unchanged Assets qualify. Bound memory and disclose truncated query coverage.
            catalog_boundary = (
                or_(
                    *(
                        Asset.external_qualified_name.collate("C").startswith(
                            root + "/", autoescape=True
                        )
                        for root in context.policy.roots(set(context.scope.catalogs))
                    )
                )
                if context.scope.catalogs
                else true()
            )
            candidates = list(
                db.scalars(
                    select(Asset)
                    .join(AssetType)
                    .where(
                        Asset.source_system_id == context.source_id,
                        AssetType.code.in_(provider.query_asset_types),
                        Asset.scan_eligible.is_(True),
                        Asset.status != "missing",
                        catalog_boundary,
                        accepted_endpoint(context)
                        if context.discovery_mode == "staged"
                        else true(),
                    )
                    .order_by(Asset.id)
                    .limit(10001)
                )
            )
            limited = len(candidates) > 10000
            identities = tuple(
                LineageIdentity(
                    qualified_name=a.external_qualified_name, external_id=a.external_id
                )
                for a in candidates[:10000]
                if a.external_qualified_name and eligible(a, source, context)
            )
        outcome.status = "success"
        seen: set[str] = set()
        resolved_keys: set[str] = set()
        refreshed_edges: set[int] = set()
        complete = False
        with closing(
            provider.fetch(identities, is_cancelled=is_cancelled, timeout_seconds=30)
        ) as pages:
            for index, page in enumerate(pages):
                require_owner()
                if complete or index >= 100 or is_cancelled():
                    outcome.status = "cancelled" if is_cancelled() else "partial"
                    outcome.errors += 1
                    outcome.diagnostics.append("lineage_collection_interrupted")
                    break
                if page.status != "success":
                    outcome.status = page.status
                    outcome.errors += int(page.status not in {"partial", "unsupported"})
                    # Preserve known connector categories without exposing raw provider text.
                    category = page.diagnostic
                    if category is None or category not in _CONNECTOR_DIAGNOSTICS:
                        category = page.status
                    outcome.diagnostics.append("provider_" + category)
                before_page = outcome.model_copy(deep=True)
                prior_resolved, prior_refreshed = (
                    set(resolved_keys),
                    set(refreshed_edges),
                )
                outcome.observations_fetched += len(page.observations)
                with factory() as db, db.begin():
                    from app.source_systems.sync_service import _running

                    _running(db, context.run_id, context.lease)
                    if context.discovery_mode == "staged":
                        from app.unity_catalog.sync.staging_model import (
                            StagedDiscovery,
                            StagedFinalizationReceipt,
                        )
                        from app.unity_catalog.sync.staging_store import digest

                        state = db.get_one(StagedDiscovery, context.run_id)
                        fingerprint = digest(page.model_dump(mode="json"))
                        previous = db.scalar(
                            select(StagedFinalizationReceipt).where(
                                StagedFinalizationReceipt.run_id == context.run_id,
                                StagedFinalizationReceipt.epoch == state.epoch,
                                StagedFinalizationReceipt.stage == "lineage_page",
                                StagedFinalizationReceipt.key == str(index),
                            )
                        )
                        if previous is not None:
                            if previous.payload.get("digest") != fingerprint:
                                outcome = before_page
                                outcome.status = "partial"
                                outcome.diagnostics.append("lineage_replay_changed")
                                break
                            outcome = LineageOutcome.model_validate(
                                previous.payload["outcome"]
                            )
                            seen.update(row.key() for row in page.observations)
                            resolved_keys.update(
                                TypeAdapter(list[str]).validate_python(
                                    previous.payload.get("resolved_keys", [])
                                )
                            )
                            refreshed_edges.update(
                                TypeAdapter(list[int]).validate_python(
                                    previous.payload.get("refreshed_edges", [])
                                )
                            )
                            committed_created, committed_refreshed = (
                                outcome.relationships_created,
                                outcome.relationships_refreshed,
                            )
                            complete = page.complete
                            continue
                    db.info["scan_evaluation"] = context.evaluation
                    source = db.get_one(SourceSystem, context.source_id)
                    names = {
                        endpoint.qualified_name
                        for row in page.observations
                        for endpoint in (row.upstream, row.downstream)
                    }
                    external_ids = {
                        endpoint.external_id
                        for row in page.observations
                        for endpoint in (row.upstream, row.downstream)
                        if endpoint.external_id is not None
                    }
                    candidates = list(
                        db.scalars(
                            select(Asset).where(
                                Asset.source_system_id == context.source_id,
                                or_(
                                    Asset.external_qualified_name.collate("C").in_(
                                        names
                                    ),
                                    Asset.external_id.collate("C").in_(external_ids),
                                ),
                                accepted_endpoint(context)
                                if context.discovery_mode == "staged"
                                else true(),
                            )
                        )
                    )
                    by_id = {
                        asset.external_id: asset
                        for asset in candidates
                        if asset.external_id is not None
                    }
                    by_name: dict[str, list[Asset]] = {}
                    for asset in candidates:
                        if asset.external_qualified_name is not None and (
                            eligible(asset, source, context)
                            if context.job_kind == "lineage"
                            else context.policy.lineage_identity_observed(
                                asset, context.started_at
                            )
                        ):
                            by_name.setdefault(
                                asset.external_qualified_name, []
                            ).append(asset)
                    relationship_type = db.scalar(
                        select(AssetRelationshipType).where(
                            AssetRelationshipType.code == "data_flow"
                        )
                    )
                    type_id = relationship_type.id if relationship_type else None
                    if type_id is None:
                        raise ValueError("Lineage metamodel unavailable")
                    contribution_scopes: list[ContributionScope] = []
                    for observation in page.observations:
                        key = observation.key()
                        if key in seen:
                            outcome.observations_deduplicated += 1
                            continue
                        seen.add(key)
                        resolved = []
                        for endpoint in (observation.upstream, observation.downstream):
                            if (
                                endpoint.qualified_name.partition("://")[2].split(
                                    "/", 1
                                )[0]
                                != context.source_code
                            ):
                                outcome.external_endpoints += 1
                                continue
                            matched_id = (
                                by_id.get(endpoint.external_id)
                                if endpoint.external_id is not None
                                else None
                            )
                            if matched_id is not None and (
                                endpoint.qualified_name.partition("://")[0]
                                != (matched_id.external_qualified_name or "").partition(
                                    "://"
                                )[0]
                            ):
                                # A known provider ID with a foreign locator is unresolved, not a scope exclusion.
                                outcome.unresolved_endpoints += 1
                                continue
                            try:
                                # A requested scope can narrow the pinned policy, never expand through a dependency reference.
                                context.policy.scope_root(endpoint.qualified_name)
                            except ConnectorError:
                                outcome.excluded_endpoints += 1
                                continue
                            named = by_name.get(endpoint.qualified_name, [])
                            asset = (
                                matched_id
                                if endpoint.external_id is not None
                                else named[0]
                                if len(named) == 1
                                else None
                            )
                            if endpoint.external_id is None and len(named) > 1:
                                outcome.unresolved_endpoints += 1
                                outcome.diagnostics.append(
                                    "ambiguous_endpoint_identity"
                                )
                                continue
                            if asset is None:
                                # Policy evaluation also classifies excluded names for which no Asset was ever imported.
                                decision = evaluate(
                                    context.evaluation,
                                    chain_for_name(
                                        source,
                                        endpoint.qualified_name,
                                        "table",
                                        container_kinds=context.namespace_kinds,
                                    ),
                                    context.source_domain_id,
                                )
                                if not decision.eligible:
                                    outcome.excluded_endpoints += 1
                                else:
                                    outcome.unresolved_endpoints += 1
                                continue
                            if asset.asset_type.code not in capability.granularity or (
                                endpoint.external_id is not None
                                and endpoint.external_id != asset.external_id
                            ):
                                outcome.unresolved_endpoints += 1
                            elif not eligible(asset, source, context):
                                outcome.excluded_endpoints += 1
                            else:
                                resolved.append(asset)
                        if len(resolved) != 2 or resolved[0].id == resolved[1].id:
                            continue
                        upstream, downstream = resolved
                        # Locator changes do not create new evidence; different endpoint IDs never relabel older observations.
                        legacy_key = key
                        key = sha256(
                            json.dumps(
                                [
                                    "identity-v2",
                                    observation.observation_id,
                                    upstream.id,
                                    downstream.id,
                                ],
                                separators=(",", ":"),
                            ).encode()
                        ).hexdigest()
                        if key in resolved_keys:
                            outcome.observations_deduplicated += 1
                            continue
                        resolved_keys.add(key)
                        edge = db.scalar(
                            select(AssetRelationship).where(
                                AssetRelationship.relationship_type_id == type_id,
                                AssetRelationship.source_asset_id == upstream.id,
                                AssetRelationship.target_asset_id == downstream.id,
                            )
                        )
                        contribution_scopes.extend(
                            [
                                ContributionScope(
                                    CS.DATA_ASSET, upstream.resolve_domain_id()
                                ),
                                ContributionScope(
                                    CS.DATA_ASSET, downstream.resolve_domain_id()
                                ),
                            ]
                        )
                        now = _utcnow()
                        if edge is None:
                            assert relationship_type is not None
                            validate_relationship(
                                relationship_type, upstream, downstream
                            )
                            edge = AssetRelationship(
                                relationship_type_id=type_id,
                                source_asset_id=upstream.id,
                                target_asset_id=downstream.id,
                                metadata_json={
                                    "origin": "source_lineage",
                                    "source_system_id": context.source_id,
                                },
                            )
                            db.add(edge)
                            db.flush()
                            outcome.relationships_created += 1
                        elif edge.id not in refreshed_edges:
                            outcome.relationships_refreshed += 1
                        refreshed_edges.add(edge.id)
                        evidence = db.scalar(
                            select(SourceLineageObservation).where(
                                SourceLineageObservation.source_system_id
                                == context.source_id,
                                SourceLineageObservation.provider
                                == capability.provider,
                                SourceLineageObservation.observation_key == key,
                            )
                        )
                        if evidence is None:
                            legacy = list(
                                db.scalars(
                                    select(SourceLineageObservation).where(
                                        SourceLineageObservation.source_system_id
                                        == context.source_id,
                                        SourceLineageObservation.provider
                                        == capability.provider,
                                        SourceLineageObservation.upstream_asset_id
                                        == upstream.id,
                                        SourceLineageObservation.downstream_asset_id
                                        == downstream.id,
                                        (
                                            SourceLineageObservation.observation_key
                                            == legacy_key
                                        )
                                        if not provider.legacy_endpoint_evidence_upgrade
                                        or observation.observation_id is not None
                                        else true(),
                                    )
                                )
                            )
                            if len(legacy) == 1:
                                # Legacy observations are upgraded only for the same stored endpoint identities.
                                evidence = legacy[0]
                                evidence.observation_key = key
                        if evidence is None:
                            evidence = SourceLineageObservation(
                                source_system_id=context.source_id,
                                provider=capability.provider,
                                observation_key=key,
                                relationship_id=edge.id,
                                upstream_asset_id=upstream.id,
                                downstream_asset_id=downstream.id,
                                first_seen_at=now,
                                first_run_id=context.run_id,
                                last_seen_at=now,
                                last_run_id=context.run_id,
                                scan_policy_id=context.scan_policy_id,
                                policy_snapshot=context.evaluation.delegation.model_dump(
                                    mode="json"
                                )
                                if context.evaluation.delegation
                                else None,
                                evidence=observation.evidence,
                                coverage="partial",
                            )
                            db.add(evidence)
                        else:
                            evidence.last_seen_at, evidence.last_run_id = (
                                now,
                                context.run_id,
                            )
                            evidence.scan_policy_id = context.scan_policy_id
                            evidence.policy_snapshot = (
                                context.evaluation.delegation.model_dump(mode="json")
                                if context.evaluation.delegation
                                else None
                            )
                            evidence.coverage = "partial"
                    if contribution_scopes:
                        require_background_contribution(
                            db, CA.RELATIONSHIPS, contribution_scopes
                        )
                    run = db.get_one(SourceSystemSyncRun, context.run_id)
                    run.heartbeat_at = _utcnow()
                    # Each committed page leaves recoverable counters; a crash cannot report uncommitted observations as imported.
                    progress = outcome.model_copy(
                        update={
                            "status": "partial",
                            "complete": False,
                            "diagnostics": [
                                *outcome.diagnostics,
                                "lineage_collection_in_progress",
                            ],
                        }
                    )
                    run.lineage_result = progress.model_dump(mode="json")
                    if context.discovery_mode == "staged":
                        from app.unity_catalog.sync.finalization import receipt

                        # Provider pages are bounded; record only this page's effects and cumulative outcome.
                        receipt(
                            db,
                            state,
                            "lineage_page",
                            str(index),
                            {
                                "digest": fingerprint,
                                "outcome": outcome.model_dump(mode="json"),
                                "resolved_keys": list(resolved_keys - prior_resolved),
                                "refreshed_edges": list(
                                    refreshed_edges - prior_refreshed
                                ),
                            },
                        )
                committed_created, committed_refreshed = (
                    outcome.relationships_created,
                    outcome.relationships_refreshed,
                )
                complete = page.complete
        if is_cancelled() and context.discovery_mode == "staged":
            raise ScanCancelled()
        outcome.complete = complete and not limited and outcome.status == "success"
        if not outcome.complete and outcome.status == "success":
            outcome.status = "partial"
        if limited:
            outcome.diagnostics.append("lineage_query_selection_limit")
    except (LeaseLost, ScanCancelled):
        raise
    except Exception as error:
        if is_cancelled() and context.discovery_mode == "staged":
            raise ScanCancelled() from None
        # Keep all earlier pages and metadata, but never expose endpoint names or credential-bearing errors.
        outcome.relationships_created, outcome.relationships_refreshed = (
            committed_created,
            committed_refreshed,
        )
        outcome.status = "error"
        outcome.errors += 1
        outcome.diagnostics.append(
            "domain_contribution_disabled"
            if isinstance(error, HTTPException)
            and isinstance(error.detail, dict)
            and error.detail.get("code") == "DOMAIN_CONTRIBUTION_DISABLED"
            else "lineage_collection_failed"
        )
    _save_outcome(factory, context, outcome)


def _save_outcome(
    factory: Callable[[], Session], context: "RunContext", outcome: LineageOutcome
) -> None:
    # Results are separate from metadata counters and retain no denied endpoint identities.
    if context.discovery_mode == "staged":
        save_staged_outcome(factory, context, outcome)
        return
    with factory() as db, db.begin():
        from app.source_systems.sync_service import _running

        _running(db, context.run_id, context.lease).lineage_result = outcome.model_dump(
            mode="json"
        )
        if outcome.complete:
            # Earlier bounded pages acquire complete coverage only after the provider's final success marker.
            for evidence in db.scalars(
                select(SourceLineageObservation).where(
                    SourceLineageObservation.last_run_id == context.run_id
                )
            ):
                evidence.coverage = "complete"


@measured_phase("lineage")
def collect_lineage(
    context: "RunContext",
    connector: MetadataConnector | None,
    factory: Callable[[], Session],
    *,
    metadata_complete: bool,
    is_cancelled: Callable[[], bool],
    require_owner: Callable[[], None],
    adapter: LineageProvider | None = None,
) -> None:
    # A broken optional adapter cannot convert successfully imported metadata into an unreported lineage failure.
    try:
        _collect_lineage(
            context,
            connector,
            factory,
            metadata_complete=metadata_complete,
            is_cancelled=is_cancelled,
            require_owner=require_owner,
            adapter=adapter,
        )
    except (LeaseLost, ScanCancelled):
        raise
    except Exception:
        _save_outcome(
            factory,
            context,
            LineageOutcome(
                status="error", errors=1, diagnostics=["lineage_collection_failed"]
            ),
        )


def accepted_endpoint(context: "RunContext"):
    # Parent-wide accepted identity mappings allow cross-catalog endpoints without loading the source per catalog.
    from sqlalchemy import exists

    from app.unity_catalog.sync.staging_model import StagedDiscovery, StagedObservation

    return (Asset.last_seen_at == context.started_at) & exists(
        select(StagedObservation.id)
        .join(StagedDiscovery, StagedDiscovery.run_id == StagedObservation.run_id)
        .where(
            StagedObservation.run_id == context.run_id,
            StagedObservation.epoch == StagedDiscovery.epoch,
            StagedObservation.locator == Asset.external_qualified_name.collate("C"),
        )
    )


def save_staged_outcome(
    factory: Callable[[], Session], context: "RunContext", outcome: LineageOutcome
) -> None:
    # Complete lineage evidence in bounded pages; stale owners cannot certify a provider's partial population.
    from app.source_systems.sync_service import _running
    from app.unity_catalog.sync.finalization import number
    from app.unity_catalog.sync.staging_model import StagedDiscovery

    while True:
        with factory() as db, db.begin():
            run = _running(db, context.run_id, context.lease)
            state = db.get_one(StagedDiscovery, context.run_id)
            cursor = number(state, "lineage_coverage_cursor")
            identifiers = (
                list(
                    db.scalars(
                        select(SourceLineageObservation.id)
                        .where(
                            SourceLineageObservation.last_run_id == context.run_id,
                            SourceLineageObservation.id > cursor,
                        )
                        .order_by(SourceLineageObservation.id)
                        .limit(100)
                    )
                )
                if outcome.complete
                else []
            )
            # Index-only cursor selection avoids inspecting unrelated retained history before taking exact row locks.
            rows = (
                list(
                    db.scalars(
                        select(SourceLineageObservation)
                        .where(
                            SourceLineageObservation.id.in_(identifiers),
                        )
                        .order_by(SourceLineageObservation.id)
                        .with_for_update()
                    )
                )
                if identifiers
                else []
            )
            if not rows:
                run.lineage_result = outcome.model_dump(mode="json")
                state.lineage_done = True
                return
            for row in rows:
                row.coverage = "complete"
            state.finalization = {
                **state.finalization,
                "lineage_coverage_cursor": rows[-1].id,
            }
