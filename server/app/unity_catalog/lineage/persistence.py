"""Normalize observed SQL lineage into the common Data Flow relationship model."""

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import AssetRelationship, AssetRelationshipType
from app.assets.relationship_service import validate_relationship
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.connector.mapping import qualified_name
from app.unity_catalog.sql_warehouse.persistence import (
    Row,
    asset_index,
    event_times,
    fingerprint,
)
from app.unity_catalog.sql_warehouse.schemas import SqlPhaseOutcome

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext


def lineage(
    db: Session,
    context: "RunContext",
    phase: str,
    rows: list[Row],
    outcome: SqlPhaseOutcome,
    *,
    window_start: datetime,
    window_end: datetime,
) -> None:
    # Validate the complete historical batch before any evidence or checkpoint can commit.
    times = event_times(rows, window_start, window_end)
    if not rows:
        return
    # Only actual observed endpoints become Data Flow edges; SQL definitions and names imply no relationships.
    locators = set()
    for row in rows:
        for side in ("source", "target"):
            names = [
                row.get(side + "_table_catalog"),
                row.get(side + "_table_schema"),
                row.get(side + "_table_name"),
            ]
            if phase == "column_lineage":
                names.append(row.get(side + "_column_name"))
            if all(names):
                locators.add(
                    qualified_name(context.source_code, *[str(name) for name in names])
                )
    index = asset_index(db, context, locators=locators)
    kind = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    )
    if kind is None:
        raise ValueError("Data Flow relationship type unavailable")
    now = datetime.now(UTC).replace(tzinfo=None)
    for row, timestamp in zip(rows, times, strict=True):
        endpoints = []
        for side in ("source", "target"):
            names = [
                row.get(side + "_table_catalog"),
                row.get(side + "_table_schema"),
                row.get(side + "_table_name"),
            ]
            if phase == "column_lineage":
                names.append(row.get(side + "_column_name"))
            endpoints.append(
                index.get(
                    qualified_name(context.source_code, *[str(name) for name in names])
                )
                if all(names)
                else None
            )
        up, down = endpoints
        if up is None or down is None or up.id == down.id:
            outcome.unresolved += 1
            continue
        allowed = {"column"} if phase == "column_lineage" else {"table", "view"}
        if up.asset_type.code not in allowed or down.asset_type.code not in allowed:
            outcome.unresolved += 1
            continue
        require_background_contribution(
            db,
            CA.RELATIONSHIPS,
            [
                ContributionScope(CS.DATA_ASSET, a.resolve_domain_id())
                for a in (up, down)
            ],
        )
        provider = "databricks_sql_" + phase
        event = {
            key: row.get(key)
            for key in (
                "event_id",
                "event_time",
                "workspace_id",
                "entity_type",
                "entity_id",
            )
        }
        # Equivalent offset spellings must deduplicate to the same provider event instant.
        event["event_time"] = timestamp.isoformat()
        key = fingerprint([up.id, down.id, event])
        if (
            db.scalar(
                select(SourceLineageObservation.id).where(
                    SourceLineageObservation.source_system_id == context.source_id,
                    SourceLineageObservation.provider == provider,
                    SourceLineageObservation.observation_key == key,
                )
            )
            is not None
        ):
            continue
        edge = db.scalar(
            select(AssetRelationship).where(
                AssetRelationship.relationship_type_id == kind.id,
                AssetRelationship.source_asset_id == up.id,
                AssetRelationship.target_asset_id == down.id,
            )
        )
        if edge is None:
            validate_relationship(kind, up, down)
            edge = AssetRelationship(
                relationship_type_id=kind.id,
                source_asset_id=up.id,
                target_asset_id=down.id,
                metadata_json={
                    "origin": "source_lineage",
                    "source_system_id": context.source_id,
                },
            )
            db.add(edge)
            db.flush()
            db.get_one(SourceSystemSyncRun, context.run_id).relationships_created += 1
        db.add(
            SourceLineageObservation(
                source_system_id=context.source_id,
                provider=provider,
                observation_key=key,
                relationship_id=edge.id,
                upstream_asset_id=up.id,
                downstream_asset_id=down.id,
                first_seen_at=now,
                last_seen_at=now,
                first_run_id=context.run_id,
                last_run_id=context.run_id,
                scan_policy_id=context.scan_policy_id,
                coverage="partial",
                evidence=json.dumps(event, separators=(",", ":"))[:500],
            )
        )
        db.flush()
        outcome.matched += 1
