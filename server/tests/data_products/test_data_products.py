from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.main import app
from app.users.model import User


@pytest.fixture(autouse=True)
def enabled_product_contributions(monkeypatch):
    # These unit tests use fake sessions to isolate existing Product rules; PostgreSQL contribution tests cover the new guard.
    monkeypatch.setattr(
        "app.data_products.contributions.require_contribution",
        lambda *args, **kwargs: None,
    )


client = TestClient(app)


@pytest.mark.parametrize("status", ["open", "completed"])
def test_ownership_task_ordering_supports_mysql(data_product_context, status):
    # Both task views must load on MySQL, including assignments without completion dates.
    _, _, session = data_product_context
    session.execute.return_value = []
    response = client.get(
        "/data-products/ownership-tasks/me", params={"status": status}
    )
    assert response.status_code == 200
    statement = session.execute.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "NULLS LAST" not in sql
    assert (
        "ORDER BY data_product_ownership_task.completed_at DESC, "
        "data_product_ownership_task.id DESC"
    ) in sql


last_updated = datetime.fromisoformat("2026-10-13T12:00:00")
edit_headers = {"If-Match": f'"{last_updated.isoformat()}"'}
payload = {
    "name": "Customer 360",
    "definition": "A unified view of customer data.",
    "type": "subject-oriented",
    "update_frequency": "daily",
    "data_product_owner_id": 1,
    "domain_id": 10,
    "certification_status": False,
    "icon": "database",
    "status": "build",
}


@pytest.fixture
def data_product_context() -> Generator[
    tuple[User, DataProduct, MagicMock], None, None
]:
    user = User(id=1, role="guest")
    product = DataProduct(
        id=30,
        family_id=30,
        data_format="structured",
        **payload,
        last_updated=last_updated,
        ownership_acknowledged=True,
    )
    domain = Domain(
        id=10, name="Customer", description="Customer data", functional_owner_id=1
    )
    session = MagicMock()
    records = {
        (DataProduct, 30): product,
        (Domain, 10): domain,
        (Domain, 11): Domain(
            id=11, name="Claims", description="Claims data", functional_owner_id=1
        ),
        (User, 1): user,
        (User, 2): User(id=2, role="guest"),
    }
    session.get.side_effect = lambda model, identifier, **kwargs: records.get(
        (model, identifier)
    )
    session.scalar.side_effect = lambda statement: (
        # These Products were created in the UI and have no imported ownership snapshot.
        None
        if "data_product_ownership_task" in str(statement)
        or "data_product_release" in str(statement)
        or "data_product_review" in str(statement)
        else 1
        if "user_domain_responsibility" in str(statement)
        and statement.compile().params.get("user_id_1") == 1
        and statement.compile().params.get("domain_id_1") in (10, 11)
        else None
        if "user_domain_responsibility" in str(statement)
        else 1
        if "data_product_asset" in str(statement)
        else 0
    )

    def refresh(record: DataProduct) -> None:
        if isinstance(record, DataProduct) and record.family_id is None:
            record.family_id = 31
        if record.id is None:
            record.id = 31
            record.last_updated = last_updated

    session.refresh.side_effect = refresh
    session.scalars.return_value.all.return_value = [product]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, product, session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/data-products/ui-creations"),
        ("GET", "/data-products"),
        ("GET", "/data-products/discovery"),
        ("GET", "/data-products/ownership-tasks/me"),
        ("POST", "/data-products/30/acknowledge-ownership"),
        (
            "GET",
            "/authorization/capabilities/domains?resource_type=data_product&domain_ids=1",
        ),
        ("GET", "/data-products/30"),
        ("PUT", "/data-products/30/ui-updates"),
        ("DELETE", "/data-products/30"),
    ],
)
def test_data_product_routes_require_login(method: str, path: str) -> None:
    assert client.request(method, path, json=payload).status_code == 401


@pytest.mark.parametrize("mine,owner_id", [("true", 1), ("false", None)])
def test_personal_discovery_uses_authenticated_owner(
    data_product_context,
    monkeypatch: pytest.MonkeyPatch,
    mine: str,
    owner_id: int | None,
) -> None:
    # Caller-supplied identities cannot change whose products the personal shortcut selects.
    discovery = MagicMock(
        return_value={
            "items": [],
            "total": 0,
            "catalogue_total": 0,
            "facets": {
                "domains": [],
                "statuses": {},
                "types": {},
                "certifications": {},
            },
            "quality_counts": {"green": 0, "amber": 0, "red": 0, "unknown": 0},
        }
    )
    monkeypatch.setattr("app.data_products.router.discover_data_products", discovery)
    response = client.get(
        "/data-products/discovery", params={"mine": mine, "owner_id": 999}
    )
    assert response.status_code == 200
    assert discovery.call_args.kwargs["owner_id"] == owner_id
    assert client.get("/data-products/discovery?mine=invalid").status_code == 422


def test_create_data_product_preserves_ids_and_boolean(data_product_context) -> None:
    user, _product, session = data_product_context
    user.role = "admin"
    response_payload = {**payload, "certification_status": True}

    response = client.post("/data-products/ui-creations", json=response_payload)

    assert response.status_code == 201
    assert response.json() == {
        "id": 31,
        "family_id": 31,
        "data_format": "structured",
        "family_public_id": None,
        "major_version": 1,
        "predecessor_id": None,
        "publication_method": "steward_ui",
        "current_published_version": None,
        "compatibility_status": "not_assessed",
        "compatibility_version": None,
        "compatibility_checked_at": None,
        "proposed_version": None,
        "creation_method_known": True,
        **response_payload,
        "ownership_acknowledged": True,
        "pending_data_product_owner_id": None,
        "pending_owner_acknowledged": False,
        "ownership_acknowledgement_motivation": None,
        "last_updated": last_updated.isoformat(),
    }
    created = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], DataProduct)
    )
    assert created.data_product_owner_id == 1
    assert created.domain_id == 10
    assert created.certification_status is True
    assert created.icon == "database"
    session.commit.assert_called_once()


def test_create_data_product_defaults_icon_for_existing_clients(
    data_product_context,
) -> None:
    response = client.post(
        "/data-products/ui-creations",
        json={key: value for key, value in payload.items() if key != "icon"},
    )

    assert response.status_code == 201
    assert response.json()["icon"] == "database"


def test_unassigned_guest_cannot_create_self_owned_data_product(
    data_product_context,
) -> None:
    _user, _product, session = data_product_context
    session.scalar.side_effect = lambda statement: (
        None if "user_domain_responsibility" in str(statement) else 0
    )

    response = client.post("/data-products/ui-creations", json=payload)

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_non_admin_cannot_create_certified_data_product(data_product_context) -> None:
    response = client.post(
        "/data-products/ui-creations",
        json={**payload, "certification_status": True},
    )

    assert response.status_code == 403


def test_data_product_timestamp_is_read_only(data_product_context) -> None:
    response = client.post(
        "/data-products/ui-creations",
        json={**payload, "last_updated": last_updated.isoformat()},
    )
    assert response.status_code == 422


def test_create_defaults_to_publication_and_requires_outputs(
    data_product_context,
) -> None:
    response = client.post(
        "/data-products/ui-creations",
        json={key: value for key, value in payload.items() if key != "status"},
    )
    assert response.status_code == 422
    assert "Link at least one data asset" in response.json()["detail"]


def test_update_preserves_status_when_omitted(data_product_context) -> None:
    response = client.put(
        "/data-products/30/ui-updates",
        headers=edit_headers,
        json={key: value for key, value in payload.items() if key != "status"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "build"


@pytest.mark.parametrize(
    "status", ["ideation", "design", "build", "contained", "retired"]
)
def test_all_lifecycle_statuses_round_trip(data_product_context, status: str) -> None:
    _user, product, _session = data_product_context
    response = client.post(
        "/data-products/ui-creations", json={**payload, "status": status}
    )
    # New products need a saved identity before Assets can be linked.
    assert response.status_code == (422 if status == "published" else 201)
    if status != "published":
        assert response.json()["status"] == status
    response = client.put(
        "/data-products/30/ui-updates",
        headers=edit_headers,
        json={**payload, "status": status},
    )
    assert response.status_code == 200
    assert product.status == status
    assert response.json()["status"] == status
    assert client.get("/data-products").json()[0]["status"] == status
    assert client.get("/data-products/30").json()["status"] == status


@pytest.mark.parametrize("status", ["active", "Published", "", None, 1])
@pytest.mark.parametrize(
    "method,path",
    [("POST", "/data-products/ui-creations"), ("PUT", "/data-products/30/ui-updates")],
)
def test_rejects_invalid_lifecycle_status(
    data_product_context, status: object, method: str, path: str
) -> None:
    _user, _product, session = data_product_context
    response = client.request(method, path, json={**payload, "status": status})
    assert response.status_code == 422
    session.commit.assert_not_called()


def test_list_data_products_paginates(data_product_context) -> None:
    _user, product, session = data_product_context

    response = client.get("/data-products?offset=2&limit=5")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": 30,
            "family_id": 30,
            "data_format": "structured",
            "family_public_id": None,
            "major_version": 1,
            "predecessor_id": None,
            "publication_method": "steward_ui",
            "current_published_version": None,
            "compatibility_status": "not_assessed",
            "compatibility_version": None,
            "compatibility_checked_at": None,
            "proposed_version": None,
            "creation_method_known": True,
            **payload,
            "ownership_acknowledged": True,
            "pending_data_product_owner_id": None,
            "pending_owner_acknowledged": False,
            "ownership_acknowledgement_motivation": None,
            "last_updated": last_updated.isoformat(),
        }
    ]
    statement = session.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "ORDER BY data_product.id" in sql
    assert "LIMIT 5 OFFSET 2" in sql
    assert product.id == 30


def test_update_data_product_preserves_boolean_and_relationship_ids(
    data_product_context,
) -> None:
    _user, product, session = data_product_context
    changes = {
        **payload,
        "name": "Customer 360 curated",
        "domain_id": 11,
        "certification_status": False,
        "icon": "chart",
    }

    response = client.put(
        "/data-products/30/ui-updates", headers=edit_headers, json=changes
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": 30,
        "family_id": 30,
        "data_format": "structured",
        "family_public_id": None,
        "major_version": 1,
        "predecessor_id": None,
        "publication_method": "steward_ui",
        "current_published_version": None,
        "compatibility_status": "not_assessed",
        "compatibility_version": None,
        "compatibility_checked_at": None,
        "proposed_version": None,
        "creation_method_known": True,
        **changes,
        "ownership_acknowledged": True,
        "pending_data_product_owner_id": None,
        "pending_owner_acknowledged": False,
        "ownership_acknowledgement_motivation": None,
        "last_updated": last_updated.isoformat(),
    }
    assert product.domain_id == 11
    assert product.certification_status is False
    assert product.data_product_owner_id == 1
    assert product.icon == "chart"
    session.commit.assert_called_once()


@pytest.mark.parametrize("field", ["data_product_owner_id", "domain_id"])
@pytest.mark.parametrize(
    "method,path",
    [("POST", "/data-products/ui-creations"), ("PUT", "/data-products/30/ui-updates")],
)
def test_rejects_nonexistent_data_product_references(
    data_product_context, field: str, method: str, path: str
) -> None:
    user, _product, session = data_product_context
    user.role = "admin"
    response = client.request(
        method, path, headers=edit_headers, json={**payload, field: 999}
    )
    assert response.status_code == 422
    session.commit.assert_not_called()


def test_non_owner_cannot_update_data_product(data_product_context) -> None:
    user, _product, session = data_product_context
    user.id = 2

    response = client.put(
        "/data-products/30/ui-updates", headers=edit_headers, json=payload
    )

    assert response.status_code == 403
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "x" * 256},
        {"definition": ""},
        {"type": "application-aligned"},
        {"update_frequency": "quarterly"},
        {"data_product_owner_id": 0},
        {"domain_id": -1},
        {"certification_status": "true"},
        {"unexpected": "value"},
    ],
)
def test_invalid_data_product_input(
    data_product_context, changes: dict[str, object]
) -> None:
    _user, _product, session = data_product_context
    response = client.post("/data-products/ui-creations", json={**payload, **changes})
    assert response.status_code == 422
    session.commit.assert_not_called()


def test_admin_can_delete_data_product(data_product_context) -> None:
    user, product, session = data_product_context
    user.role = "admin"

    response = client.delete("/data-products/30")

    assert response.status_code == 204
    assert response.content == b""
    session.delete.assert_called_once_with(product)
    session.commit.assert_called_once()


@pytest.mark.parametrize(
    "role", ["guest", "steward", "data_domain_owner", "lead_data_steward"]
)
@pytest.mark.parametrize("is_owner", [True, False])
def test_non_admin_cannot_delete_data_product(
    data_product_context, role: str, is_owner: bool
) -> None:
    user, _product, session = data_product_context
    user.role = role
    if not is_owner:
        user.id = 2

    response = client.delete("/data-products/30")

    assert response.status_code == 403
    session.delete.assert_not_called()
    session.commit.assert_not_called()


def test_delete_missing_data_product(data_product_context) -> None:
    user, _product, session = data_product_context
    user.role = "admin"

    assert client.delete("/data-products/999").status_code == 404
    session.delete.assert_not_called()
    session.commit.assert_not_called()


def test_delete_data_product_rolls_back_conflicts(data_product_context) -> None:
    user, _product, session = data_product_context
    user.role = "admin"
    session.commit.side_effect = IntegrityError("DELETE", {}, Exception("private"))

    response = client.delete("/data-products/30")

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Data product has dependent records and cannot be deleted"
    }
    session.rollback.assert_called_once()


def test_assignment_to_another_owner_requires_acknowledgment(data_product_context):
    # An assigner cannot accept another person's ownership during creation or transfer.
    user, product, _session = data_product_context
    user.role = "admin"
    response = client.post(
        "/data-products/ui-creations", json={**payload, "data_product_owner_id": 2}
    )
    assert response.status_code == 201
    assert response.json()["ownership_acknowledged"] is False
    response = client.put(
        "/data-products/30/ui-updates",
        headers=edit_headers,
        json={**payload, "data_product_owner_id": 2},
    )
    assert response.status_code == 200
    assert product.ownership_acknowledged is False
    acknowledge = "/data-products/30/acknowledge-ownership"
    motivation = {"motivation": "I maintain the source pipelines."}
    assert client.post(acknowledge, json=motivation).status_code == 403
    user.id = 2
    # The proposed owner must state a motivation before accepting.
    assert client.post(acknowledge).status_code == 422
    assert client.post(acknowledge, json={"motivation": " "}).status_code == 422
    assert product.ownership_acknowledged is False
    response = client.post(acknowledge, json=motivation)
    assert response.status_code == 200
    assert product.ownership_acknowledged is True
    assert product.ownership_acknowledgement_motivation == motivation["motivation"]
    assert (
        response.json()["ownership_acknowledgement_motivation"]
        == motivation["motivation"]
    )
    assert client.post(acknowledge, json=motivation).status_code == 409


def test_pending_assignment_survives_metadata_edits_and_self_transfer_needs_acceptance(
    data_product_context,
):
    # Editing metadata does not silently accept an assignment, even when the owner edits it.
    user, product, _session = data_product_context
    product.ownership_acknowledged = False
    assert (
        client.put(
            "/data-products/30/ui-updates", headers=edit_headers, json=payload
        ).status_code
        == 200
    )
    assert product.ownership_acknowledged is False
    user.role = "admin"
    product.data_product_owner_id = 2
    assert (
        client.put(
            "/data-products/30/ui-updates", headers=edit_headers, json=payload
        ).status_code
        == 200
    )
    assert product.ownership_acknowledged is False


def test_acknowledgment_cannot_be_written_as_product_metadata(data_product_context):
    # Acceptance has its own owner-only endpoint and cannot be forged by an editor.
    assert (
        client.post(
            "/data-products/ui-creations",
            json={**payload, "ownership_acknowledged": True},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/data-products/30/ui-updates",
            json={**payload, "ownership_acknowledged": True},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/data-products/999/acknowledge-ownership",
            json={"motivation": "I own it."},
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "linked,acknowledged", [(False, False), (False, True), (True, False), (True, True)]
)
def test_publication_requires_assets_and_owner_acceptance(
    data_product_context, linked, acknowledged
):
    # Report each missing prerequisite and preserve all metadata when publication is blocked.
    _user, product, session = data_product_context
    product.ownership_acknowledged = acknowledged
    original_scalar = session.scalar.side_effect
    session.scalar.side_effect = lambda statement: (
        (7 if linked else None)
        if "data_product_asset" in str(statement)
        else original_scalar(statement)
    )
    response = client.put(
        "/data-products/30/ui-updates",
        headers=edit_headers,
        json={**payload, "status": "published", "name": "Published name"},
    )
    # Mocked links lack real Qualified Names/schema; prerequisites alone cannot publish.
    assert response.status_code == 422
    if linked and acknowledged:
        assert product.current_published_version is None
        session.commit.assert_not_called()
    else:
        message = response.json()["detail"]
        assert ("Link at least one data asset" in message) is (not linked)
        assert ("acknowledge ownership through My tasks" in message) is (
            not acknowledged
        )
        assert product.name == payload["name"]
        assert product.status == "build"
        session.commit.assert_not_called()


def test_publication_checks_proposed_owner(data_product_context):
    # A replacement owner cannot inherit the previous owner's acceptance.
    user, product, session = data_product_context
    user.role = "admin"
    response = client.put(
        "/data-products/30/ui-updates",
        headers=edit_headers,
        json={**payload, "status": "published", "data_product_owner_id": 2},
    )
    assert response.status_code == 422
    assert "acknowledge ownership" in response.json()["detail"]
    assert product.data_product_owner_id == 1
    session.commit.assert_not_called()


def test_create_published_reports_missing_requirements(data_product_context):
    # Initial creation must not bypass the asset and ownership requirements.
    user, _product, session = data_product_context
    user.role = "admin"
    response = client.post(
        "/data-products/ui-creations",
        json={**payload, "status": "published", "data_product_owner_id": 2},
    )
    assert response.status_code == 422
    assert "Link at least one data asset" in response.json()["detail"]
    assert "acknowledge ownership" in response.json()["detail"]
    session.add.assert_not_called()
    session.commit.assert_not_called()
