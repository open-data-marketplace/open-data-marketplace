"""Product output governance is enforced independently of administrator permissions."""

from typing import cast
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.assets.model import Asset, AssetType
from app.data_products import membership, publication_service
from app.data_products.model import DataProduct
from app.data_products.publication_schemas import (
    OutputElement,
    PortProfile,
    RootProfile,
)
from app.source_systems.model import SourceSystem
from app.users.model import User


@pytest.mark.parametrize("source_id", [3, None])
@pytest.mark.parametrize("source_domain", [10, 20, None])
def test_membership_requires_current_source_domain(source_id, source_domain):
    # Missing governance and foreign governance are both ineligible, even with a cached matching Source.
    db = MagicMock()
    asset = Asset(id=4, source_system_id=source_id)
    asset.source_system = SourceSystem(id=3, data_domain_id=10)
    db.scalars.return_value = [SourceSystem(id=3, data_domain_id=source_domain)]
    if source_id == 3 and source_domain == 10:
        membership.require_asset_domain(db, 10, [asset])
    else:
        with pytest.raises(HTTPException) as error:
            membership.require_asset_domain(db, 10, [asset])
        assert error.value.status_code == 422
        assert isinstance(error.value.detail, dict)
        assert cast(dict[str, object], error.value.detail)["code"] == "ASSET_DOMAIN"
    statement = db.scalars.call_args.args[0]
    assert statement._for_update_arg is not None
    assert statement.get_execution_options()["populate_existing"]
    db.commit.assert_not_called()


@pytest.mark.parametrize("replace", [False, True])
def test_staging_rejects_foreign_assets_before_membership_changes(replace):
    # Imports, successor proposals and publication cannot bypass governance through bulk staging.
    db = MagicMock()
    product = DataProduct(id=1, domain_id=10, family_id=1)
    asset = Asset(id=4, source_system_id=3)
    db.scalars.side_effect = (
        [[4], [SourceSystem(id=3, data_domain_id=20)]]
        if replace
        else [[SourceSystem(id=3, data_domain_id=20)]]
    )
    with patch.object(membership, "lock_membership_assets", return_value=[asset]):
        with pytest.raises(HTTPException) as error:
            membership.stage_memberships(db, product, [4], replace=replace)
    assert error.value.status_code == 422
    db.add.assert_not_called()
    db.execute.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("already_linked", [False, True])
def test_staging_rejects_new_non_table_outputs_and_keeps_existing_links(already_linked):
    # A successor or import cannot add a historical view as an output on a different entry.
    db = MagicMock()
    product = DataProduct(id=1, domain_id=10, family_id=1)
    source = SourceSystem(id=3, data_domain_id=10)
    asset = Asset(
        id=4,
        source_system_id=source.id,
        asset_type=AssetType(code="view"),
        scan_eligible=True,
    )
    db.scalars.side_effect = [[source], [4] if already_linked else []]
    with patch.object(membership, "lock_membership_assets", return_value=[asset]):
        if already_linked:
            membership.stage_memberships(db, product, [4], replace=False)
        else:
            with pytest.raises(HTTPException, match="Only table Assets") as error:
                membership.stage_memberships(db, product, [4], replace=False)
            assert error.value.status_code == 422
    db.add.assert_not_called()
    db.execute.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("field", ["outputPorts", "inputPorts"])
@pytest.mark.parametrize("source_domain", [10, 20, None])
def test_publication_checks_outputs_without_restricting_upstream_inputs(
    field, source_domain
):
    # Human declarations use the same output rule; cross-domain consumption remains a separate concept.
    db = MagicMock()
    asset = Asset(
        id=4,
        source_system_id=3,
        source_system=SourceSystem(id=3, data_domain_id=source_domain, is_active=True),
        asset_type=AssetType(code="table", is_active=True),
        status="active",
        external_qualified_name="demo.table",
    )
    db.scalars.side_effect = [[asset], [asset.source_system]]
    root = RootProfile(
        profile="marketplace-publishing-v1",
        domain_id=10,
        environment="catalog",
        owner_reference_kind="username",
        update_frequency="daily",
    )
    profile = PortProfile(
        profile="marketplace-publishing-v1",
        elements=[
            OutputElement(
                logical_name="table", kind="table", qualified_name="demo.table"
            )
        ],
    )
    with patch.object(publication_service, "port_profile", return_value=profile):
        if field == "outputPorts" and source_domain != 10:
            with pytest.raises(HTTPException) as error:
                publication_service.port_mappings(
                    {field: [{"name": "demo"}]}, field, db, User(role="admin"), root
                )
            assert error.value.status_code == 422
            assert isinstance(error.value.detail, dict)
            assert cast(dict[str, object], error.value.detail)["code"] == "ASSET_DOMAIN"
        else:
            result = publication_service.port_mappings(
                {field: [{"name": "demo"}]}, field, db, User(role="admin"), root
            )
            assert result["demo/table"][1] is asset
    db.add.assert_not_called()
    db.commit.assert_not_called()
