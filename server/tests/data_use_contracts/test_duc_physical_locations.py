"""Resolve synthetic DAP metadata without implying source-data access."""

import pytest
from fastapi import HTTPException

from app.assets.model import Asset, AssetType
from app.data_use_contracts.generation import server
from app.data_use_contracts.physical_locations import (
    resolve_location,
    validate_column_location,
)
from app.source_systems.model import SourceSystem


def test_dap_catalogue_locations_keep_source_catalogue_and_schema():
    # Contract documents retain the exact DAP identity and advertise a custom metadata source.
    source = SourceSystem(id=1, code="dap_customer", source_type="other")
    table = Asset(
        id=1,
        source_system_id=1,
        asset_type=AssetType(code="table"),
        external_qualified_name="dap_catalog://dap_customer/customer/customer_core/customer_profile",
    )
    column = Asset(
        id=2,
        source_system_id=1,
        asset_type=AssetType(code="column"),
        external_qualified_name=f"{table.external_qualified_name}/customer_id",
    )
    location = resolve_location(table, source)
    field = resolve_location(column, source)
    validate_column_location(field, location)
    assert (location.catalog, location.schema_name, location.table) == (
        "customer",
        "customer_core",
        "customer_profile",
    )
    assert location.database is None
    assert location.physical_name == "customer.customer_core.customer_profile"
    assert field.column == "customer_id"
    document = server(location)
    assert document["type"] == "custom"
    assert document["catalog"] == "customer"


@pytest.mark.parametrize(
    "uri,source_type",
    [
        ("dap_catalog://wrong/customer/core/profile", "other"),
        ("dap_catalog://dap_customer/customer/profile", "other"),
        ("dap_catalog://dap_customer/customer/core/profile?access=all", "other"),
        ("dap_catalog://dap_customer/customer/core/profile", "mysql"),
        ("unknown://dap_customer/customer/core/profile", "other"),
    ],
)
def test_dap_identity_validation_rejects_inconsistent_metadata(uri, source_type):
    # Generic sources cannot bypass canonical source identity, path shape or connector boundaries.
    source = SourceSystem(id=1, code="dap_customer", source_type=source_type)
    asset = Asset(
        id=1,
        source_system_id=1,
        asset_type=AssetType(code="table"),
        external_qualified_name=uri,
    )
    with pytest.raises(HTTPException, match="PHYSICAL_LOCATION"):
        resolve_location(asset, source)
