from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.assets.model import Asset, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User

client = TestClient(app)
timestamp = datetime.fromisoformat("2026-10-14T12:00:00")


def make_system(**overrides) -> SourceSystem:
    values = {
        "id": 3,
        "code": "databricks_prod",
        "name": "Databricks Production",
        "source_type": "databricks_unity_catalog",
        "description": None,
        "environment": "production",
        "external_url": None,
        "is_active": True,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    return SourceSystem(**{**values, **overrides})


def make_asset(**overrides) -> Asset:
    values = {
        "id": 5,
        "asset_type_id": 1,
        "name": "customer",
        "display_name": None,
        "description": None,
        "status": "active",
        "origin": "discovered",
        "source_system_id": 3,
        "external_id": "abc",
        "external_qualified_name": "main.customer.customer",
        "external_url": None,
        "metadata_json": None,
        "created_at": timestamp,
        "updated_at": timestamp,
        "first_discovered_at": timestamp,
        "last_seen_at": timestamp,
        "metadata_updated_at": None,
    }
    return Asset(**{**values, **overrides})


def sql_of(statement) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


@pytest.fixture
def context() -> Generator[tuple[MagicMock, list[User]], None, None]:
    session = MagicMock()
    system = make_system()
    asset = make_asset()
    asset_type = AssetType(
        id=1,
        code="table",
        name="Table",
        is_active=True,
        is_system_default=False,
        sort_order=0,
        created_at=timestamp,
        updated_at=timestamp,
    )
    records = {
        (SourceSystem, 3): system,
        (Asset, 5): asset,
        (AssetType, 1): asset_type,
        (User, 7): User(id=7, role="guest"),
    }

    def get_record(
        model,
        identifier,
        *,
        with_for_update=None,
        populate_existing=False,
        execution_options=None,
    ):
        # The fixture returns the same record for ordinary, locked and visibility-scoped reads.
        return records.get((model, identifier))

    def scalar(statement):
        # Entity locks and Asset source pre-reads are not count or uniqueness-query results.
        expression = statement.column_descriptions[0]["expr"]
        if expression is SourceSystem:
            return records.get((SourceSystem, statement.whereclause.right.value))
        if expression is Asset.source_system_id:
            retained = records.get((Asset, statement.whereclause.right.value))
            return retained.source_system_id if retained is not None else None
        return session.scalar.return_value

    def scalars(statement):
        # Source-first Asset mutation locks return retained sources in the requested stable order.
        if statement.column_descriptions[0]["expr"] is SourceSystem:
            identifiers = statement.whereclause.right.value
            rows = [
                records[SourceSystem, identifier]
                for identifier in sorted(identifiers)
                if (SourceSystem, identifier) in records
            ]
            result = MagicMock()
            result.__iter__.return_value = iter(rows)
            result.all.return_value = rows
            return result
        return session.scalars.return_value

    session.get.side_effect = get_record
    session.scalar.side_effect = scalar
    session.scalar.return_value = None

    def refresh(record) -> None:
        if record.id is None:
            record.id = 11

    session.refresh.side_effect = refresh
    session.execute.return_value = MagicMock(all=lambda: [(system, 12)])
    session.scalars.side_effect = scalars
    session.scalars.return_value = MagicMock(all=list)
    user = [User(id=1, role="admin")]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user[0]
    try:
        yield session, user
    finally:
        app.dependency_overrides.clear()


def test_requires_authentication() -> None:
    assert client.get("/source-systems").status_code == 401
    assert client.get("/source-systems/3").status_code == 401


def test_list_returns_asset_counts_from_one_grouped_query(context) -> None:
    session, _ = context
    session.scalar.return_value = 1
    response = client.get(
        "/source-systems?search=data&source_types=sql_server&environments=production"
        "&active=true&limit=10&offset=5"
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["asset_count"] == 12
    assert session.execute.call_count == 1
    sql = sql_of(session.execute.call_args.args[0])
    assert "GROUP BY asset.source_system_id" in sql
    assert "source_system.source_type IN ('sql_server')" in sql
    assert "source_system.environment IN ('production')" in sql
    assert "source_system.is_active IS true" in sql
    assert "LIMIT 10 OFFSET 5" in sql
    assert "LIKE" in sql


def test_read_missing_source_system_is_404(context) -> None:
    assert client.get("/source-systems/99").status_code == 404


@pytest.mark.parametrize(
    ("key", "expression"),
    [
        ("name", "source_system.name"),
        ("source_type", "source_system.source_type"),
        ("environment", "source_system.environment"),
        ("asset_count", "coalesce(anon_1.asset_count, 0)"),
        ("is_active", "source_system.is_active"),
        ("updated_at", "source_system.updated_at"),
    ],
)
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_list_sorts_before_pagination(context, key, expression, direction) -> None:
    session, _ = context
    response = client.get(
        f"/source-systems?sort_by={key}&sort_direction={direction}&limit=12&offset=12"
    )
    assert response.status_code == 200, response.text
    sql = sql_of(session.execute.call_args.args[0])
    assert f"ORDER BY {expression} {direction.upper()}, source_system.id" in sql
    assert "LIMIT 12 OFFSET 12" in sql
    assert session.execute.call_count == 1


def test_list_rejects_invalid_sorting(context) -> None:
    session, _ = context
    assert client.get("/source-systems?sort_by=invalid").status_code == 422
    assert client.get("/source-systems?sort_direction=invalid").status_code == 422
    session.execute.assert_not_called()


def test_create_source_system_is_admin_only_and_has_no_credential_fields(
    context,
) -> None:
    session, user = context
    body = {"code": "oracle_hr", "name": "Oracle HR", "source_type": "oracle"}
    assert client.post("/source-systems", json=body).status_code == 201
    assert session.add.call_args.args[0].code == "oracle_hr"
    for secret in ("password", "token", "client_secret", "connection_string"):
        assert (
            client.post("/source-systems", json={**body, secret: "x"}).status_code
            == 422
        )
    for role in ("steward", "guest"):
        user[0] = User(id=2, role=role)
        assert client.post("/source-systems", json=body).status_code == 403
        assert client.patch("/source-systems/3", json={"name": "x"}).status_code == 403
        assert client.delete("/source-systems/3").status_code == 403
        assert client.get("/source-systems").status_code == 200


def test_create_rejects_duplicates_and_bad_input(context) -> None:
    session, _ = context
    body = {"code": "oracle_hr", "name": "Oracle HR", "source_type": "oracle"}
    session.scalar.return_value = 1
    assert client.post("/source-systems", json=body).status_code == 409
    session.scalar.return_value = None
    for bad in (
        {**body, "code": "Not Valid"},
        {**body, "source_type": ""},
        {**body, "external_url": "javascript:alert(1)"},
        {**body, "external_url": "ftp://host"},
    ):
        assert client.post("/source-systems", json=bad).status_code == 422
    ok = {**body, "external_url": "https://example.com/ws"}
    assert client.post("/source-systems", json=ok).status_code == 201


def test_update_is_partial_and_freezes_identity_when_assets_exist(context) -> None:
    session, _ = context
    session.scalar.return_value = 4
    assert client.patch("/source-systems/3", json={"code": "new"}).status_code == 409
    assert (
        client.patch("/source-systems/3", json={"source_type": "api"}).status_code
        == 409
    )
    assert client.patch("/source-systems/3", json={"name": None}).status_code == 422
    response = client.patch(
        "/source-systems/3", json={"environment": None, "description": "d"}
    )
    assert response.status_code == 200, response.text
    assert session.get(SourceSystem, 3).environment is None


@pytest.mark.parametrize("owner_id", [None, 7])
def test_application_owner_is_optional_and_accepts_any_existing_user(
    context, owner_id
) -> None:
    response = client.post(
        "/source-systems",
        json={
            "code": "owned",
            "name": "Owned application",
            "source_type": "api",
            "application_owner_id": owner_id,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["application_owner_id"] == owner_id


def test_application_owner_updates_preserve_replace_and_clear(context) -> None:
    session, _ = context
    system = session.get(SourceSystem, 3)
    system.application_owner_id = 7
    response = client.patch("/source-systems/3", json={"description": "Updated"})
    assert response.status_code == 200, response.text
    assert response.json()["application_owner_id"] == 7
    response = client.patch("/source-systems/3", json={"application_owner_id": None})
    assert response.status_code == 200, response.text
    assert response.json()["application_owner_id"] is None
    response = client.patch("/source-systems/3", json={"application_owner_id": 7})
    assert response.status_code == 200, response.text
    assert response.json()["application_owner_id"] == 7
    assert client.get("/source-systems").json()["items"][0]["application_owner_id"] == 7


@pytest.mark.parametrize("owner_id", [999, 0, -1, 1.5, True, "7"])
def test_application_owner_rejects_unknown_users_and_invalid_ids(
    context, owner_id
) -> None:
    session, _ = context
    body = {"code": "owned", "name": "Owned application", "source_type": "api"}
    response = client.post(
        "/source-systems", json={**body, "application_owner_id": owner_id}
    )
    assert response.status_code == 422, response.text
    response = client.patch(
        "/source-systems/3", json={"application_owner_id": owner_id}
    )
    assert response.status_code == 422, response.text
    session.commit.assert_not_called()
    assert session.get(SourceSystem, 3).application_owner_id is None


def test_deactivate_keeps_assets(context) -> None:
    session, _ = context
    response = client.delete("/source-systems/3")
    assert response.status_code == 200
    assert session.get(SourceSystem, 3).is_active is False
    assert session.delete.call_count == 0
    sql_statements = [sql_of(c.args[0]) for c in session.execute.call_args_list]
    assert not any("DELETE" in sql for sql in sql_statements)


def test_assets_can_only_reference_existing_active_source_systems(context) -> None:
    session, _ = context
    body = {"asset_type_id": 1, "name": "x", "source_system_id": 3}
    assert client.post("/assets", json=body).status_code == 201
    session.get.assert_any_call(
        SourceSystem, 3, with_for_update={"of": SourceSystem}, populate_existing=True
    )
    assert (
        client.post("/assets", json={**body, "source_system_id": 99}).status_code == 422
    )
    session.get(SourceSystem, 3).is_active = False
    assert client.post("/assets", json=body).status_code == 422
    assert (
        client.post("/assets", json={"asset_type_id": 1, "name": "x"}).status_code
        == 201
    )


def test_manual_assets_cannot_claim_discovery_or_missing(context) -> None:
    session, _ = context
    body = {"asset_type_id": 1, "name": "x"}
    assert (
        client.post("/assets", json={**body, "origin": "discovered"}).status_code == 422
    )
    assert client.post("/assets", json={**body, "status": "missing"}).status_code == 422
    assert client.patch("/assets/5", json={"status": "missing"}).status_code == 422
    assert client.post("/assets", json=body).status_code == 201
    assert session.add.call_args_list[-1].args[0].origin == "manual"


def test_discovered_asset_identity_is_owned_by_the_source(context, monkeypatch) -> None:
    # This unit fixture has no persistent Session; database history capture has separate integration coverage.
    capture = MagicMock()
    monkeypatch.setattr("app.assets.service.stage_existing", capture)
    session, _ = context
    assert client.patch("/assets/5", json={"external_id": "other"}).status_code == 409
    assert client.patch("/assets/5", json={"source_system_id": None}).status_code == 409
    assert (
        client.patch("/assets/5", json={"external_qualified_name": "x.y"}).status_code
        == 409
    )
    same = client.patch("/assets/5", json={"external_id": "abc", "name": "renamed"})
    assert same.status_code == 200, same.text
    session.get.assert_any_call(
        Asset, 5, with_for_update={"of": Asset}, populate_existing=True
    )
    capture.assert_called_once_with(session, session.get(Asset, 5))


def test_asset_filters_by_origin_and_source_system(context) -> None:
    session, _ = context
    session.scalar.return_value = 0
    response = client.get(
        "/assets?origins=discovered&source_system_ids=3&statuses=missing"
    )
    assert response.status_code == 200, response.text
    sql = sql_of(session.scalars.call_args.args[0])
    assert "asset.origin IN ('discovered')" in sql
    assert "asset.source_system_id IN (3)" in sql
    assert "asset.status IN ('missing')" in sql
    assert client.get("/assets?origins=bogus").status_code == 422


def test_asset_external_url_must_be_a_web_url(context) -> None:
    body = {"asset_type_id": 1, "name": "x"}
    for url in ("javascript:alert(1)", "data:text/html,x"):
        assert (
            client.post("/assets", json={**body, "external_url": url}).status_code
            == 422
        )
    ok = client.post("/assets", json={**body, "external_url": "https://a.example/x"})
    assert ok.status_code == 201


def test_asset_detail_exposes_provenance(context, monkeypatch) -> None:
    # Provenance uses this lightweight route fixture; recursive hierarchy has its own PostgreSQL contracts.
    monkeypatch.setattr("app.assets.relationship_service.read_hierarchy", lambda *_: [])
    session, _ = context
    asset = session.get(Asset, 5)
    asset.asset_type = session.get(AssetType, 1)
    asset.source_system = session.get(SourceSystem, 3)
    response = client.get("/assets/5")
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["origin"] == "discovered"
    assert detail["asset_type"]["code"] == "table"
    assert detail["source_system"] == {
        "id": 3,
        "code": "databricks_prod",
        "name": "Databricks Production",
        "source_type": "databricks_unity_catalog",
        "environment": "production",
        "is_active": True,
    }
    assert detail["external_qualified_name"] == "main.customer.customer"
    assert detail["last_seen_at"] is not None
    assert detail["first_discovered_at"] is not None


def test_permanent_delete_contract_and_administrator_boundary(
    context, monkeypatch
) -> None:
    # The explicit destructive endpoint keeps the existing deactivation contract separate.
    from app.source_systems import deletion_service

    session, users = context
    operation = MagicMock()
    monkeypatch.setattr(deletion_service, "delete_source_system", operation)
    response = client.delete("/source-systems/3/permanent")
    assert response.status_code == 204
    assert response.content == b""
    operation.assert_called_once_with(3, session, users[0], retain_assets=False)
