"""Review missing Soda checks and retire them only against a complete live inventory."""

import hashlib
import json
from urllib.parse import quote

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.connectors.errors import ConnectorError
from app.data_quality import provider_writes
from app.data_quality.model import DataQualityCheck, DataQualityResult
from app.soda.client import SodaMetadataClient
from app.soda.mapping_service import _datasets, _datasources
from app.soda.scan_service import (
    CONFIGURATION_FIELDS,
    Catalog,
    load_soda_catalog,
    require_current_soda_catalog,
)
from app.soda.schemas import (
    SodaReconciliationCheck,
    SodaReconciliationPreview,
    SodaReconciliationResult,
)
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.schemas import SourceSystemConnectionRead
from app.users.model import User


def _live_check_ids(
    client: SodaMetadataClient, datasource_id: str, catalog: Catalog
) -> set[str]:
    # Prove the live datasource still refers to the saved catalog before trusting absence.
    try:
        sources = [
            source for source in _datasources(client) if source.id == datasource_id
        ]
        if len(sources) != 1:
            raise HTTPException(
                409,
                "The Soda datasource is unavailable. Revalidate the catalog mapping.",
            )
        name = sources[0].name
        dataset_ids: set[str] = set()
        for dataset in _datasets(client, datasource_name=name):
            parts = catalog.dataset_parts(dataset)
            if (
                dataset.datasource.name != name
                or parts is None
                or len(parts) < 2
                or catalog.prefix + quote(parts[0], safe="") != catalog.locator
            ):
                raise HTTPException(
                    409,
                    "Soda dataset paths no longer verify the saved catalog mapping.",
                )
            dataset_ids.add(dataset.id)
        # Keep identities even for checks whose evaluation or Asset mapping would be skipped.
        identities: set[str] = set()
        for check in client.read("checks", datasource_id=datasource_id):
            identity = check.get("id")
            if (
                not isinstance(identity, str)
                or not identity.strip()
                or len(identity) > 255
                or identity in identities
            ):
                raise HTTPException(
                    502, "Soda did not return a complete, unambiguous check inventory."
                )
            references = check.get("datasets")
            if isinstance(references, list) and any(
                not isinstance(item, dict)
                or not isinstance(dataset_id := item.get("id"), str)
                or dataset_id not in dataset_ids
                for item in references
            ):
                raise HTTPException(
                    409, "Soda check scopes no longer verify the saved catalog mapping."
                )
            identities.add(identity)
        return identities
    except (ConnectorError, ValidationError):
        raise HTTPException(
            502, "Soda inventory could not be read completely. No checks were retired."
        ) from None


def _missing_checks(
    db: Session,
    configuration: SourceSystemConnectionRead,
    datasource_id: str,
    catalog: Catalog,
    live_ids: set[str],
    *,
    lock: bool = False,
) -> list[tuple[DataQualityCheck, str]]:
    # Legacy checks may have scope proof only in their retained evaluations.
    scope = DataQualityCheck.scope_json
    snapshot = DataQualityResult.mapping_snapshot_json
    latest_result_id = (
        select(DataQualityResult.id)
        .where(DataQualityResult.check_id == DataQualityCheck.id)
        .order_by(DataQualityResult.id.desc())
        .limit(1)
        .correlate(DataQualityCheck)
        .scalar_subquery()
    )
    legacy_scope = (
        select(DataQualityResult.id)
        .where(
            DataQualityResult.check_id == DataQualityCheck.id,
            DataQualityResult.id == latest_result_id,
            snapshot["datasource_id"].as_string() == datasource_id,
            snapshot["catalog_asset_id"].as_string() == str(catalog.id),
            snapshot["target_source_system_id"].as_string() == str(catalog.target_id),
            snapshot["qualified_name"].as_string()
            == Asset.external_qualified_name.collate("C"),
        )
        .exists()
    )
    statement = (
        select(DataQualityCheck, Asset.external_qualified_name)
        .join(Asset)
        .where(
            DataQualityCheck.provider == "soda",
            DataQualityCheck.external_instance_key
            == f"source-system:{configuration.source_system_id}",
            DataQualityCheck.external_check_id.is_not(None),
            DataQualityCheck.external_check_id.collate("C").not_in(live_ids),
            DataQualityCheck.status == "active",
            Asset.source_system_id == catalog.target_id,
            func.starts_with(
                Asset.external_qualified_name.collate("C"), catalog.locator + "/"
            ),
            or_(
                (scope["datasource_id"].as_string() == datasource_id)
                & (scope["catalog_asset_id"].as_string() == str(catalog.id)),
                scope["datasource_id"].as_string().is_(None) & legacy_scope,
            ),
        )
        .order_by(DataQualityCheck.id)
    )
    if lock:
        statement = statement.with_for_update(of=DataQualityCheck).execution_options(
            populate_existing=True
        )
    return [(check, path) for check, path in db.execute(statement) if path is not None]


def _confirmation(
    configuration: SourceSystemConnectionRead,
    datasource_id: str,
    catalog: Catalog,
    candidates: list[tuple[DataQualityCheck, str]],
) -> str:
    # Bind the review to the configuration and exact check states the administrator saw.
    payload = [
        configuration.id,
        configuration.model_dump(mode="json", include=CONFIGURATION_FIELDS),
        datasource_id,
        catalog.id,
        catalog.locator,
        [(check.id, check.updated_at.isoformat(), path) for check, path in candidates],
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def preview_reconciliation(
    db: Session,
    actor: User,
    source_id: int,
    datasource_id: str,
    snapshot_check_ids: list[str] | None,
) -> SodaReconciliationPreview:
    # A supplied snapshot can explain differences but carries no retirement confirmation.
    configuration, catalog, client = load_soda_catalog(
        db, actor, source_id, datasource_id
    )
    complete = snapshot_check_ids is None
    identities = (
        _live_check_ids(client, datasource_id, catalog)
        if snapshot_check_ids is None
        else set(snapshot_check_ids)
    )
    require_current_soda_catalog(db, actor, configuration, datasource_id, catalog)
    candidates = _missing_checks(db, configuration, datasource_id, catalog, identities)
    return SodaReconciliationPreview(
        catalog_asset_id=catalog.id,
        missing_checks=[
            SodaReconciliationCheck(id=check.id, name=check.name, asset_path=path)
            for check, path in candidates
        ],
        complete_inventory=complete,
        confirmation=_confirmation(configuration, datasource_id, catalog, candidates)
        if complete and candidates
        else None,
    )


def retire_missing_checks(
    db: Session,
    actor: User,
    source_id: int,
    datasource_id: str,
    confirmation: str,
) -> SodaReconciliationResult:
    # Fetch again so a check that reappeared after the preview is never retired.
    configuration, catalog, client = load_soda_catalog(
        db, actor, source_id, datasource_id
    )
    identities = _live_check_ids(client, datasource_id, catalog)
    # Serialize against source configuration changes and scans before taking Asset/check locks.
    db.execute(
        select(SourceSystem.id)
        .where(SourceSystem.id.in_([source_id, catalog.target_id]))
        .order_by((SourceSystem.id == source_id).desc(), SourceSystem.id)
        .with_for_update()
    ).all()
    if (
        db.scalar(
            select(SourceSystemSyncRun.id)
            .where(
                SourceSystemSyncRun.source_system_id == source_id,
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(409, "Finish active Soda scans before retiring checks.")
    require_current_soda_catalog(db, actor, configuration, datasource_id, catalog)
    candidates = _missing_checks(db, configuration, datasource_id, catalog, identities)
    asset_ids = {check.asset_id for check, _ in candidates}
    provider_writes.lock_provider_assets(db, [catalog.id, *asset_ids])
    require_current_soda_catalog(db, actor, configuration, datasource_id, catalog)
    candidates = _missing_checks(
        db, configuration, datasource_id, catalog, identities, lock=True
    )
    if (
        not candidates
        or {check.asset_id for check, _ in candidates} - asset_ids
        or confirmation
        != _confirmation(configuration, datasource_id, catalog, candidates)
    ):
        raise HTTPException(
            409,
            "The missing checks changed. Run reconciliation again before retiring checks.",
        )
    # Quality applies the reviewed retirement without committing the adapter's transaction.
    provider_writes.retire_provider_checks(
        db,
        actor,
        provider_writes.ProviderIdentity("soda", f"source-system:{source_id}"),
        [check.id for check, _ in candidates],
    )
    db.commit()
    return SodaReconciliationResult(retired_count=len(candidates))
