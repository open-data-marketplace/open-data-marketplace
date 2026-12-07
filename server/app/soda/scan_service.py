"""Collect latest quality evidence only for existing, exactly mapped physical Assets."""

import logging
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import quote, unquote

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from sqlalchemy import func, select, true, tuple_
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    contribution_decision,
)
from app.authorization.policy import is_admin, require_admin
from app.business_rules.model import BusinessRule, BusinessRuleDataQualityCheck
from app.business_rules.service import add_imported_check_links
from app.connectors.errors import ConnectorError
from app.connectors.models import ScanWorkProgress
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.data_quality import provider_writes
from app.data_quality.model import DataQualityCheck, DataQualityResult
from app.data_quality.schemas import DataQualityResultInput
from app.soda import catalog_scope as soda_catalog_scope
from app.soda.client import DatasetIdentity, SodaMetadataClient
from app.soda.configuration import SodaConnectionOptions
from app.soda.mapping_service import (
    _datasets,
    _datasources,
    _relative_parts,
    dataset_catalog_path,
)
from app.soda.schemas import SodaImportPreview, SodaImportPreviewCheck
from app.source_systems.execution_lease import RunLease, database_now, fenced_run
from app.source_systems.model import (
    SourceQualityMetrics,
    SourceSystem,
    SourceSystemConnection,
)
from app.source_systems.progress import record_activity, record_scan_work
from app.source_systems.scan_logging import emit_scan
from app.source_systems.schemas import (
    SourceSystemConnectionRead,
    SourceSystemSyncRunRead,
)
from app.source_systems.sync_service import SyncFailure
from app.users.model import User

CONFIGURATION_FIELDS = {
    "connector_type",
    "host",
    "port",
    "username",
    "is_enabled",
    "connection_options_json",
    "credential_version",
}


@dataclass(frozen=True)
class Catalog:
    id: int
    locator: str
    prefix: str
    target_id: int

    def dataset_parts(self, dataset: DatasetIdentity) -> list[str] | None:
        path = dataset_catalog_path(dataset)
        return path[1] if path is not None and path[0] in (None, self.prefix) else None


def eligible_catalogs(
    configuration: SourceSystemConnectionRead, db: Session, *, required: bool = False
) -> dict[str, Catalog]:
    # Saved relationships authorize scope, but current physical catalogue eligibility is authoritative.
    options = configuration.connection_options_json
    if (
        not isinstance(options, SodaConnectionOptions)
        or options.target_connections is None
    ):
        raise HTTPException(
            409, "Configure and validate Soda catalog mappings before scanning"
        )
    selected = soda_catalog_scope.selected_catalogs(
        options, db, expected=options.selected_catalog_locators
    )
    catalogs = {
        identity: Catalog(
            catalog.id, catalog.locator, catalog.prefix, catalog.target_id
        )
        for identity, asset_id in (options.catalog_asset_ids or {}).items()
        if identity in options.datasource_ids
        and (catalog := selected.get(asset_id)) is not None
    }
    if required and not catalogs:
        raise HTTPException(
            409, "No selected Soda datasource has an eligible catalog mapping"
        )
    return catalogs


class LatestResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str | None = Field(default=None, min_length=1, max_length=255)
    value: Decimal | None = None
    dataTimestamp: datetime | None = None
    diagnostics: dict[str, JsonValue] | None = None


class Check(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    definition: str | None = None
    checkType: str | None = Field(default=None, max_length=100)
    evaluationStatus: str = Field(max_length=100)
    cloudUrl: str | None = Field(default=None, max_length=2048)
    lastUpdated: datetime | None = None
    lastCheckRunTime: datetime | None = None
    lastCheckResultValue: LatestResult | None = None
    attributes: JsonValue = None


@dataclass(frozen=True)
class DatasetScope:
    datasource_id: str
    dataset_id: str
    catalog: Catalog
    locator: str


@dataclass(frozen=True)
class Observation:
    check: Check
    scope: DatasetScope
    asset_id: int
    table_id: int
    locator: str
    column: str | None
    result: DataQualityResultInput | None


def _warn_mapping(
    configuration: SourceSystemConnectionRead,
    reason: str,
    *,
    check_id: object,
    column: object = None,
    scope: DatasetScope | None = None,
    dataset: DatasetIdentity | None = None,
    dataset_id: str | None = None,
    datasource_id: str | None = None,
    table_match_count: int | None = None,
    subject_match_count: int | None = None,
) -> None:
    # Explain rejected evidence with its physical identity, not its definition or result contents.
    parts = (
        [
            unquote(part)
            for part in scope.locator[len(scope.catalog.prefix) :].split("/")
        ]
        if scope is not None
        else _relative_parts(dataset) or []
        if dataset is not None
        else []
    )
    column_name = column if isinstance(column, str) else None
    expected = scope.locator if scope is not None else None
    if expected is not None and column_name is not None:
        expected += "/" + quote(column_name, safe="")
    emit_scan(
        "scan.quality_mapping_unresolved",
        logging.WARNING,
        phase="quality_mapping",
        provider="soda",
        reason_code=reason,
        source_system_id=configuration.source_system_id,
        target_source_system_id=scope.catalog.target_id if scope else None,
        external_check_id=check_id if isinstance(check_id, str) else None,
        datasource_id=scope.datasource_id if scope is not None else datasource_id,
        dataset_id=scope.dataset_id
        if scope is not None
        else dataset.id
        if dataset is not None
        else dataset_id,
        catalog_name=parts[0] if len(parts) >= 3 else None,
        database_name=parts[-2] if len(parts) >= 2 else None,
        table_name=parts[-1] if len(parts) >= 2 else None,
        column_name=column_name,
        expected_qualified_name=expected,
        required_asset_type="column" if column_name is not None else "table_or_view",
        table_match_count=table_match_count,
        subject_match_count=subject_match_count,
    )


def _diagnostics(value: dict[str, JsonValue] | None) -> dict[str, JsonValue]:
    # Retain aggregate measurements, never failed-row samples, queries or personal information.
    fields = {
        "datasetRowsTested",
        "checkRowsTested",
        "failedRowsCount",
        "failedRowsPercent",
        "passedRowsCount",
        "duplicateRowsCount",
        "rowCount",
    }
    metrics = {"row_count", "missing", "duplicate", "invalid", "freshness", "reference"}
    return {
        metric: {
            key: item
            for key, item in details.items()
            if key in fields
            and isinstance(item, (int, float))
            and not isinstance(item, bool)
        }
        for metric, details in (value or {}).items()
        if metric in metrics and isinstance(details, dict)
    }


def _collect(
    client: SodaMetadataClient,
    configuration: SourceSystemConnectionRead,
    catalogs: dict[str, Catalog],
    db_factory: Callable[[], Session],
    *,
    only_datasource_id: str | None = None,
    domain_id: int | None = None,
    preview_skips: list[SodaImportPreviewCheck] | None = None,
) -> tuple[list[Observation], SourceQualityMetrics, dict[str, int]]:
    # Resolve datasource UUIDs through live identity metadata without persisting a provider catalogue.
    sources = _datasources(client)
    if only_datasource_id is None:
        datasets = _datasets(client)
    else:
        selected = [source for source in sources if source.id == only_datasource_id]
        if len(selected) != 1:
            raise SyncFailure(
                "soda_scope_changed", "The selected Soda datasource is unavailable"
            )
        datasets = _datasets(client, datasource_name=selected[0].name)
    options = configuration.connection_options_json
    assert isinstance(options, SodaConnectionOptions)
    selected_aliases = {
        source.name: source.id
        for source in sources
        if source.id
        in (
            options.datasource_ids
            if only_datasource_id is None
            else [only_datasource_id]
        )
    }
    dataset_index = {dataset.id: dataset for dataset in datasets}
    rejected_datasets: dict[str, str] = {}
    aliases = {source.name: source.id for source in sources if source.id in catalogs}
    if set(aliases.values()) != set(catalogs):
        raise SyncFailure(
            "soda_scope_changed",
            "A mapped Soda datasource disappeared; revalidate configuration",
        )
    scopes: dict[str, DatasetScope] = {}
    for dataset in datasets:
        identity = aliases.get(dataset.datasource.name)
        catalog = catalogs.get(identity) if identity is not None else None
        parts = catalog.dataset_parts(dataset) if catalog is not None else None
        if identity is None or parts is None or len(parts) < 2:
            if dataset.datasource.name in selected_aliases:
                rejected_datasets[dataset.id] = (
                    "catalog_not_mapped"
                    if identity is None
                    else "dataset_identity_invalid"
                )
            continue
        assert catalog is not None
        if catalog.prefix + quote(parts[0], safe="") != catalog.locator:
            rejected_datasets[dataset.id] = "catalog_identity_mismatch"
            continue
        scopes[dataset.id] = DatasetScope(
            identity,
            dataset.id,
            catalog,
            catalog.prefix + "/".join(quote(part, safe="") for part in parts),
        )
    metrics: SourceQualityMetrics = {
        "checks_seen": 0,
        "checks_created": 0,
        "checks_updated": 0,
        "results_received": 0,
        "results_created": 0,
        "results_duplicate": 0,
        "results_skipped": 0,
        "mapping_failures": 0,
    }
    reasons: Counter[str] = Counter()
    plans: list[tuple[dict[str, JsonValue], DatasetScope, str | None]] = []
    for raw in (
        client.read("checks")
        if only_datasource_id is None
        else client.read("checks", datasource_id=only_datasource_id)
    ):
        references = raw.get("datasets")
        identities = (
            [item.get("id") for item in references if isinstance(item, dict)]
            if isinstance(references, list)
            else []
        )
        relevant = [
            scopes[identity]
            for identity in identities
            if isinstance(identity, str) and identity in scopes
        ]
        if not relevant:
            # Unselected datasources are intentionally outside the scan; unresolved receipts are not.
            for identity in identities:
                if (
                    not isinstance(identity, str)
                    or identity not in dataset_index
                    or identity in rejected_datasets
                ):
                    dataset = (
                        dataset_index.get(identity)
                        if isinstance(identity, str)
                        else None
                    )
                    if (
                        preview_skips is not None
                        and dataset is not None
                        and dataset.datasource.name in selected_aliases
                    ):
                        _preview_skip(
                            preview_skips,
                            raw,
                            dataset.datasetQualifiedName,
                            rejected_datasets.get(
                                dataset.id, "dataset_identity_missing"
                            ),
                        )
                    _warn_mapping(
                        configuration,
                        rejected_datasets.get(identity, "dataset_identity_missing")
                        if isinstance(identity, str)
                        else "dataset_reference_invalid",
                        check_id=raw.get("id"),
                        column=raw.get("column"),
                        dataset=dataset,
                        dataset_id=identity if isinstance(identity, str) else None,
                        datasource_id=selected_aliases.get(dataset.datasource.name)
                        if dataset is not None
                        else None,
                    )
                    break
            if not identities:
                _warn_mapping(
                    configuration,
                    "dataset_reference_missing",
                    check_id=raw.get("id"),
                    column=raw.get("column"),
                )
            continue
        metrics["checks_seen"] += 1
        column = raw.get("column")
        if (
            len(identities) != 1
            or not isinstance(references, list)
            or len(references) != 1
            or (
                column is not None
                and (not isinstance(column, str) or not column.strip())
            )
        ):
            metrics["mapping_failures"] += 1
            metrics["results_skipped"] += int(
                raw.get("lastCheckResultValue") is not None
            )
            reasons["unsupported_scope"] += 1
            if preview_skips is not None:
                _preview_skip(
                    preview_skips, raw, relevant[0].locator, "unsupported_scope"
                )
            _warn_mapping(
                configuration,
                "unsupported_scope",
                check_id=raw.get("id"),
                column=column,
                scope=relevant[0],
            )
            continue
        plans.append((raw, relevant[0], column if isinstance(column, str) else None))
    # One batched exact lookup replaces per-check queries and never falls back to display names.
    locators = {scope.locator for _, scope, _ in plans}
    locators.update(
        scope.locator + "/" + quote(column, safe="")
        for _, scope, column in plans
        if column is not None
    )
    options = configuration.connection_options_json
    assert isinstance(options, SodaConnectionOptions)
    matches: dict[tuple[int, str], list[tuple[int, str]]] = defaultdict(list)
    with db_factory() as db:
        for identity, target_id, locator, kind in db.execute(
            select(
                Asset.id,
                Asset.source_system_id,
                Asset.external_qualified_name,
                AssetType.code,
            )
            .join(AssetType)
            .where(
                Asset.source_system_id.in_(
                    {scope.catalog.target_id for _, scope, _ in plans}
                ),
                Asset.scan_eligible.is_(True),
                Asset.status.in_(("active", "deprecated")),
                AssetType.code.in_(("table", "view", "column")),
                Asset.external_qualified_name.collate("C").in_(locators),
                Asset.effective_domain_id == domain_id
                if domain_id is not None
                else true(),
            )
        ):
            if locator is not None and target_id is not None:
                matches[target_id, locator].append((identity, kind))
    observations = []
    check_ids: set[str] = set()
    for raw, scope, column in plans:
        locator = (
            scope.locator
            if column is None
            else scope.locator + "/" + quote(column, safe="")
        )
        table, subject = (
            matches[scope.catalog.target_id, scope.locator],
            matches[scope.catalog.target_id, locator],
        )
        if (
            len(table) != 1
            or table[0][1] not in {"table", "view"}
            or len(subject) != 1
            or subject[0][1]
            not in ({"column"} if column is not None else {"table", "view"})
        ):
            metrics["mapping_failures"] += 1
            metrics["results_skipped"] += int(
                raw.get("lastCheckResultValue") is not None
            )
            reasons["asset_not_uniquely_mapped"] += 1
            if preview_skips is not None:
                reason = (
                    "asset_match_ambiguous"
                    if len(table) > 1 or len(subject) > 1
                    else "column_missing"
                    if column is not None
                    and len(table) == 1
                    and table[0][1] in {"table", "view"}
                    else "asset_missing"
                )
                _preview_skip(preview_skips, raw, locator, reason)
            _warn_mapping(
                configuration,
                "asset_not_uniquely_mapped",
                check_id=raw.get("id"),
                column=column,
                scope=scope,
                table_match_count=len(table),
                subject_match_count=len(subject),
            )
            continue
        # Unmapped records are discarded before their check/result payloads are validated or retained.
        check = Check.model_validate(raw)
        if check.id in check_ids:
            raise SyncFailure(
                "soda_identity_ambiguous", "Soda returned duplicate check identities"
            )
        check_ids.add(check.id)
        latest = check.lastCheckResultValue
        result = None
        if latest is not None:
            metrics["results_received"] += 1
            outcome = {
                "pass": "pass",
                "passed": "pass",
                "warn": "warn",
                "warning": "warn",
                "fail": "fail",
                "failed": "fail",
                "error": "error",
            }.get(check.evaluationStatus.lower())
            if (
                outcome is None
                or latest.id is None
                or check.lastCheckRunTime is None
                or check.lastCheckRunTime.tzinfo is None
            ):
                metrics["results_skipped"] += 1
                reasons["evaluation_incomplete_or_unsupported"] += 1
            else:
                result = DataQualityResultInput.model_validate(
                    {
                        "check_id": 1,
                        "outcome": outcome,
                        "executed_at": check.lastCheckRunTime,
                        "external_result_id": latest.id,
                        "provider_outcome": check.evaluationStatus,
                        "measured_value": latest.value.quantize(
                            Decimal("0.000001"), rounding=ROUND_HALF_UP
                        )
                        if latest.value is not None
                        else None,
                        "data_timestamp": latest.dataTimestamp,
                        "definition_snapshot": check.definition,
                        "scope_snapshot_json": {
                            "dataset_id": scope.dataset_id,
                            "column": column,
                        },
                        "mapping_snapshot_json": {
                            "asset_id": subject[0][0],
                            "catalog_asset_id": scope.catalog.id,
                            "target_source_system_id": scope.catalog.target_id,
                            "datasource_id": scope.datasource_id,
                            "qualified_name": locator,
                        },
                        "provider_metadata_json": {
                            "diagnostics": _diagnostics(latest.diagnostics)
                        },
                    }
                )
        observations.append(
            Observation(
                check, scope, subject[0][0], table[0][0], locator, column, result
            )
        )
    return observations, metrics, dict(reasons)


def _preview_skip(
    rows: list[SodaImportPreviewCheck],
    raw: dict[str, JsonValue],
    path: str,
    reason: str,
) -> None:
    # A rejected check can be explained without returning its Soda payload.
    name = raw.get("name")
    rows.append(
        SodaImportPreviewCheck(
            name=name[:255] if isinstance(name, str) else "Unnamed Soda check",
            asset_path=path,
            evaluation="skipped",
            reason=reason,
        )
    )


def _rule_keys(options: SodaConnectionOptions, check: Check) -> set[str]:
    # The provider can select configured standard codes only.
    mapping = options.business_rule_mapping
    if mapping is None or not isinstance(check.attributes, dict):
        return set()
    code = check.attributes.get(mapping.attribute)
    return set(mapping.standard_codes.get(code, ())) if isinstance(code, str) else set()


def _preview_observations(
    db: Session,
    actor: User,
    source_id: int,
    options: SodaConnectionOptions,
    observations: list[Observation],
) -> list[SodaImportPreviewCheck]:
    # Read current check and evaluation identities with the same scope used by persistence.
    checks = {
        (asset_id, external_id): check_id
        for asset_id, external_id, check_id in db.execute(
            select(
                DataQualityCheck.asset_id,
                DataQualityCheck.external_check_id,
                DataQualityCheck.id,
            ).where(
                DataQualityCheck.provider == "soda",
                DataQualityCheck.external_instance_key == f"source-system:{source_id}",
                tuple_(
                    DataQualityCheck.asset_id,
                    DataQualityCheck.external_check_id.collate("C"),
                ).in_({(item.asset_id, item.check.id) for item in observations}),
            )
        )
    }
    ids = checks.values()
    evaluations = set(
        db.execute(
            select(
                DataQualityResult.check_id, DataQualityResult.external_result_id
            ).where(
                tuple_(
                    DataQualityResult.check_id, DataQualityResult.external_result_id
                ).in_(
                    {
                        (
                            checks[(item.asset_id, item.check.id)],
                            item.result.external_result_id,
                        )
                        for item in observations
                        if item.result is not None
                        and (item.asset_id, item.check.id) in checks
                    }
                )
            )
        )
    )
    # Resolve stable keys to their current version and read only links relevant to this preview.
    rule_keys = {
        key for item in observations for key in _rule_keys(options, item.check)
    }
    latest_versions = (
        select(BusinessRule.rule_key, func.max(BusinessRule.version).label("version"))
        .where(BusinessRule.rule_key.in_(rule_keys))
        .group_by(BusinessRule.rule_key)
        .subquery()
    )
    latest = {
        rule.rule_key: rule
        for rule in db.scalars(
            select(BusinessRule).join(
                latest_versions,
                (BusinessRule.rule_key == latest_versions.c.rule_key)
                & (BusinessRule.version == latest_versions.c.version),
            )
        )
        if rule.status != "retired"
        and contribution_decision(
            db,
            actor,
            authorized=True,
            action=CA.RELATIONSHIPS,
            scopes=[ContributionScope(CS.BUSINESS_RULE, rule.data_domain_id)],
        ).allowed
    }
    links = set(
        db.execute(
            select(
                BusinessRuleDataQualityCheck.business_rule_id,
                BusinessRuleDataQualityCheck.data_quality_check_id,
            ).where(
                BusinessRuleDataQualityCheck.business_rule_id.in_(
                    [rule.id for rule in latest.values()]
                ),
                BusinessRuleDataQualityCheck.data_quality_check_id.in_(ids),
            )
        )
    )
    rows = []
    for item in observations:
        check_id = checks.get((item.asset_id, item.check.id))
        keys = _rule_keys(options, item.check)
        linked = sum(
            (latest[key].id, check_id) in links for key in keys if key in latest
        )
        unavailable = len(keys - latest.keys())
        duplicate = (
            item.result is not None
            and (check_id, item.result.external_result_id) in evaluations
        )
        rows.append(
            SodaImportPreviewCheck(
                name=item.check.name,
                asset_path=item.locator,
                evaluation="skipped"
                if item.result is None
                else "already_imported"
                if duplicate
                else "new",
                reason=(
                    "evaluation_incomplete_or_unsupported"
                    if item.check.lastCheckResultValue is not None
                    else "evaluation_missing"
                )
                if item.result is None
                else None,
                new_rule_links=len(keys) - unavailable - linked,
                existing_rule_links=linked,
                unavailable_rules=unavailable,
            )
        )
    return rows


def load_soda_catalog(
    db: Session, actor: User, source_id: int, datasource_id: str
) -> tuple[SourceSystemConnectionRead, Catalog, SodaMetadataClient]:
    # Check administrator authority and saved catalogue eligibility before any provider request.
    require_admin(actor)
    if actor.is_disabled:
        raise HTTPException(403, "An enabled administrator is required")
    source = db.get(SourceSystem, source_id)
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source_id
        )
    )
    if source is None or source.source_type != "soda":
        raise HTTPException(404, "Soda Source System not found")
    if (
        not source.is_active
        or connection is None
        or not connection.is_enabled
        or not connection.encrypted_password
    ):
        raise HTTPException(409, "An active, enabled Soda connection is required")
    configuration = SourceSystemConnectionRead.model_validate(connection)
    catalog = eligible_catalogs(configuration, db).get(datasource_id)
    if catalog is None:
        raise HTTPException(
            409, "This Soda datasource has no eligible saved catalog mapping"
        )
    try:
        client = SodaMetadataClient(
            connection.host,
            connection.port,
            connection.username,
            decrypt_password(connection.encrypted_password),
        )
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(503, "Source credentials are unavailable") from None
    # Release the request's database transaction before reading live Soda metadata.
    db.rollback()
    return configuration, catalog, client


def require_current_soda_catalog(
    db: Session,
    actor: User,
    configuration: SourceSystemConnectionRead,
    datasource_id: str,
    catalog: Catalog,
) -> None:
    # A provider read cannot authorize work against settings that changed mid-request.
    current = db.get(SourceSystemConnection, configuration.id)
    current_source = db.get(SourceSystem, configuration.source_system_id)
    if (
        current is None
        or current_source is None
        or not current_source.is_active
        or current_source.source_type != "soda"
        or SourceSystemConnectionRead.model_validate(current).model_dump(
            include=CONFIGURATION_FIELDS
        )
        != configuration.model_dump(include=CONFIGURATION_FIELDS)
        or eligible_catalogs(configuration, db).get(datasource_id) != catalog
    ):
        raise HTTPException(409, "Soda catalog configuration changed; preview again")
    require_admin(actor)
    if actor.is_disabled:
        raise HTTPException(403, "An enabled administrator is required")


def preview_import(
    db: Session, actor: User, source_id: int, datasource_id: str
) -> SodaImportPreview:
    configuration, catalog, client = load_soda_catalog(
        db, actor, source_id, datasource_id
    )
    skipped: list[SodaImportPreviewCheck] = []
    try:
        observations, _, _ = _collect(
            client,
            configuration,
            {datasource_id: catalog},
            lambda: Session(db.get_bind()),
            only_datasource_id=datasource_id,
            preview_skips=skipped,
        )
    except ConnectorError as error:
        raise HTTPException(502, error.user_message) from None
    except (ValidationError, InvalidOperation, HTTPException, SyncFailure):
        raise HTTPException(502, "Soda metadata could not be previewed") from None
    require_current_soda_catalog(db, actor, configuration, datasource_id, catalog)
    options = configuration.connection_options_json
    assert isinstance(options, SodaConnectionOptions)
    rows = skipped + _preview_observations(db, actor, source_id, options, observations)
    return SodaImportPreview(
        catalog_asset_id=catalog.id,
        checks=sorted(rows, key=lambda row: row.name.casefold()),
    )


def execute_quality_scan(
    lease: RunLease, factory: Callable[[], Session], require_owner: Callable[[], None]
) -> SourceSystemSyncRunRead:
    # Reuse the shared worker lease; no database transaction remains open during provider requests.
    from app.external_applications.quality_service import authorize_execution

    with factory() as db, db.begin():
        run = fenced_run(db, lease)
        source = db.get_one(SourceSystem, lease.source_id)
        connection = db.scalars(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        ).one()
        if (
            source.source_type != "soda"
            or not source.is_active
            or not connection.is_enabled
            or not connection.encrypted_password
        ):
            raise SyncFailure(
                "soda_connection_unavailable",
                "An active, enabled Soda connection is required",
            )
        configuration = SourceSystemConnectionRead.model_validate(connection)
        application_scope = authorize_execution(db, run)
        catalogs = eligible_catalogs(configuration, db, required=True)
        if application_scope is not None:
            catalogs = {
                application_scope.datasource_id: catalogs[
                    application_scope.datasource_id
                ]
            }
        client = SodaMetadataClient(
            connection.host,
            connection.port,
            connection.username,
            decrypt_password(connection.encrypted_password),
        )
        client.before_page = require_owner
        record_activity(
            run, "reading", "Reading latest evaluations for mapped Soda catalog scopes."
        )
    try:
        observations, metrics, reasons = (
            _collect(client, configuration, catalogs, factory)
            if application_scope is None
            else _collect(
                client,
                configuration,
                catalogs,
                factory,
                only_datasource_id=application_scope.datasource_id,
                domain_id=application_scope.domain_id,
            )
        )
    except ConnectorError as error:
        raise SyncFailure(type(error).__name__, error.user_message) from None
    except HTTPException:
        raise SyncFailure(
            "soda_metadata_unavailable",
            "Soda metadata could not be read; verify the connection and permissions",
        ) from None
    except (ValidationError, InvalidOperation):
        raise SyncFailure(
            "soda_payload_invalid",
            "Soda returned invalid quality metadata or measurements",
        ) from None
    require_owner()
    # The complete collection result pins the number of observations available to save.
    work = ScanWorkProgress(unit="observations", total=len(observations), completed=0)
    with factory() as db, db.begin():
        run = fenced_run(db, lease)
        authorize_execution(db, run)
        record_scan_work(run, work)
    # Each bounded transaction commits checks, observations, assessments and counters together.
    for offset in range(0, len(observations), 100):
        require_owner()
        with factory() as db, db.begin():
            run = fenced_run(db, lease)
            authorize_execution(db, run)
            current = db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == lease.source_id
                )
            ).one()
            if not db.get_one(SourceSystem, lease.source_id).is_active or (
                SourceSystemConnectionRead.model_validate(current).model_dump(
                    include=CONFIGURATION_FIELDS
                )
                != configuration.model_dump(include=CONFIGURATION_FIELDS)
            ):
                raise SyncFailure(
                    "soda_configuration_changed",
                    "Soda configuration changed; start a new scan",
                )
            batch = observations[offset : offset + 100]
            ids = {
                identity
                for item in batch
                for identity in (item.asset_id, item.table_id, item.scope.catalog.id)
            }
            provider_writes.lock_provider_assets(db, sorted(ids))
            assets = {
                asset.id: asset
                for asset in db.scalars(
                    select(Asset)
                    .where(Asset.id.in_(ids))
                    .order_by(Asset.id)
                    .with_for_update(of=Asset)
                )
            }
            available = eligible_catalogs(configuration, db)
            options = configuration.connection_options_json
            assert isinstance(options, SodaConnectionOptions)
            checks_by_rule: dict[str, set[int]] = defaultdict(set)
            changed: set[int] = set()
            for item in batch:
                if (
                    available.get(item.scope.datasource_id) != item.scope.catalog
                    or any(
                        identity not in assets
                        or not assets[identity].scan_eligible
                        or assets[identity].status not in {"active", "deprecated"}
                        or assets[identity].source_system_id
                        != item.scope.catalog.target_id
                        or (
                            application_scope is not None
                            and assets[identity].resolve_domain_id()
                            != application_scope.domain_id
                        )
                        for identity in (item.asset_id, item.table_id)
                    )
                    or assets[item.asset_id].external_qualified_name != item.locator
                    or (
                        assets[item.table_id].asset_type.code not in {"table", "view"}
                        or assets[item.asset_id].asset_type.code
                        not in (
                            {"column"} if item.column is not None else {"table", "view"}
                        )
                    )
                ):
                    metrics["mapping_failures"] = metrics.get("mapping_failures", 0) + 1
                    metrics["results_skipped"] = metrics.get(
                        "results_skipped", 0
                    ) + int(item.result is not None)
                    reasons["asset_became_unavailable"] = (
                        reasons.get("asset_became_unavailable", 0) + 1
                    )
                    _warn_mapping(
                        configuration,
                        "asset_became_unavailable",
                        check_id=item.check.id,
                        column=item.column,
                        scope=item.scope,
                    )
                    continue
                identity = provider_writes.ProviderIdentity(
                    "soda", f"source-system:{lease.source_id}"
                )
                receipt = provider_writes.upsert_provider_check(
                    db,
                    identity,
                    provider_writes.ProviderCheckDefinition(
                        asset_id=item.asset_id,
                        external_check_id=item.check.id,
                        name=item.check.name,
                        description=item.check.description,
                        definition=item.check.definition,
                        check_type=item.check.checkType,
                        external_url=item.check.cloudUrl,
                        scope_json={
                            "dataset_id": item.scope.dataset_id,
                            "column": item.column,
                            "datasource_id": item.scope.datasource_id,
                            "catalog_asset_id": item.scope.catalog.id,
                        },
                        provider_updated_at=item.check.lastUpdated,
                        observed_at=run.started_at,
                        evaluation_status=item.check.evaluationStatus,
                    ),
                )
                metric = "checks_created" if receipt.created else "checks_updated"
                metrics[metric] = metrics.get(metric, 0) + 1
                changed.add(item.asset_id)
                # Only explicit standard codes on accepted checks can request evidence links.
                for rule_key in _rule_keys(options, item.check):
                    checks_by_rule[rule_key].add(receipt.check_id)
                if item.result is None:
                    continue
                retained = provider_writes.ingest_provider_observation(
                    db,
                    identity,
                    check_id=receipt.check_id,
                    external_check_id=item.check.id,
                    result=item.result,
                    ingestion_run_id=run.id,
                )
                metric = "results_created" if retained else "results_duplicate"
                metrics[metric] = metrics.get(metric, 0) + 1
            if checks_by_rule:
                # External Applications have quality-ingestion authority only. A human scan
                # can author rule versions if its requester still has administrator authority.
                requester = (
                    db.get(User, run.requested_by_id)
                    if application_scope is None and run.requested_by_id is not None
                    else None
                )
                if (
                    requester is not None
                    and not requester.is_disabled
                    and is_admin(requester)
                ):
                    skipped = add_imported_check_links(db, requester, checks_by_rule)
                    for reason, count in skipped.items():
                        reasons[reason] = reasons.get(reason, 0) + count
            provider_writes.refresh_provider_assessments(db, sorted(changed))
            record_scan_work(
                run, work.model_copy(update={"completed": offset + len(batch)})
            )
            run.quality_metrics_json = metrics.copy()
            run.diagnostics_json = [
                {"reason": reason, "count": count} for reason, count in reasons.items()
            ]
            record_activity(
                run,
                "saving",
                "Saved matched quality evidence; unmapped scopes were excluded.",
            )
    with factory() as db, db.begin():
        run = fenced_run(db, lease, terminal=True)
        authorize_execution(db, run)
        run.quality_metrics_json = metrics.copy()
        run.diagnostics_json = [
            {"reason": reason, "count": count} for reason, count in reasons.items()
        ]
        run.inventory_complete = True
        run.status = "succeeded"
        run.completed_at = run.heartbeat_at = database_now(db)
        record_activity(
            run,
            "completed",
            "Quality scan completed. Only mapped checks and evaluations were retained.",
        )
    with factory() as db:
        return SourceSystemSyncRunRead.model_validate(
            db.get_one(type(run), lease.run_id)
        )
