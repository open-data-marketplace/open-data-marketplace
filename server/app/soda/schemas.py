"""Existing Soda configuration, mapping and live-evidence HTTP contracts."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.data_quality.schemas import BrowserLink
from app.soda.configuration import SodaTargetConnection
from app.source_systems.connection_options import _RedactedConnectionModel
from app.source_systems.schemas import Name, SourceSystemConnectionCreate


class SodaMetadataRequest(_RedactedConnectionModel):
    # Editing may reuse a saved secret without returning that secret to the browser.
    connection: SourceSystemConnectionCreate
    source_system_id: Annotated[int, Field(gt=0)] | None = None


class SodaDatasourceOption(BaseModel):
    id: str
    name: str
    label: str
    catalog_asset_id: int | None = None
    saved_catalog_asset_id: int | None = None
    # Catalog names belong to Marketplace Assets, independently of Soda's labels.
    catalog_name: str | None = None
    target_source_system_id: int | None = None
    target_connection_name: str | None = None
    mapping_status: Literal[
        "mapped", "not_mapped", "not_validated", "ambiguous", "excluded"
    ] = "not_validated"
    mapping_reason: str | None = None


class SodaMappingTestResult(BaseModel):
    datasources: list[SodaDatasourceOption]


class SodaCatalogChoice(BaseModel):
    id: int
    name: str
    normalized_name: str
    locator: str | None = None
    available: bool = True
    conflict: str | None = None


class SodaUnityTarget(BaseModel):
    id: int
    name: str
    available_catalogs: int


class SodaCatalogSelection(BaseModel):
    source_system_id: int
    name: str
    catalogs: list[SodaCatalogChoice]


class SodaCatalogMappingRead(BaseModel):
    revision: datetime
    targets: list[SodaCatalogSelection]
    datasource_ids: list[str]
    results: list[SodaDatasourceOption]


class SodaCatalogMappingDraft(_RedactedConnectionModel):
    revision: datetime
    target_connections: list[SodaTargetConnection] = Field(max_length=100)
    datasource_ids: list[Name] = Field(max_length=100)
    selected_catalog_locators: dict[str, str] = Field(max_length=10000)


class SodaMappingRemoval(_RedactedConnectionModel):
    revision: datetime
    catalog_asset_id: Annotated[int, Field(strict=True, gt=0)]


class SodaImportPreviewCheck(BaseModel):
    # Expose only the display information needed to explain the import decision.
    name: str
    asset_path: str | None
    evaluation: Literal["new", "already_imported", "skipped"]
    reason: str | None = None
    new_rule_links: int = 0
    existing_rule_links: int = 0
    unavailable_rules: int = 0


class SodaImportPreview(BaseModel):
    catalog_asset_id: int
    checks: list[SodaImportPreviewCheck]


class SodaReconciliationPreviewRequest(BaseModel):
    # A supplied inventory supports investigation only, including partial snapshots.
    model_config = ConfigDict(extra="forbid")
    snapshot_check_ids: (
        list[Annotated[str, Field(min_length=1, max_length=255)]] | None
    ) = Field(default=None, max_length=10000)


class SodaReconciliationCheck(BaseModel):
    id: int
    name: str
    asset_path: str


class SodaReconciliationPreview(BaseModel):
    catalog_asset_id: int
    missing_checks: list[SodaReconciliationCheck]
    complete_inventory: bool
    confirmation: str | None


class SodaReconciliationConfirm(BaseModel):
    # Confirm only the candidate set and mapping examined in a complete preview.
    model_config = ConfigDict(extra="forbid")
    confirmation: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class SodaReconciliationResult(BaseModel):
    retired_count: int


class SodaDatasetCheckRead(BaseModel):
    """A Soda check currently associated with one mapped dataset."""

    id: str
    name: str
    description: str | None = None
    definition: str | None = None
    check_type: str | None = None
    source: str | None = None
    column: str | None = None
    evaluation_status: str | None = None
    last_check_run_time: datetime | None = None
    last_updated: datetime | None = None
    cloud_url: BrowserLink = None


class SodaDatasetContractRead(BaseModel):
    """One published contract revision and its YAML payload."""

    id: str
    created: datetime | None = None
    last_updated: datetime | None = None
    contents: str | None = None
    cloud_url: BrowserLink = None


class SodaDatasetScanRead(BaseModel):
    """One historical Soda scan execution for this dataset."""

    id: str
    state: str | None = None
    scan_type: str | None = None
    scan_reference: str | None = None
    scan_time: datetime | None = None
    started: datetime | None = None
    ended: datetime | None = None
    cloud_url: BrowserLink = None


class SodaDatasetEvidenceRead(BaseModel):
    """Live Soda evidence grouped by one mapped datasource dataset identity."""

    datasource_id: str
    datasource_name: str
    dataset_id: str
    dataset_qualified_name: str
    dataset_cloud_url: BrowserLink = None
    checks: list[SodaDatasetCheckRead] = Field(default_factory=list)
    contracts: list[SodaDatasetContractRead] = Field(default_factory=list)
    scans: list[SodaDatasetScanRead] = Field(default_factory=list)


class DataQualityAssetSodaEvidenceRead(BaseModel):
    """Soda evidence projected into the Data Quality tab for one Marketplace Asset."""

    asset_id: int
    asset_qualified_name: str | None = None
    datasets: list[SodaDatasetEvidenceRead] = Field(default_factory=list)
