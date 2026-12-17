"""Validate request contracts for Data Quality management and ingestion."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.principal import AgentPrincipal
from app.data_quality.model import DataQualityCheck
from app.data_quality.schemas import (
    DataQualityCheckCreate,
    DataQualityCheckRead,
    DataQualityCheckUpdate,
    DataQualityExecutionCreate,
    DataQualityResultInput,
)
from app.data_quality.service import _authorize_ingestion, _database_datetime
from app.external_agents.permissions import require_tool
from app.soda.schemas import SodaDatasetEvidenceRead
from app.source_systems.model import SourceSystem


def test_locally_managed_checks_do_not_require_external_identity() -> None:
    check = DataQualityCheckCreate(asset_id=1, name="  Completeness  ")

    assert check.name == "Completeness"
    assert check.external_instance is None
    assert check.external_check_id is None


def test_check_update_rejects_null_required_fields_and_blank_identity() -> None:
    with pytest.raises(ValidationError):
        DataQualityCheckUpdate(name=None)
    with pytest.raises(ValidationError):
        DataQualityCheckCreate(
            asset_id=1,
            name="Completeness",
            external_check_id="   ",
        )


def test_execution_ingestion_rejects_duplicate_check_results() -> None:
    result = DataQualityResultInput(check_id=1, outcome="pass")

    with pytest.raises(ValidationError, match="only one result per check"):
        DataQualityExecutionCreate(
            started_at=datetime(2026, 1, 1),
            results=[result, result],
        )


def test_browser_projections_preserve_only_http_evidence_links() -> None:
    # Legacy check metadata and provider evidence share the same browser-link restrictions.
    unsupported = "file:///example/notes"
    web = "https://quality.example.test/datasets/orders"
    timestamp = datetime(2026, 1, 1)
    check = DataQualityCheckRead(
        id=1,
        asset_id=2,
        name="Completeness",
        description=None,
        check_type=None,
        provider="soda",
        external_instance=None,
        external_check_id=None,
        external_url=unsupported,
        definition=None,
        severity="medium",
        weight=Decimal(1),
        status="active",
        freshness_interval_hours=None,
        created_at=timestamp,
        updated_at=timestamp,
    )
    assert check.external_url is None
    evidence = SodaDatasetEvidenceRead.model_validate(
        {
            "datasource_id": "1",
            "datasource_name": "Warehouse",
            "dataset_id": "2",
            "dataset_qualified_name": "orders",
            "dataset_cloud_url": web,
            "checks": [{"id": "1", "name": "Completeness", "cloud_url": unsupported}],
            "contracts": [{"id": "2", "cloud_url": unsupported}],
            "scans": [{"id": "3", "cloud_url": unsupported}],
        }
    )
    assert evidence.dataset_cloud_url == web
    assert evidence.checks[0].cloud_url is None
    assert evidence.contracts[0].cloud_url is None
    assert evidence.scans[0].cloud_url is None


def test_external_timestamps_are_normalized_to_naive_utc_for_mysql() -> None:
    instant = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    assert _database_datetime(instant) == datetime(2026, 1, 1, 12, 0)


def test_ingestion_agent_is_limited_to_its_exact_data_domain() -> None:
    asset = Asset(asset_type_id=1, name="Orders")
    asset.source_system = SourceSystem(
        code="warehouse",
        name="Warehouse",
        source_type="mysql",
        data_domain_id=7,
    )
    agent = AgentPrincipal(
        agent_id=1,
        credential_id=2,
        name="quality-ingestor",
        domain_id=7,
        domain_role="steward",
        permissions=frozenset({"data_quality.ingest"}),
    )

    require_tool(agent, "data_quality", "ingest")
    check = DataQualityCheck(asset=asset, name="Imported check", provider="soda")
    _authorize_ingestion(Session(), agent, [check])

    out_of_scope_agent = AgentPrincipal(
        agent_id=1,
        credential_id=2,
        name="quality-ingestor",
        domain_id=8,
        domain_role="steward",
        permissions=frozenset({"data_quality.ingest"}),
    )
    with pytest.raises(HTTPException, match="Privileged Data Quality ingestion access"):
        _authorize_ingestion(Session(), out_of_scope_agent, [check])
