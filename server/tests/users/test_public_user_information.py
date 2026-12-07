"""Public contacts never require sign-in or disclose protected Asset context."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.assets.model import Asset, AssetType
from app.authorization import experience_access
from app.core.database.session import get_db
from app.data_products.model import DataProduct
from app.main import app
from app.users.model import User


@pytest.fixture
def public_directory(monkeypatch):
    # Exercise anonymous HTTP reads without changing development catalogue records.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    # Contact fixtures isolate ownership queries; application availability uses its enabled default.
    monkeypatch.setattr(experience_access, "application_scope", lambda _db: None)
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("firstname", "lastname", "expected"),
    [("Alex", "Owner", "Alex Owner"), ("", "", "alex.owner")],
)
def test_public_products_display_and_search_owner_names(
    public_directory, firstname, lastname, expected, monkeypatch
):
    # Owner contacts and name search share the signed-in contract, not a sign-in placeholder.
    client, db = public_directory
    from app.data_products import discovery
    from app.data_quality import service as quality_service

    # Bulk governance projections have their own MySQL coverage; isolate this public contact contract.
    monkeypatch.setattr(discovery, "row_metadata", lambda *_args: {1: {}})
    monkeypatch.setattr(
        discovery, "effective_codes", lambda *_args: {1: "UNCLASSIFIED"}
    )

    monkeypatch.setattr(
        quality_service,
        "read_product_assessments",
        lambda *_args: {
            1: quality_service._product_assessment_projection(1, [], {}, {})
        },
    )
    product = DataProduct(
        id=1,
        family_id=1,
        name="Customer",
        definition="Customer data",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=7,
        domain_id=1,
        certification_status=False,
        icon="database",
        status="published",
        ownership_acknowledged=True,
        last_updated=datetime(2026, 10, 19),
    )
    db.scalar.return_value = 1
    db.execute.side_effect = [
        MagicMock(
            all=lambda: [(product, "Customer", "alex.owner", firstname, lastname)]
        ),
        [(1, "Customer", 1)],
        [("published", 1)],
        [("subject-oriented", 1)],
        [(False, 1)],
    ]

    response = client.get("/api/public/data-products/discovery?search=Alex")

    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["owner_name"] == expected
    statement = db.execute.call_args_list[0].args[0]
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "users.username" in sql.split("WHERE")[1]
    assert "users.firstname" in sql.split("WHERE")[1]
    assert "password" not in response.text


@pytest.mark.parametrize("source_public", [True, False])
def test_public_asset_contacts_preserve_inheritance_without_leaking_private_sources(
    public_directory, source_public
):
    # A public owner remains visible even when the assigning ancestor is not public.
    client, db = public_directory
    since = datetime(2026, 10, 19)
    child = Asset(
        id=5,
        asset_type_id=1,
        name="Customer",
        status="active",
        origin="manual",
        created_at=since,
        updated_at=since,
    )
    parent = Asset(
        id=2,
        name="Parent" if source_public else "PRIVATE_PARENT",
        data_owner_id=7,
        data_owner_since=since,
    )
    owner = User(id=7, username="alex.owner", firstname="Alex", lastname="Owner")
    asset_type = AssetType(id=1, code="table", name="Table")
    # Public hierarchy and contact projections share the persisted Asset's physical type.
    child.asset_type = asset_type
    db.get.side_effect = lambda model, identity, **_options: {
        (Asset, 5): child,
        (AssetType, 1): asset_type,
        (User, 7): owner,
    }.get((model, identity))
    db.scalar.side_effect = [5, 5, None]
    db.scalars.side_effect = [
        MagicMock(all=lambda: []),
        MagicMock(all=lambda: [parent]),
        MagicMock(all=lambda: [2] if source_public else []),
        # Contact-only fixtures have no attribute definitions or observed attribute values.
        MagicMock(all=lambda: []),
        MagicMock(all=lambda: []),
    ]

    response = client.get("/api/public/assets/5")

    assert response.status_code == 200, response.text
    effective = response.json()["ownership"]["effective"]
    assert effective["owner"]["id"] == 7
    assert effective["owner"]["firstname"] == "Alex"
    assert effective["asset_id"] == (2 if source_public else None)
    assert effective["asset_name"] == ("Parent" if source_public else None)
    assert "PRIVATE_PARENT" not in response.text
    assert "password" not in response.text


@pytest.mark.parametrize("kind", ["direct", "conflict", "unassigned"])
def test_public_asset_direct_conflicting_and_unassigned_owners(public_directory, kind):
    # Public readers see actual ownership states, not authentication prompts or false empty states.
    client, db = public_directory
    since = datetime(2026, 10, 19)
    child = Asset(
        id=5,
        asset_type_id=1,
        name="Customer",
        status="active",
        origin="manual",
        created_at=since,
        updated_at=since,
        data_owner_id=7 if kind == "direct" else None,
        data_owner_since=since if kind == "direct" else None,
    )
    parents = (
        [
            Asset(id=2, name="PUBLIC_PARENT", data_owner_id=7, data_owner_since=since),
            Asset(id=3, name="PRIVATE_PARENT", data_owner_id=8, data_owner_since=since),
        ]
        if kind == "conflict"
        else []
    )
    # The real ORM supplies this relationship when the public detail builds its hierarchy.
    child.asset_type = AssetType(id=1, code="table", name="Table")
    db.get.side_effect = lambda model, identity, **_options: (
        child
        if model is Asset
        else AssetType(id=1, code="table", name="Table")
        if model is AssetType
        else User(
            id=identity, username=f"user-{identity}", firstname="Alex", lastname="Owner"
        )
    )
    db.scalar.side_effect = [5, 5, None]
    levels = [] if kind == "direct" else [MagicMock(all=lambda: parents)]
    db.scalars.side_effect = [
        MagicMock(all=lambda: []),
        *levels,
        *([MagicMock(all=lambda: [5, 2])] if kind != "unassigned" else []),
        # Attribute reads follow ownership visibility and return an empty metadata projection.
        MagicMock(all=lambda: []),
        MagicMock(all=lambda: []),
    ]

    response = client.get("/api/public/assets/5")

    assert response.status_code == 200, response.text
    ownership = response.json()["ownership"]
    if kind == "direct":
        assert ownership["effective"]["owner"]["id"] == 7
        assert ownership["effective"]["asset_id"] == 5
    elif kind == "conflict":
        assert ownership["effective"] is None
        assert [item["owner"]["id"] for item in ownership["conflicts"]] == [7, 8]
        assert [item["asset_id"] for item in ownership["conflicts"]] == [2, None]
    else:
        assert ownership == {"effective": None, "conflicts": []}
    assert "PRIVATE_PARENT" not in response.text


def test_public_profiles_contacts_and_owned_collections_need_no_session(
    public_directory,
):
    # Every public contact link opens a usable profile without exposing account secrets.
    client, db = public_directory
    user = User(
        id=7,
        username="alex.owner",
        firstname="Alex",
        lastname="Owner",
        email="alex@example.test",
        role="guest",
        updated_at=datetime(2026, 10, 19),
        password="not-for-disclosure",
    )
    db.execute.return_value.mappings.return_value = [
        {
            "id": user.id,
            "username": user.username,
            "firstname": user.firstname,
            "lastname": user.lastname,
            "email": user.email,
            "role": user.role,
            "is_disabled": False,
        }
    ]
    response = client.get("/api/public/users/identities?ids=7")
    assert response.status_code == 200, response.text
    assert set(response.json()[0]) == {"id", "username", "firstname", "lastname"}
    assert "not-for-disclosure" not in response.text

    db.scalar.side_effect = [user, 0, 0, 0, 0, 0, 0]
    db.execute.return_value.all.return_value = []
    db.execute.return_value.scalars.return_value.all.return_value = []
    response = client.get("/api/public/users/7")
    assert response.status_code == 200, response.text
    profile = response.json()["user"]
    assert profile["display_name"] == "Alex Owner"
    assert all(
        profile[field] is None
        for field in ("email", "role", "is_disabled", "last_login_at", "updated_at")
    )
    assert "password" not in response.text

    db.get.return_value = user
    db.scalar.side_effect = None
    db.scalar.return_value = 0
    response = client.get("/api/public/users/7/owned-entities?collection=data-products")
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
