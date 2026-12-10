"""Availability assessment never interprets producer validation or incomplete listings."""

from datetime import datetime
from unittest.mock import Mock

import pytest

from app.assets.model import Asset
from app.connectors.models import DiscoveryEnumeration
from app.data_products.compatibility_service import assess_bundle_availability
from app.source_systems.model import SourceSystemSyncRun

VOLUME = "unity_catalog://demo/banking/delivery/:volume:knowledge"
BUNDLE = VOLUME + "/loan-renewal"


@pytest.mark.parametrize(
    ("observed", "eligible", "status", "code"),
    [
        (True, True, "limited", None),
        (True, False, "limited", "OKF_BUNDLE_MARKERS_MISSING"),
        (False, False, "limited", "OKF_BUNDLE_UNAVAILABLE"),
        (False, False, "forbidden", None),
    ],
)
def test_bundle_availability_requires_exact_files_evidence(
    observed, eligible, status, code
) -> None:
    db = Mock()
    db.scalars.return_value = [1] if eligible else []
    run = SourceSystemSyncRun(started_at=datetime(2026, 12, 9))
    asset = Asset(
        id=1,
        name="loan-renewal",
        external_qualified_name=BUNDLE,
        last_seen_at=run.started_at if observed else datetime(2026, 12, 8),
    )
    result = assess_bundle_availability(
        {"elements": {"loan-renewal": {"qualified_name": BUNDLE, "asset_id": 1}}},
        {1: asset},
        run,
        db,
        [
            DiscoveryEnumeration(
                container_identity=BUNDLE if observed else VOLUME,
                asset_type_codes=("directory", "file"),
                status=status,
                diagnostic="visibility_unverified"
                if status == "limited"
                else "permission_denied",
            )
        ],
    )
    assert result is not None
    outcome, findings, warnings = result
    assert [finding.code for finding in findings] == ([code] if code else [])
    assert outcome == ("broken" if code else "compatible" if eligible else "unknown")
    assert warnings[-1].code == "OKF_CONTENT_NOT_ASSESSED"
