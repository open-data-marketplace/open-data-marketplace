"""Verify the authenticated Data Domain quality overview contract."""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_catalogue_reader
from app.data_quality import service
from app.data_quality.schemas import (
    DataQualityDomainOverviewItem,
    DataQualityDomainOverviewPage,
    DataQualityDomainOverviewSummary,
)
from app.main import app
from app.users.model import User

client = TestClient(app)


def overview_page() -> DataQualityDomainOverviewPage:
    """Provide one compact quality row for the route's public response model."""
    return DataQualityDomainOverviewPage(
        items=[
            DataQualityDomainOverviewItem(
                domain_id=4,
                domain_name="Risk",
                description="Risk data",
                icon="shield",
                score=None,
                rag_status="unknown",
                coverage=Decimal("0"),
                asset_coverage=Decimal("0"),
                total_assets=0,
                assessed_assets=0,
                unassessed_assets=0,
                unknown_assessments=0,
                total_active_checks=0,
                passed_checks=0,
                warned_checks=0,
                failed_checks=0,
                error_checks=0,
                missing_checks=0,
                assessed_at=None,
            )
        ],
        total=1,
        offset=2,
        limit=5,
        summary=DataQualityDomainOverviewSummary(
            total_domains=3,
            green_domains=1,
            amber_domains=1,
            red_domains=0,
            unknown_domains=1,
        ),
    )


@pytest.mark.parametrize("root_only", [False, True])
def test_domain_quality_overview_forwards_filters_and_returns_search_scope_counts(
    monkeypatch,
    root_only: bool,
) -> None:
    session = MagicMock()
    loader = MagicMock(return_value=overview_page())
    monkeypatch.setattr(service, "read_domain_quality_overview", loader)
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_catalogue_reader] = lambda: User(id=1, role="admin")
    try:
        response = client.get(
            "/data-quality/domains/overview?search=Risk&rag_status=amber"
            "&sort_by=score&sort_direction=desc&offset=2&limit=5"
            + ("&root_only=true" if root_only else "")
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    assert response.json()["summary"] == {
        "total_domains": 3,
        "green_domains": 1,
        "amber_domains": 1,
        "red_domains": 0,
        "unknown_domains": 1,
    }
    loader.assert_called_once_with(
        session,
        search="Risk",
        rag_status="amber",
        sort_by="score",
        sort_direction="desc",
        offset=2,
        limit=5,
        public=False,
        root_only=root_only,
    )


def test_domain_quality_overview_rejects_unknown_rag_filter() -> None:
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[get_catalogue_reader] = lambda: User(id=1, role="admin")
    try:
        response = client.get("/data-quality/domains/overview?rag_status=purple")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
