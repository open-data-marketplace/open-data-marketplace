from collections.abc import Generator
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app

client = TestClient(app)


@pytest.fixture
def user_details_context() -> Generator[tuple[SimpleNamespace, MagicMock], None, None]:
    user = SimpleNamespace(
        id=1,
        username="alice",
        firstname="Alice",
        lastname="Example",
        email="alice@example.test",
        role="guest",
        is_disabled=False,
        last_login_at=None,
        updated_at=datetime(2026, 10, 19, tzinfo=UTC),
    )
    session = MagicMock()
    session.get.return_value = user
    session.scalar.side_effect = [user, 0, 0, 0, 0, 0, 0]
    execute_results = [MagicMock() for _ in range(6)]
    for result in execute_results:
        result.all.return_value = []
    source_system_result = MagicMock()
    source_system_result.scalars.return_value.all.return_value = []
    session.execute_results = [*execute_results, source_system_result]
    session.execute.side_effect = session.execute_results
    app.dependency_overrides[get_db] = lambda: session
    # Profile behavior is exercised as a signed-in directory reader.
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, session
    finally:
        app.dependency_overrides.clear()


def test_user_owned_entities_returns_user_filtered_page(user_details_context) -> None:
    _user, session = user_details_context
    session.scalar.side_effect = None
    session.scalar.return_value = 9
    session.execute.side_effect = None
    session.execute.return_value.all.return_value = [
        (
            17,
            "Customer Profile",
            "subject-oriented",
            "published",
            "Customer",
            datetime(2026, 10, 18, tzinfo=UTC),
        )
    ]

    response = client.get(
        "/users/1/owned-entities?collection=data-products&offset=10&limit=2"
    )

    assert response.status_code == 200
    assert response.json() == {
        "collection": "data-products",
        "items": [
            {
                "id": 17,
                "name": "Customer Profile",
                "category": "subject-oriented",
                "status": "published",
                "context": "Customer",
                "updated_at": "2026-10-18T00:00:00Z",
                "archived": None,
            }
        ],
        "total": 9,
        "offset": 10,
        "limit": 2,
    }
    statement = session.execute.call_args.args[0]
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "data_product.data_product_owner_id = 1" in sql
    assert "LIMIT 2 OFFSET 10" in sql


def test_user_owned_entities_returns_not_found_for_unknown_user(
    user_details_context,
) -> None:
    _user, session = user_details_context
    session.get.return_value = None

    response = client.get(
        "/users/77/owned-entities?collection=data-products&offset=0&limit=25"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "User not found"}


def test_user_details_returns_empty_sections_without_private_fields(
    user_details_context,
) -> None:
    _user, session = user_details_context
    response = client.get("/users/1")

    assert response.status_code == 200
    result = response.json()
    assert result["user"] == {
        "id": 1,
        "username": "alice",
        "display_name": "Alice Example",
        "firstname": "Alice",
        "lastname": "Example",
        "email": "alice@example.test",
        "role": "guest",
        "is_disabled": False,
        "last_login_at": None,
        "updated_at": "2026-10-19T00:00:00Z",
    }
    assert result["roles_and_responsibilities"] == {"items": [], "total": 0}
    for section in (
        "data_products",
        "use_cases",
        "data_assets",
        "glossaries",
        "business_terms",
        "source_systems",
    ):
        assert result[section] == {"items": [], "total": 0}
    assert "password" not in response.text
    assert session.scalar.call_count == 7
    assert session.execute.call_count == 7


def test_user_details_exposes_status_and_last_successful_login(
    user_details_context,
) -> None:
    user, _session = user_details_context
    user.is_disabled = True
    user.last_login_at = datetime(2026, 10, 18, 8, 30, tzinfo=UTC)

    response = client.get("/users/1")

    assert response.status_code == 200
    assert response.json()["user"]["is_disabled"] is True
    assert response.json()["user"]["last_login_at"] == "2026-10-18T08:30:00Z"


def test_user_details_preserves_roles_and_counts_beyond_preview_limit(
    user_details_context,
) -> None:
    _user, session = user_details_context
    session.execute_results[0].all.return_value = [
        (SimpleNamespace(id=11, role="steward"), 5, "Customer")
    ]
    session.scalar.side_effect = [
        _user,
        0,
        0,
        0,
        0,
        0,
        0,
    ]

    response = client.get("/users/1?preview_limit=1")

    assert response.status_code == 200
    assignments = response.json()["roles_and_responsibilities"]
    assert assignments == {
        "items": [
            {
                "id": 11,
                "role": "steward",
                "role_label": "Steward",
                "description": "Responsible for data stewardship within the domain.",
                "domain": {"id": 5, "name": "Customer"},
            },
        ],
        "total": 1,
    }


def test_user_details_uses_owner_relationship_and_keeps_full_total(
    user_details_context,
) -> None:
    user, session = user_details_context
    product = SimpleNamespace(
        id=14,
        name="Customer Profile",
        type="subject-oriented",
        status="ideation",
        last_updated=datetime(2026, 10, 18, tzinfo=UTC),
    )
    session.scalar.side_effect = [user, 7, 0, 0, 0, 0, 0]
    session.execute_results[1].all.return_value = [(product, 5, "Customer")]

    response = client.get("/users/1?preview_limit=1")

    assert response.status_code == 200
    collection = response.json()["data_products"]
    assert collection["total"] == 7
    assert collection["items"] == [
        {
            "id": 14,
            "name": "Customer Profile",
            "domain": {"id": 5, "name": "Customer"},
            "type": "subject-oriented",
            "status": "ideation",
            "last_updated": "2026-10-18T00:00:00Z",
        }
    ]
    count_statement = session.scalar.call_args_list[1].args[0]
    query_statement = session.execute.call_args_list[1].args[0]
    assert "data_product.data_product_owner_id = 1" in str(
        count_statement.compile(compile_kwargs={"literal_binds": True})
    )
    assert "LIMIT 1" in str(
        query_statement.compile(compile_kwargs={"literal_binds": True})
    )


def test_user_detail_collection_queries_use_each_authoritative_owner_field(
    user_details_context,
) -> None:
    _user, session = user_details_context

    response = client.get("/users/1")

    assert response.status_code == 200
    count_statements = [call.args[0] for call in session.scalar.call_args_list[1:]]
    preview_statements = [call.args[0] for call in session.execute.call_args_list[1:]]
    owner_columns = (
        "data_product.data_product_owner_id = 1",
        "use_case.use_case_owner_id = 1",
        "asset.data_owner_id = 1",
        "glossary.glossary_owner_id = 1",
        # Business Term references inherit their owner from the canonical concept.
        str(
            select(BusinessTerm.id)
            .where(BusinessTerm.business_term_owner_id == 1)
            .compile(compile_kwargs={"literal_binds": True})
        ).split("\nWHERE ", 1)[1],
        "source_system.application_owner_id = 1",
    )
    for statement, owner_column in zip(
        count_statements + preview_statements,
        (*owner_columns, *owner_columns),
        strict=True,
    ):
        sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
        assert owner_column in sql


def test_user_asset_and_term_previews_keep_linkage_and_archive_state(
    user_details_context,
) -> None:
    user, session = user_details_context
    asset = SimpleNamespace(
        id=31,
        name="Customer table",
        display_name="Customer",
        asset_type_id=4,
        status="active",
        updated_at=datetime(2026, 10, 17, tzinfo=UTC),
    )
    term = SimpleNamespace(
        id=41,
        name="Customer identifier",
        status="published",
        archived=True,
        updated_at=datetime(2026, 10, 16, tzinfo=UTC),
    )
    session.scalar.side_effect = [user, 0, 0, 1, 0, 1, 0]
    session.execute_results[3].all.return_value = [
        (asset, "Table", 14, "Customer Profile", 5, "Customer", None, None)
    ]
    session.execute_results[5].all.return_value = [
        (term, 9, "Customer terms", 5, "Customer")
    ]

    response = client.get("/users/1")

    assert response.status_code == 200
    result = response.json()
    assert result["data_assets"] == {
        "items": [
            {
                "id": 31,
                "name": "Customer table",
                "display_name": "Customer",
                "asset_type_id": 4,
                "asset_type_name": "Table",
                "domain": {"id": 5, "name": "Customer"},
                "data_product_id": 14,
                "data_product_name": "Customer Profile",
                "source_system_id": None,
                "source_system_name": None,
                "status": "active",
                "updated_at": "2026-10-17T00:00:00Z",
            }
        ],
        "total": 1,
    }
    assert result["business_terms"] == {
        "items": [
            {
                "id": 41,
                "name": "Customer identifier",
                "status": "published",
                "archived": True,
                "glossary_id": 9,
                "glossary_name": "Customer terms",
                "domain": {"id": 5, "name": "Customer"},
                "updated_at": "2026-10-16T00:00:00Z",
            }
        ],
        "total": 1,
    }


def test_user_details_returns_not_found_without_loading_collections(
    user_details_context,
) -> None:
    _user, session = user_details_context
    session.scalar.side_effect = [None]

    response = client.get("/users/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"
    session.execute.assert_not_called()


def test_user_details_preview_limit_is_bounded(user_details_context) -> None:
    response = client.get("/users/1?preview_limit=21")

    assert response.status_code == 422


def test_user_details_openapi_documents_preview_and_not_found_contract() -> None:
    operation = client.get("/openapi.json").json()["paths"]["/users/{user_id}"]["get"]

    assert operation["responses"]["404"]["description"] == "User not found"
    preview_limit = next(
        parameter
        for parameter in operation["parameters"]
        if parameter["name"] == "preview_limit"
    )
    assert "totals remain complete" in preview_limit["description"]
    assert preview_limit["schema"]["maximum"] == 20
