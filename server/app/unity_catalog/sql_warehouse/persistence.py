"""Enrich shared Assets and provider evidence without adopting identities or changing visibility."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.connectors.errors import ConnectorError
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_service import chain_for_name
from app.unity_catalog.connector.mapping import qualified_name
from app.unity_catalog.sql_warehouse.client import DatabricksSqlError
from app.unity_catalog.sql_warehouse.model import DatabricksAuditEvent
from app.unity_catalog.sql_warehouse.schemas import SqlPhaseOutcome

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext

Row = dict[str, str | None]


def fingerprint(value: object) -> str:
    # Event identity includes context and endpoints; timestamps alone are never deduplication keys.
    return sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def eligible(asset: Asset, source: SourceSystem, context: "RunContext") -> bool:
    # Enrichment can use unchanged REST identities, but cannot refresh excluded, manual or missing Assets.
    if not (
        asset.origin == "discovered"
        and asset.scan_eligible
        and asset.status != "missing"
        and asset.external_qualified_name
    ):
        return False
    try:
        # The canonical parser verifies the Source and exact decoded catalog/schema segments.
        # A catalog whose name happens to equal a selected schema cannot broaden that scope.
        context.policy.scope_root(asset.external_qualified_name)
    except ConnectorError:
        return False
    return evaluate(
        context.evaluation,
        chain_for_name(
            source,
            asset.external_qualified_name,
            asset.asset_type.code,
            container_kinds=context.namespace_kinds,
        ),
        context.source_domain_id,
    ).eligible


def asset_index(
    db: Session,
    context: "RunContext",
    *,
    locators: set[str] | None = None,
    kinds: tuple[str, ...] = (),
) -> dict[str, Asset]:
    # Case-sensitive, unique canonical matches complement immutable REST IDs; ambiguous generations are held.
    source = db.get_one(SourceSystem, context.source_id)
    groups: dict[str, list[Asset]] = {}
    query = select(Asset).where(
        Asset.source_system_id == source.id,
        Asset.scan_eligible.is_(True),
        Asset.origin == "discovered",
        Asset.status != "missing",
    )
    if locators is not None:
        query = query.where(Asset.external_qualified_name.in_(locators))
    if kinds:
        query = query.join(AssetType).where(AssetType.code.in_(kinds))
    options = context.configuration.connection_options_json
    maximum = getattr(options, "sql_maximum_rows", 50000)
    candidates = list(db.scalars(query.limit(maximum + 1)))
    if len(candidates) > maximum:
        from app.unity_catalog.sql_warehouse.client import DatabricksSqlError

        raise DatabricksSqlError("incomplete_results")
    for asset in candidates:
        if eligible(asset, source, context):
            groups.setdefault(asset.external_qualified_name or "", []).append(asset)
    return {name: items[0] for name, items in groups.items() if len(items) == 1}


def row_locator(source: str, phase: str, row: Row) -> str | None:
    # Each information-schema row resolves to the same canonical hierarchy used by the REST adapter.
    catalog = (
        row.get("table_catalog")
        or row.get("catalog_name")
        or row.get("volume_catalog")
        or row.get("constraint_catalog")
    )
    schema = (
        row.get("table_schema")
        or row.get("schema_name")
        or row.get("volume_schema")
        or row.get("constraint_schema")
    )
    table = row.get("table_name")
    if not catalog:
        return None
    parts = [catalog]
    if schema:
        parts.append(schema)
    if table:
        parts.append(table)
    if phase in {"columns", "column_tags"} and row.get("column_name"):
        parts.append(str(row["column_name"]))
    if phase == "volumes":
        from urllib.parse import quote

        from app.unity_catalog.connector.mapping import VOLUME_MARKER

        return (
            qualified_name(source, *parts)
            + "/"
            + VOLUME_MARKER
            + quote(str(row.get("volume_name")), safe="")
        )
    return qualified_name(source, *parts)


def enrich(
    db: Session,
    context: "RunContext",
    phase: str,
    rows: list[Row],
    outcome: SqlPhaseOutcome,
) -> None:
    # Metadata authority stays with REST/stewards; SQL adds missing fields and explicitly sourced enrichment.
    from app.assets.history_service import finalize_history_unit, stage_existing

    index = asset_index(
        db,
        context,
        locators={
            value
            for row in rows
            if (value := row_locator(context.source_code, phase, row))
        },
    )
    changed = []
    for row in rows:
        asset = index.get(row_locator(context.source_code, phase, row) or "")
        if asset is None:
            outcome.unresolved += 1
            continue
        require_background_contribution(
            db, CA.IMPORT, [ContributionScope(CS.DATA_ASSET, asset.resolve_domain_id())]
        )
        metadata = dict(asset.metadata_json or {})
        sql = metadata.get("_databricks_sql")
        sql = dict(sql) if isinstance(sql, dict) else {}
        prior = sql.get(phase)
        values = {key: value for key, value in row.items() if value is not None}
        if phase in {"catalogs", "schemata", "tables", "columns", "views", "volumes"}:
            sql[phase] = {**(prior if isinstance(prior, dict) else {}), **values}
        else:
            # Replays never duplicate tags/constraints/privileges; filtered absence cannot erase retained evidence.
            records = list(prior) if isinstance(prior, list) else []
            if values not in records:
                records.append(values)
            sql[phase] = records
        if sql != metadata.get("_databricks_sql"):
            stage_existing(db, asset)
            sql["_provenance"] = {
                "connector": "databricks_sql_warehouse",
                "run_id": context.run_id,
                "observed_at": context.started_at.isoformat(),
            }
            metadata["_databricks_sql"] = sql
            asset.metadata_json = metadata
            asset.metadata_updated_at = datetime.now(UTC).replace(tzinfo=None)
            changed.append(asset.id)
        from app.unity_catalog.sql_warehouse.normalization import fill_missing

        fill_missing(db, asset, phase, row)
        if phase.endswith("_tags"):
            assign_tag(db, asset, row)
        outcome.matched += 1
    if changed:
        db.flush()
        finalize_history_unit(db, asset_ids=changed, seal_source_id=context.source_id)


def assign_tag(db: Session, asset: Asset, row: Row) -> None:
    # Provider labels reuse Marketplace Tags; their exact key/value remains in sourced enrichment metadata.
    from app.tags.models import Tag, TagAssignment

    key, value = row.get("tag_name"), row.get("tag_value")
    if not key or value is None:
        return
    digest = fingerprint([key, value])
    slug = "databricks-" + digest
    tag = db.scalar(select(Tag).where(Tag.slug == slug))
    if tag is None:
        tag = Tag(
            name=("Databricks: " + key + "=" + value)[:80] + " " + digest[:12],
            slug=slug,
            description="Imported Databricks governance tag; exact provider key/value is retained on the Asset.",
        )
        db.add(tag)
        db.flush()
    exists = db.scalar(
        select(TagAssignment.id).where(
            TagAssignment.tag_id == tag.id,
            TagAssignment.entity_type == "data_asset",
            TagAssignment.entity_id == asset.id,
        )
    )
    if exists is None:
        db.add(
            TagAssignment(tag_id=tag.id, entity_type="data_asset", entity_id=asset.id)
        )


def event_times(
    rows: list[Row], window_start: datetime, window_end: datetime
) -> list[datetime]:
    # Provider timestamp strings represent instants; normalize them before comparing receipt bounds.
    def utc(value: datetime) -> datetime:
        # Databricks may omit the UTC offset; naive API timestamps follow the UTC connection convention.
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value

    start, end = utc(window_start), utc(window_end)
    if start >= end:
        raise DatabricksSqlError("incomplete_results")
    timestamps = []
    for row in rows:
        raw = row.get("event_time")
        if not raw:
            raise DatabricksSqlError("incomplete_results")
        try:
            timestamp = utc(datetime.fromisoformat(raw.replace("Z", "+00:00")))
        except ValueError:
            raise DatabricksSqlError("incomplete_results") from None
        if not start <= timestamp < end:
            raise DatabricksSqlError("incomplete_results")
        timestamps.append(timestamp)
    return timestamps


def audit(
    db: Session,
    context: "RunContext",
    rows: list[Row],
    outcome: SqlPhaseOutcome,
    *,
    window_start: datetime,
    window_end: datetime,
) -> None:
    # Retain minimized provider events, not raw requests/responses, SQL text or credentials.
    times = event_times(rows, window_start, window_end)
    for row in rows:
        # A scoped query must identify its catalog and Unity Catalog service, rather than certifying malformed data.
        if row.get("service_name") != "unityCatalog" or not row.get("catalog_name"):
            raise DatabricksSqlError("incomplete_results")
    if not rows:
        return
    catalogs = {
        context.policy.scope_root(name)
        for name in asset_index(db, context, kinds=("catalog",))
    }
    for row, when in zip(rows, times, strict=True):
        # Apply the published mapping boundary again at persistence, independently of the remote SQL predicate.
        if row["catalog_name"] not in catalogs:
            outcome.unresolved += 1
            continue
        event: dict[str, JsonValue] = {
            key: row.get(key)
            for key in (
                "event_date",
                "workspace_id",
                "service_name",
                "action_name",
                "request_id",
                "catalog_name",
            )
        }
        event["event_time"] = when.isoformat()
        if row.get("user_identity"):
            event["actor_fingerprint"] = fingerprint(row["user_identity"])
        key = fingerprint(event)
        if db.get(DatabricksAuditEvent, (context.source_id, key)) is None:
            db.add(
                DatabricksAuditEvent(
                    source_system_id=context.source_id,
                    fingerprint=key,
                    event_time=when,
                    run_id=context.run_id,
                    context=event,
                )
            )
            db.flush()
        outcome.matched += 1
