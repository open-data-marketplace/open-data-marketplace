"""Coverage and historical evidence keep ongoing compatibility conclusions honest."""

from copy import deepcopy
from datetime import datetime
from unittest.mock import Mock

from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.connectors.models import DiscoveryEnumeration
from app.data_products.compatibility_service import classify, covered, observed_snapshot
from app.data_products.model import DataProductRelease
from app.source_systems.model import SourceSystemSyncRun
from tests.data_products.test_product_publications import baseline


def test_unsupported_constraints_allow_compatible_assessment_after_exact_restoration():
    # Exact source restoration can recover without inventing keys or constraint populations.
    original = baseline()
    original["elements"]["out/table"]["metadata"] = {}
    original["elements"]["out/id"]["metadata"].pop("constraints")
    frozen = deepcopy(original)
    renamed = deepcopy(original)
    renamed["elements"]["out/table"]["qualified_name"] = "mysql://s/db/renamed"
    release = DataProductRelease(id=1, data_product_id=1, version="1.0.0")
    status, findings, _warnings = classify(release, original, renamed, [])
    assert status == "broken"
    assert any(item.code == "PHYSICAL_MAPPING_CHANGED" for item in findings)
    status, findings, warnings = classify(release, original, deepcopy(original), [])
    assert status == "compatible"
    assert not findings
    assert not warnings
    assert original == frozen


def test_specific_failed_population_overrides_broad_complete_coverage():
    # A schema listing cannot certify columns hidden by table-level permissions.
    enumerations = [
        DiscoveryEnumeration(
            container_identity="mysql://s/db",
            asset_type_codes=("column",),
            status="complete",
        ),
        DiscoveryEnumeration(
            container_identity="mysql://s/db/t",
            asset_type_codes=("column",),
            status="forbidden",
        ),
    ]
    assert not covered("mysql://s/db/t/id", "column", enumerations)
    assert covered("mysql://s/db/other/id", "column", enumerations)


def test_historical_shallow_tables_do_not_invent_column_promises():
    # Today's descendants cannot establish what an old release promised at publication.
    old = baseline()
    old["elements"].pop("out/id")
    old["relationships"] = []
    stamp = datetime(2026, 11, 10)
    table = Asset(
        id=1,
        name="table",
        asset_type=AssetType(code="table", name="Table"),
        scan_eligible=True,
        last_seen_at=stamp,
        external_qualified_name="mysql://s/db/t",
        metadata_json={
            "_source_sync": {
                "schema_observation": {
                    "facts": deepcopy(old["elements"]["out/table"]["metadata"])
                }
            }
        },
    )
    run = SourceSystemSyncRun(id=10, source_system_id=1, started_at=stamp)
    db = Mock(spec=Session)
    db.get.return_value = table
    db.execute.return_value.all.return_value = []
    current, warnings = observed_snapshot(old, run, db, [])
    elements = current["elements"]
    assert isinstance(elements, dict) and set(elements) == {"out/table"}
    db.scalars.assert_not_called()
    status, findings, warnings = classify(
        DataProductRelease(id=1, data_product_id=1, version="1.0.0"),
        old,
        current,
        warnings,
    )
    assert status == "unknown"
    assert not any(item.category == "breaking" for item in findings)
    assert any("Historical" in item.message for item in warnings)
