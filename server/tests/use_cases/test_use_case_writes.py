from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.use_cases import service
from app.use_cases.model import UseCase
from app.users.model import User

client = TestClient(app)

timestamp = datetime.fromisoformat("2026-10-13T12:00:00")
payload = {
    "name": "Claims fraud detection",
    "description": "Use claims data to detect fraudulent claims earlier.",
    "business_objective": "Reduce fraudulent payouts.",
    "type": "defensive",
    "use_case_owner_id": 1,
    "domain_id": 2,
    "status": "active",
}


@pytest.fixture
def write_context(
    monkeypatch,
) -> Generator[tuple[User, UseCase, MagicMock], None, None]:
    # Keep fake-session authority tests independent of PostgreSQL configuration; integration tests exercise scopes.
    monkeypatch.setattr(service, "require_contribution", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        service, "require_resource_contribution", lambda *args, **kwargs: None
    )
    user = User(id=1, role="guest")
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
    records = {(UseCase, 10): use_case, (User, 1): user, (Domain, 2): Domain(id=2)}
    session.get.side_effect = lambda model, identifier, **_kwargs: records.get(
        (model, identifier)
    )
    session.scalar.return_value = None

    def refresh(record: UseCase) -> None:
        if record.id is None:
            record.id = 11

    session.refresh.side_effect = refresh
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, use_case, session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path", [("POST", "/use-cases"), ("PUT", "/use-cases/10")]
)
def test_use_case_writes_require_login(method: str, path: str) -> None:
    assert client.request(method, path, json=payload).status_code == 401


@pytest.mark.parametrize("indexing_enabled", ["true", "false"])
def test_admin_can_create_use_case(
    write_context, monkeypatch: pytest.MonkeyPatch, indexing_enabled: str
) -> None:
    # Creation must save the requested Use Case with or without a semantic indexing job.
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", indexing_enabled)
    user, _use_case, session = write_context
    user.role = "admin"

    response = client.post("/use-cases", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 11
    assert response.json()["name"] == payload["name"]
    # Inspect the Use Case rather than whichever record the transaction happened to add last.
    created_cases = [
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], UseCase)
    ]
    assert len(created_cases) == 1
    created = created_cases[0]
    assert created.description == payload["description"]
    session.commit.assert_called_once()


@pytest.mark.parametrize("role", ["steward", "lead_data_steward", "data_domain_owner"])
def test_domain_responsibility_can_create_use_case(write_context, role: str) -> None:
    _user, _use_case, session = write_context
    session.scalar.return_value = 7

    response = client.post("/use-cases", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 11
    sql = str(
        session.scalar.call_args.args[0].compile(compile_kwargs={"literal_binds": True})
    )
    assert "user_domain_responsibility.user_id = 1" in sql
    assert "user_domain_responsibility.domain_id = 2" in sql
    assert role in sql
    session.commit.assert_called_once()


def test_update_use_case(write_context) -> None:
    _user, use_case, session = write_context
    session.scalar.return_value = 7

    response = client.put("/use-cases/10", json=payload)

    assert response.status_code == 200
    assert response.json()["id"] == 10
    assert use_case.name == payload["name"]
    assert use_case.description == payload["description"]
    assert use_case.business_objective == payload["business_objective"]
    assert use_case.status == "active"
    session.commit.assert_called_once()


@pytest.mark.parametrize(
    "method,path", [("POST", "/use-cases"), ("PUT", "/use-cases/10")]
)
def test_guest_cannot_write_use_case(write_context, method: str, path: str) -> None:
    user, _use_case, session = write_context
    user.role = "guest"

    response = client.request(method, path, json=payload)

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_update_missing_use_case_returns_not_found(write_context) -> None:
    _user, _use_case, session = write_context

    response = client.put("/use-cases/999", json=payload)

    assert response.status_code == 404
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"description": ""},
        {"business_objective": ""},
        {"expected_value": "Obsolete benefit"},
        {"status": "unknown"},
        {"type": "neutral"},
        {"use_case_owner_id": 0},
        {"domain_id": 0},
        {"name": "x" * 256},
        {"created_at": timestamp.isoformat()},
        {"business_term_ids": [-1]},
        {"business_term_ids": [1, 1]},
    ],
)
def test_invalid_use_case_input(write_context, changes: dict[str, str]) -> None:
    user, _use_case, session = write_context
    user.role = "admin"

    response = client.post("/use-cases", json={**payload, **changes})

    assert response.status_code == 422
    session.commit.assert_not_called()
