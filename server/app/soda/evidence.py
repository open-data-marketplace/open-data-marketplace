"""Read live Soda contract/check/scan evidence for one Marketplace Asset."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.authorization import policy
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.soda.client import DatasetIdentity, SodaMetadataClient
from app.soda.mapping_service import _datasets, _datasources
from app.soda.scan_service import Catalog, eligible_catalogs
from app.soda.schemas import (
    DataQualityAssetSodaEvidenceRead,
    SodaDatasetCheckRead,
    SodaDatasetContractRead,
    SodaDatasetEvidenceRead,
    SodaDatasetScanRead,
)
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.schemas import SourceSystemConnectionRead
from app.users.model import User


@dataclass(frozen=True)
class DatasetMatch:
    """One Soda dataset that maps exactly to the selected asset scope."""

    datasource_id: str
    datasource_name: str
    dataset: DatasetIdentity


def read_asset_soda_evidence(
    db: Session, actor: User, asset_id: int
) -> DataQualityAssetSodaEvidenceRead:
    # Live Soda payloads reuse connection secrets and are therefore administrator-only.
    policy.require_admin(actor)
    record = db.execute(
        select(
            Asset.id,
            Asset.external_qualified_name,
            Asset.source_system_id,
            AssetType.code,
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .where(Asset.id == asset_id)
    ).one_or_none()
    if record is None:
        raise HTTPException(404, "Asset not found")
    _, qualified_name, source_system_id, asset_type_code = record
    if not qualified_name or source_system_id is None:
        return DataQualityAssetSodaEvidenceRead(
            asset_id=asset_id, asset_qualified_name=qualified_name, datasets=[]
        )
    table_locator = _table_locator(qualified_name, asset_type_code)
    datasets: list[SodaDatasetEvidenceRead] = []
    for _source, connection in db.execute(
        select(SourceSystem, SourceSystemConnection)
        .join(
            SourceSystemConnection,
            SourceSystemConnection.source_system_id == SourceSystem.id,
        )
        .where(
            SourceSystem.source_type == "soda",
            SourceSystem.is_active.is_(True),
            SourceSystemConnection.connector_type == "soda",
            SourceSystemConnection.is_enabled.is_(True),
        )
    ):
        configuration = SourceSystemConnectionRead.model_validate(connection)
        try:
            catalogs = eligible_catalogs(configuration, db, required=False)
        except HTTPException as error:
            if error.status_code == 409:
                # Sources without saved mappings are outside this evidence projection.
                continue
            raise
        relevant = {
            datasource_id: catalog
            for datasource_id, catalog in catalogs.items()
            if catalog.target_id == source_system_id
            and table_locator.startswith(catalog.locator + "/")
        }
        if not relevant:
            continue
        client = _client(connection)
        matches = _matching_datasets(client, relevant, table_locator)
        if not matches:
            continue
        datasource_checks: dict[str, list[dict[str, JsonValue]]] = {}
        for match in matches:
            checks = datasource_checks.get(match.datasource_id)
            if checks is None:
                checks = client.read("checks", datasource_id=match.datasource_id)
                datasource_checks[match.datasource_id] = checks
            datasets.append(
                _dataset_evidence(
                    client=client,
                    match=match,
                    checks=checks,
                )
            )
    return DataQualityAssetSodaEvidenceRead(
        asset_id=asset_id,
        asset_qualified_name=qualified_name,
        datasets=datasets,
    )


def _client(connection: SourceSystemConnection) -> SodaMetadataClient:
    # An explicitly mapped source must have decryptable credentials before any Soda call.
    if not connection.encrypted_password:
        raise HTTPException(503, "Soda credentials are unavailable")
    try:
        password = decrypt_password(connection.encrypted_password)
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(503, "Soda credentials are unavailable") from None
    return SodaMetadataClient(
        connection.host, connection.port, connection.username, password
    )


def _matching_datasets(
    client: SodaMetadataClient, catalogs: dict[str, Catalog], table_locator: str
) -> list[DatasetMatch]:
    # Exact locator matching keeps one authoritative physical dataset scope per row.
    datasources = {
        datasource.id: datasource.name for datasource in _datasources(client)
    }
    datasets = _datasets(client)
    matches: list[DatasetMatch] = []
    for datasource_id, catalog in catalogs.items():
        name = datasources.get(datasource_id)
        if not name:
            continue
        for dataset in datasets:
            if dataset.datasource.name != name:
                continue
            parts = catalog.dataset_parts(dataset)
            if parts is None or len(parts) < 2:
                continue
            if catalog.prefix + quote(parts[0], safe="") != catalog.locator:
                continue
            locator = catalog.prefix + "/".join(quote(part, safe="") for part in parts)
            if locator == table_locator:
                matches.append(
                    DatasetMatch(
                        datasource_id=datasource_id,
                        datasource_name=name,
                        dataset=dataset,
                    )
                )
    return matches


def _dataset_evidence(
    *,
    client: SodaMetadataClient,
    match: DatasetMatch,
    checks: list[dict[str, JsonValue]],
) -> SodaDatasetEvidenceRead:
    # Checks, contracts and scans are all dataset-scoped in Soda and are shown together.
    related_checks = [
        row for row in checks if _check_dataset_reference(row, match.dataset.id)
    ]
    parsed_checks = _parse_checks(related_checks)
    dataset_url = _dataset_cloud_url(match.dataset, related_checks)
    contracts = _parse_contracts(
        client.list_contracts(dataset_id=match.dataset.id), dataset_url
    )
    scans = _parse_scans(
        client.list_scans(
            dataset_id=match.dataset.id,
            datasource_id=match.datasource_id,
        )
    )
    return SodaDatasetEvidenceRead(
        datasource_id=match.datasource_id,
        datasource_name=match.datasource_name,
        dataset_id=match.dataset.id,
        dataset_qualified_name=match.dataset.datasetQualifiedName,
        dataset_cloud_url=dataset_url,
        checks=parsed_checks,
        contracts=contracts,
        scans=scans,
    )


def _parse_checks(rows: list[dict[str, JsonValue]]) -> list[SodaDatasetCheckRead]:
    parsed: list[SodaDatasetCheckRead] = []
    try:
        for row in rows:
            parsed.append(
                SodaDatasetCheckRead(
                    id=str(row["id"]),
                    name=str(row["name"]),
                    description=_as_string(row.get("description")),
                    definition=_as_string(row.get("definition")),
                    check_type=_as_string(row.get("checkType")),
                    source=_as_string(row.get("source")),
                    column=_as_string(row.get("column")),
                    evaluation_status=_as_string(row.get("evaluationStatus")),
                    last_check_run_time=_as_datetime(row.get("lastCheckRunTime")),
                    last_updated=_as_datetime(row.get("lastUpdated")),
                    cloud_url=_as_string(row.get("cloudUrl")),
                )
            )
    except (KeyError, ValidationError, TypeError, ValueError):
        raise HTTPException(422, "Soda check metadata is invalid") from None
    return parsed


def _parse_contracts(
    rows: list[dict[str, JsonValue]], dataset_url: str | None
) -> list[SodaDatasetContractRead]:
    contracts: list[SodaDatasetContractRead] = []
    try:
        for row in rows:
            contract_id = str(row["id"])
            contracts.append(
                SodaDatasetContractRead(
                    id=contract_id,
                    created=_as_datetime(row.get("created")),
                    last_updated=_as_datetime(row.get("lastUpdated")),
                    contents=_as_string(row.get("contents")),
                    cloud_url=_contract_cloud_url(dataset_url, contract_id),
                )
            )
    except (KeyError, ValidationError, TypeError, ValueError):
        raise HTTPException(422, "Soda contract metadata is invalid") from None
    return contracts


def _parse_scans(rows: list[dict[str, JsonValue]]) -> list[SodaDatasetScanRead]:
    scans: list[SodaDatasetScanRead] = []
    try:
        for row in rows:
            scans.append(
                SodaDatasetScanRead(
                    id=str(row["id"]),
                    state=_as_string(row.get("state")),
                    scan_type=_as_string(row.get("scanType")),
                    scan_reference=_as_string(row.get("scanReference")),
                    scan_time=_as_datetime(row.get("scanTime")),
                    started=_as_datetime(row.get("started")),
                    ended=_as_datetime(row.get("ended")),
                    cloud_url=_as_string(row.get("cloudUrl")),
                )
            )
    except (KeyError, ValidationError, TypeError, ValueError):
        raise HTTPException(422, "Soda scan metadata is invalid") from None
    return scans


def _dataset_cloud_url(
    dataset: DatasetIdentity, checks: list[dict[str, JsonValue]]
) -> str | None:
    # Prefer the dataset identity URL and fall back to check payload references.
    if dataset.cloudUrl:
        return dataset.cloudUrl
    for row in checks:
        references = row.get("datasets")
        if not isinstance(references, list):
            continue
        for reference in references:
            cloud_url = (
                reference.get("cloudUrl") if isinstance(reference, dict) else None
            )
            if (
                isinstance(reference, dict)
                and reference.get("id") == dataset.id
                and isinstance(cloud_url, str)
            ):
                return cloud_url
    return None


def _contract_cloud_url(dataset_url: str | None, contract_id: str) -> str | None:
    if not dataset_url:
        return None
    return f"{dataset_url.rstrip('/')}/contracts/{contract_id}"


def _check_dataset_reference(row: dict[str, JsonValue], dataset_id: str) -> bool:
    references = row.get("datasets")
    if not isinstance(references, list):
        return False
    return any(
        isinstance(reference, dict) and reference.get("id") == dataset_id
        for reference in references
    )


def _table_locator(qualified_name: str, asset_type_code: str) -> str:
    # Soda dataset identities map at table/view level; column assets resolve to their parent.
    if asset_type_code == "column":
        head, _, _ = qualified_name.rpartition("/")
        return head or qualified_name
    return qualified_name


def _as_string(value: object) -> str | None:
    return str(value) if isinstance(value, str) else None


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        return datetime.fromisoformat(normalized)
    raise ValueError("Invalid datetime")
