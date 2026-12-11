"""Exercise the editor's definition suggestion HTTP contract and authorization."""

import json
from collections.abc import Iterator
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agent import definition_generation
from app.agent.settings import AgentSettings
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limiting import RateLimitMiddleware
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.main import app
from app.users.model import User

PATH = "/data-products/suggest-definition"
PAYLOAD = {
    "domain_id": 10,
    "name": "Customer accounts",
    "domain_name": "Customer",
    "domain_description": "Account and relationship data.",
}


@pytest.fixture
def editor(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[User, Mock, Mock]]:
    # Keep the HTTP handler and permission policy real while isolating persistence and AI.
    actor = User(id=1, role="admin")
    domain = Domain(
        id=10, name="Customer", description="Account and relationship data."
    )
    product = DataProduct(id=42, domain_id=10)
    db = Mock()
    db.get.side_effect = lambda model, identity: {
        (Domain, 10): domain,
        (DataProduct, 42): product,
    }.get((model, identity))
    db.scalar.return_value = None
    provider = Mock()
    provider.generate_text_with_timeout.return_value = (
        "A consolidated view of customer accounts."
    )
    monkeypatch.setattr(
        definition_generation,
        "agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-only-key")),
    )
    monkeypatch.setattr(
        definition_generation, "generation_provider", lambda _: provider
    )
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: actor)
    yield actor, db, provider


@pytest.mark.parametrize(
    "extra",
    [{}, {"product_id": 42, "existing_definition": "A view of customer accounts."}],
)
def test_create_and_edit_supply_form_context_without_saving(editor, extra) -> None:
    # Creation uses the typed name just as editing uses a draft name and definition.
    _, db, provider = editor
    response = TestClient(app).post(PATH, json={**PAYLOAD, **extra})
    assert response.status_code == 200
    assert response.json() == {
        "definition": "A consolidated view of customer accounts."
    }
    arguments = provider.generate_text_with_timeout.call_args.kwargs
    assert json.loads(arguments["input"]) == {
        key: value
        for key, value in {**PAYLOAD, **extra}.items()
        if key not in {"domain_id", "product_id"}
    }
    assert "preserve its intended meaning" in arguments["instructions"]
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "role,extra,expected",
    [
        ("admin", {"name": "  "}, 422),
        ("admin", {"domain_id": 999}, 422),
        ("admin", {"product_id": 999}, 404),
        ("guest", {}, 403),
        ("guest", {"product_id": 42}, 403),
    ],
)
def test_invalid_or_unauthorized_context_stops_before_generation(
    editor, role, extra, expected
) -> None:
    # Missing choices and insufficient permissions cannot incur provider work.
    actor, _, provider = editor
    actor.role = role
    response = TestClient(app).post(PATH, json={**PAYLOAD, **extra})
    assert response.status_code == expected
    provider.generate_text_with_timeout.assert_not_called()


def test_definition_suggestions_share_expensive_request_limit() -> None:
    # Both direct API routing and the browser proxy share the expensive request bucket.
    middleware = RateLimitMiddleware(app)
    assert middleware.category(PATH, "POST") == "expensive"
    assert middleware.category(f"/api{PATH}", "POST") == "expensive"
