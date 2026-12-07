from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase
from app.users.model import User

client = TestClient(app)

timestamp = datetime.fromisoformat("2026-10-13T12:00:00")


@pytest.fixture
def use_case_context() -> Generator[tuple[UseCase, MagicMock], None, None]:
    user = User(
        id=1,
        username="alice",
        firstname="Alice",
        lastname="Example",
        email="alice@example.test",
        role="guest",
    )
    domain = Domain(
        id=2,
        name="Customer",
        description="Customer domain",
        functional_owner_id=1,
        icon="database",
    )
    use_case = UseCase(
        id=10,
        name="Customer insights",
        description="Understand customer needs.",
        business_objective="Improve retention.",
        type="offensive",
        use_case_owner_id=1,
        domain_id=2,
        status="proposed",
        created_at=timestamp,
        updated_at=timestamp,
    )
    session = MagicMock()
    session.get.side_effect = lambda model, identifier: {
        (UseCase, 10): use_case,
        (User, 1): user,
        (Domain, 2): domain,
    }.get((model, identifier))
    session.scalar.return_value = 1
    session.scalars.return_value.all.return_value = [use_case]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield use_case, session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/use-cases", "/use-cases/10"])
def test_use_case_routes_require_login(path: str) -> None:
    assert client.get(path).status_code == 401


def test_list_use_cases_supports_search_sort_and_bounded_pagination(
    use_case_context,
) -> None:
    _use_case, session = use_case_context

    response = client.get("/use-cases?search=customer&sort=name-asc&offset=3&limit=5")

    assert response.status_code == 200
    result = response.json()
    assert result["total"] == 1
    assert len(result["items"]) == 1
    assert result["items"][0]["name"] == "Customer insights"
    assert result["items"][0]["description"] == "Understand customer needs."
    statement = session.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "customer" in sql
    assert "ORDER BY use_case.name ASC" in sql
    assert "LIMIT 5 OFFSET 3" in sql


def test_list_use_cases_returns_actual_empty_result(use_case_context) -> None:
    _use_case, session = use_case_context
    session.scalar.return_value = 0
    session.scalars.return_value.all.return_value = []

    response = client.get("/use-cases")

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


def test_list_filters_apply_to_count_and_items_before_pagination(
    use_case_context,
) -> None:
    _use_case, session = use_case_context
    response = client.get(
        "/use-cases?domain_ids=2&domain_ids=3&statuses=active&statuses=proposed"
        "&types=offensive&sort=name-desc&offset=12&limit=12"
    )
    assert response.status_code == 200
    for statement in (
        session.scalar.call_args.args[0],
        session.scalars.call_args.args[0],
    ):
        sql = str(
            statement.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        assert "use_case.domain_id IN (2, 3)" in sql
        assert "use_case.status IN ('active', 'proposed')" in sql
        assert "use_case.type IN ('offensive')" in sql
        assert " AND " in sql
    items_sql = str(
        session.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "ORDER BY use_case.name DESC" in items_sql
    assert "LIMIT 12 OFFSET 12" in items_sql


def test_search_includes_domain_owner_and_existing_business_fields(
    use_case_context,
) -> None:
    _use_case, session = use_case_context
    assert client.get("/use-cases?search=Alice%20Example").status_code == 200
    sql = str(
        session.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert 'marketplace_search_key(domain.name COLLATE "C") COLLATE "C") LIKE' in sql
    assert 'marketplace_search_key(users.username COLLATE "C") COLLATE "C") LIKE' in sql
    assert (
        "marketplace_search_key(concat(users.firstname, ' ', users.lastname) COLLATE \"C\")"
        in sql
    )
    assert (
        'marketplace_search_key(use_case.business_objective COLLATE "C") COLLATE "C") LIKE'
        in sql
    )
    assert "Alice Example" in sql


@pytest.mark.parametrize(
    "query", ["statuses=inactive", "types=unknown", "domain_ids=abc"]
)
def test_invalid_filter_values_return_validation_error(
    use_case_context, query: str
) -> None:
    _use_case, session = use_case_context
    assert client.get(f"/use-cases?{query}").status_code == 422
    session.scalars.assert_not_called()


def test_read_use_case(use_case_context) -> None:
    _use_case, _session = use_case_context

    response = client.get("/use-cases/10")

    assert response.status_code == 200
    assert response.json()["name"] == "Customer insights"
    assert response.json()["description"] == "Understand customer needs."
    assert response.json()["status"] == "proposed"
    assert response.json()["type"] == "offensive"
    assert response.json()["use_case_owner_id"] == 1
    assert response.json()["domain_id"] == 2
    assert "updated_at" in response.json()
    assert response.json()["business_terms"] == []
    assert response.json()["owner"]["username"] == "alice"
    assert response.json()["domain"]["name"] == "Customer"


def test_missing_use_case_returns_not_found(use_case_context) -> None:
    _use_case, session = use_case_context
    session.get.return_value = None

    response = client.get("/use-cases/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Use case not found"
