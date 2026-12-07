"""Coverage policy and transport contracts without database mutations."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.data_management_maturity import coverage
from app.users.model import User


def test_coverage_is_direct_active_check_and_has_no_result_dependency() -> None:
    """The configured coverage predicate only uses the attached active check."""
    sql = str(coverage._assets().select().compile(dialect=postgresql.dialect()))
    assert "data_quality_check.asset_id = asset.id" in sql
    assert "data_quality_check.status = %(status_1)s" in sql
    assert "data_quality_result" not in sql
    assert "asset_relationship" not in sql


def test_coverage_metric_keeps_unmapped_outside_denominator() -> None:
    """Unmapped designations remain visible without becoming covered records."""
    metric = coverage._metric(
        "approved_cdes_with_data_quality_coverage_gaps",
        {"fully_covered": 2, "partially_covered": 1, "uncovered": 1, "unmapped": 3},
    )
    assert (
        metric.numerator,
        metric.denominator,
        metric.percentage,
        metric.unmapped,
    ) == (2, 4, 50.0, 3)
    empty = coverage._metric(
        "data_products_with_data_quality_coverage_gaps", {"unmapped": 2}
    )
    assert empty.percentage is None
    assert empty.percentage_status == "not_applicable"


def test_coverage_authorizes_before_reading_database() -> None:
    """A guest cannot invoke coverage service evaluation directly."""
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        coverage.overview(
            db,
            User(id=9, role="guest"),
            domain_ids=None,
            domain_scope="direct",
            include_enterprise_shared=None,
            include_unassigned=None,
        )
    assert error.value.status_code == 403
    db.execute.assert_not_called()
