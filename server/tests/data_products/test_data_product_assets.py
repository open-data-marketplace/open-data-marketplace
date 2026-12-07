from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.errors import DeadlockDetected, LockNotAvailable, UndefinedObject
from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError

from app.assets.model import Asset, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import service
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User


@pytest.fixture(autouse=True)
def enabled_product_contributions(monkeypatch):
    # These unit tests use fake sessions to isolate existing Product rules; PostgreSQL contribution tests cover the new guard.
    monkeypatch.setattr(
        "app.data_products.contributions.require_contribution",
        lambda *args, **kwargs: None,
    )


client = TestClient(app)
timestamp = datetime.fromisoformat("2026-10-15T12:00:00")


@pytest.mark.parametrize("error", [LockNotAvailable, DeadlockDetected])
def test_membership_lock_conflicts_are_deliberate_retryable_responses(error):
    session = MagicMock()
    session.get.side_effect = OperationalError(
        "SELECT FOR UPDATE", {}, error("Concurrent membership")
    )
    with pytest.raises(HTTPException) as conflict:
        service._lock_asset_for_membership(session, 1)
    assert conflict.value.status_code == 409
    session.rollback.assert_called_once()


def test_membership_lock_does_not_hide_unexpected_database_errors():
    session = MagicMock()
    session.get.side_effect = OperationalError(
        "SELECT FOR UPDATE", {}, UndefinedObject("Unexpected failure")
    )
    with pytest.raises(OperationalError):
        service._lock_asset_for_membership(session, 1)


def make_product(product_id: int = 30, owner_id: int = 1) -> DataProduct:
    return DataProduct(
        id=product_id,
        family_id=product_id,
        name=f"Product {product_id}",
        definition="A product definition.",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=owner_id,
        domain_id=10,
        certification_status=True,
        icon="database",
        status="published",
        last_updated=timestamp,
    )


def make_asset(status: str = "active") -> Asset:
    asset_type = AssetType(
        id=4,
        code="table",
        name="Table",
        description=None,
        icon=None,
        is_active=True,
        is_system_default=True,
        sort_order=10,
    )
    return Asset(
        id=5,
        asset_type_id=4,
        asset_type=asset_type,
        name="dim_customer",
        display_name="Customer master data",
        description="Customer records",
        status=status,
        origin="discovered",
        source_system_id=6,
        external_id="customer-table",
        external_qualified_name="customer.dim_customer",
        external_url=None,
        metadata_json=None,
        first_discovered_at=timestamp,
        last_seen_at=timestamp,
        metadata_updated_at=timestamp,
    )


def make_association(
    product: DataProduct, asset: Asset, association_id: int = 12
) -> DataProductAsset:
    return DataProductAsset(
        id=association_id,
        data_product_id=product.id,
        data_product=product,
        asset_id=asset.id,
        asset=asset,
        created_at=timestamp,
        updated_at=timestamp,
    )


@pytest.fixture
def context() -> Generator[
    tuple[MagicMock, User, DataProduct, DataProduct, Asset], None, None
]:
    session = MagicMock()
    user = User(id=1, role="guest")
    owner_product = make_product(30, 1)
    other_product = make_product(31, 2)
    asset = make_asset()
    domain = Domain(
        id=10,
        name="Customer",
        description="Customer domain",
        functional_owner_id=1,
    )
    records = {
        (DataProduct, 30): owner_product,
        (DataProduct, 31): other_product,
        (Asset, 5): asset,
        (Domain, 10): domain,
    }
    session.get.side_effect = lambda model, identifier, **kwargs: records.get(
        (model, identifier)
    )
    session.scalar.return_value = None
    session.scalars.return_value.all.return_value = []
    session.scalars.return_value.__iter__.side_effect = lambda: iter(
        [SourceSystem(id=6, data_domain_id=10)]
    )
    session.refresh.side_effect = lambda record: setattr(record, "id", 99)
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield session, user, owner_product, other_product, asset
    finally:
        app.dependency_overrides.clear()


def sql_of(statement) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def test_owner_without_domain_responsibility_cannot_link_asset(context) -> None:
    _session, _user, _product, _other_product, _asset = context

    response = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert response.status_code == 403


def test_domain_responsibility_can_link_asset_and_repeat_link_is_idempotent(
    context,
) -> None:
    session, _user, product, _other_product, _asset = context
    session.scalar.side_effect = [1, None]

    created = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert created.status_code == 201, created.text
    assert created.json()["asset"]["name"] == "dim_customer"
    assert created.json()["asset_type_name"] == "Table"
    association = session.add.call_args.args[0]
    assert association.data_product_id == product.id
    assert association.asset_id == 5
    session.commit.assert_called_once()

    session.scalar.side_effect = [1, make_association(product, make_asset())]
    repeated = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert repeated.status_code == 200
    assert repeated.json()["id"] == 12
    session.add.assert_called_once()


def test_admin_can_link_asset(context) -> None:
    session, user, _product, _other_product, _asset = context
    # Administrators can add eligible tables within the same membership rules.
    user.role = "admin"
    user.id = 9

    response = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert response.status_code == 201
    session.commit.assert_called_once()


def test_non_owner_cannot_link_asset(context) -> None:
    session, user, _product, _other_product, _asset = context
    user.id = 2

    response = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert response.status_code == 403
    session.get.assert_called_once_with(
        DataProduct, 30, with_for_update=True, populate_existing=True
    )
    session.add.assert_not_called()


def test_link_rejects_missing_product_or_asset(context) -> None:
    session, user, _product, _other_product, _asset = context

    assert (
        client.post("/data-products/99/assets", json={"asset_id": 5}).status_code == 404
    )
    user.id = 1
    session.scalar.return_value = 1
    session.get.side_effect = lambda model, identifier, **kwargs: (
        make_product() if (model, identifier) == (DataProduct, 30) else None
    )
    assert (
        client.post("/data-products/30/assets", json={"asset_id": 99}).status_code
        == 404
    )


def test_archived_asset_cannot_be_linked(context) -> None:
    session, _user, _product, _other_product, _asset = context
    session.scalar.side_effect = [1, None]
    session.get.side_effect = lambda model, identifier, **kwargs: (
        make_product() if model is DataProduct else make_asset("archived")
    )

    response = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert response.status_code == 422
    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_asset_assigned_to_another_product_returns_machine_readable_conflict(
    context,
) -> None:
    session, _user, product, other_product, asset = context
    session.scalar.side_effect = [1, make_association(other_product, asset)]

    response = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "detail": "This data asset is already linked to another data product family",
        "code": "asset_already_assigned",
        "asset_id": 5,
    }
    assert product.id == 30
    session.add.assert_not_called()


def test_unique_constraint_race_returns_conflict(context) -> None:
    session, _user, _product, other_product, asset = context
    session.commit.side_effect = IntegrityError("INSERT", {}, Exception("duplicate"))
    session.scalar.side_effect = [1, None, 1, make_association(other_product, asset)]

    response = client.post("/data-products/30/assets", json={"asset_id": 5})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "asset_already_assigned"
    session.rollback.assert_called_once()


def test_unlink_removes_only_association(context) -> None:
    session, _user, product, _other_product, asset = context
    # Working Products have no publication history and retain authorized unlink.
    product.status = "build"
    association = make_association(product, asset)
    session.scalar.side_effect = [1, None, association]

    response = client.delete("/data-products/30/assets/5")

    assert response.status_code == 204
    session.delete.assert_called_once_with(association)
    assert asset.name == "dim_customer"
    session.commit.assert_called_once()


def test_available_asset_search_reports_eligibility_and_excludes_archived_assets(
    context,
) -> None:
    session, _user, _product, _other_product, asset = context
    session.scalar.return_value = 1
    session.execute.return_value.all.return_value = [(asset, False)]

    response = client.get(
        "/data-products/30/available-assets?search=customer&asset_type_id=4"
        "&source_system_id=8&status=active&offset=10&limit=5"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["asset_type_name"] == "Table"
    assert response.json()["items"][0]["membership_allowed"] is False
    sql = sql_of(session.execute.call_args.args[0])
    assert "NOT (EXISTS (SELECT data_product_asset.id" in sql
    assert "asset.status != 'archived'" in sql
    assert "asset.asset_type_id IN (4)" in sql
    assert "asset.source_system_id IN (8)" in sql
    assert "asset.effective_data_domain_id END = 10" in sql
    assert 'marketplace_search_key(asset.name COLLATE "C")' in sql
    assert "LIMIT 5 OFFSET 10" in sql
    assert "asset_type.code = 'table'" in sql


def test_independent_creation_search_requires_no_product_and_reports_eligibility(
    context,
) -> None:
    session, _user, _product, _other_product, asset = context
    session.scalar.return_value = 1
    session.execute.return_value.all.return_value = [(asset, True)]

    response = client.get(
        "/data-products/available-assets?domain_id=10&search=customer&asset_type_id=4"
        "&source_system_id=8&status=active&offset=10&limit=5"
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["membership_allowed"] is True
    session.get.assert_not_called()
    session.commit.assert_not_called()
    sql = sql_of(session.execute.call_args.args[0])
    assert "asset.product_family_id IS NULL" in sql
    assert "NOT (EXISTS (SELECT data_product_asset.id" in sql
    assert "data_product_asset.asset_id = asset.id" in sql
    assert "asset.status != 'archived'" in sql
    assert "asset_type.code = 'table'" in sql
    assert "asset.asset_type_id IN (4)" in sql
    assert "asset.source_system_id IN (8)" in sql
    assert "asset.effective_data_domain_id END = 10" in sql
    assert 'marketplace_search_key(asset.name COLLATE "C")' in sql
    assert "LIMIT 5 OFFSET 10" in sql


def test_independent_asset_picker_is_empty_until_domain_selected(context) -> None:
    # Domainless enterprise assets never qualify before the Product domain is selected.
    session, *_ = context
    session.scalar.return_value = 0
    session.execute.return_value.all.return_value = []
    session.scalars.return_value.__iter__.side_effect = lambda: iter(
        [SourceSystem(id=6, data_domain_id=10)]
    )
    response = client.get("/data-products/available-assets")
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0
    assert "false" in sql_of(session.execute.call_args.args[0]).lower()


def test_asset_picker_facets_use_effective_domain_before_result_filters(context):
    session, *_ = context
    sources = MagicMock()
    sources.__iter__.return_value = iter([(6, "Scanned source", "unity_catalog")])
    results = MagicMock()
    results.all.return_value = []
    session.execute.side_effect = [sources, results]
    session.scalar.return_value = 0

    response = client.get(
        "/data-products/available-assets?domain_id=10&search=bronze"
        "&include_sources=true&available_only=true&source_system_id=8&offset=10"
    )

    assert response.status_code == 200
    assert response.json()["sources"] == [
        {"id": 6, "name": "Scanned source", "source_type": "unity_catalog"}
    ]
    facet, page = [sql_of(call.args[0]) for call in session.execute.call_args_list]
    assert "asset.effective_data_domain_id END = 10" in facet
    assert "asset_type.code = 'table'" in facet
    assert "source_system.data_domain_id = 10" not in facet
    assert "bronze" not in facet and "OFFSET" not in facet
    assert "WHERE" in page and "AND asset.product_family_id IS NULL" in page
    assert "asset.source_system_id IN (8)" in page and "bronze" in page


@pytest.mark.parametrize(
    "query", ["limit=101", "offset=-1", "asset_type_id=0", "domain_id=0"]
)
def test_independent_creation_search_validates_filters(context, query) -> None:
    session, *_ = context
    response = client.get(f"/data-products/available-assets?{query}")
    assert response.status_code == 422
    session.scalars.assert_not_called()


@pytest.mark.parametrize(
    "kind",
    ["database", "schema", "collection", "column", "view", "file", "report", "field"],
)
def test_direct_product_link_rejects_non_selectable_types(context, kind):
    session, _user, product, _other, asset = context
    product.status = "build"
    asset.asset_type.code = kind
    session.scalar.return_value = 1
    response = client.post("/data-products/30/assets", json={"asset_id": asset.id})
    assert response.status_code == 422
    assert "Only table Assets" in response.json()["detail"]
    session.commit.assert_not_called()


def test_linked_asset_search_paginates_and_returns_asset_summary(context) -> None:
    session, _user, product, _other_product, asset = context
    session.scalar.return_value = 1
    session.scalars.return_value.all.return_value = [make_association(product, asset)]

    response = client.get(
        "/data-products/30/assets?search=customer&asset_type_id=4"
        "&status=active&offset=10&limit=5"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["asset"]["name"] == "dim_customer"
    sql = sql_of(session.scalars.call_args.args[0])
    assert 'marketplace_search_key(asset.name COLLATE "C")' in sql
    assert "asset.asset_type_id IN (4)" in sql
    assert "asset.status IN ('active')" in sql
    assert "LIMIT 5 OFFSET 10" in sql
    # Filtering and response loading must share one Asset join, keeping cached plans bounded.
    assert sql.count("JOIN asset ") == 1


def test_database_model_has_unique_product_asset_pair() -> None:
    constraints = DataProductAsset.__table__.constraints
    assert any(
        isinstance(constraint, UniqueConstraint)
        and constraint.name == "uq_data_product_asset_pair"
        and [column.name for column in constraint.columns]
        == ["data_product_id", "asset_id"]
        for constraint in constraints
    )


@pytest.mark.parametrize("source_domain", [20, None])
@pytest.mark.parametrize("already_linked", [False, True])
def test_admin_cannot_link_foreign_or_unassigned_asset(
    context, source_domain, already_linked
):
    # Direct API calls and repeat-link requests obey the same domain rule as the Asset picker.
    session, user, product, _other_product, asset = context
    user.role = "admin"
    session.scalars.return_value.__iter__.side_effect = lambda: iter(
        [SourceSystem(id=6, data_domain_id=source_domain)]
    )
    session.scalar.return_value = (
        make_association(product, asset) if already_linked else None
    )
    response = client.post("/data-products/30/assets", json={"asset_id": 5})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "ASSET_DOMAIN"
    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_admin_cannot_link_asset_without_source(context):
    # An unassigned Asset never acquires a Data Domain from the Product selected by the caller.
    session, user, _product, _other_product, asset = context
    user.role = "admin"
    asset.source_system_id = None
    response = client.post("/data-products/30/assets", json={"asset_id": 5})
    assert response.status_code == 422
    session.add.assert_not_called()
    session.commit.assert_not_called()
