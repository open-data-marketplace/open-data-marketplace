"""Suggestion context and permission checks against real Use Case and benefit relationships."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, func, select

from app.agent import admission
from app.agent.settings import AgentSettings
from app.business_values import router, suggestions
from app.business_values.model import BusinessValue
from app.core.database.session import engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.data_products.model import DataProduct, DataProductUseCase
from app.domains.model import Domain
from app.main import app
from tests.business_values import test_business_values_mysql as benefits
from tests.publication_fixture import publish_fixture

pytestmark = benefits.pytestmark
benefit_world = benefits.world


def test_authorized_context_includes_real_relationships_and_suggestions_write_nothing(
    benefit_world, monkeypatch
):
    # Database-backed context uses the same parent authority and product relationships as the catalogue.
    client, db, admin, reader, cases = benefit_world
    db.add(
        BusinessValue(
            use_case_id=cases[0].id,
            name="Existing risk reduction",
            value_type="QUALITATIVE",
            category="RISK_REDUCTION",
            frequency="ONE_OFF",
            impact="HIGH",
            source="MANUAL",
        )
    )
    product = DataProduct(
        name="Application Inventory",
        definition="Curated application lifecycle inventory.",
        type="subject-oriented",
        update_frequency="daily",
        status="build",
        domain_id=cases[0].domain_id,
        data_product_owner_id=admin.id,
        certification_status=True,
    )
    db.add(product)
    db.flush()
    publish_fixture(db, product, actor=admin)
    db.add(DataProductUseCase(data_product_id=product.id, use_case_id=cases[0].id))
    db.commit()
    context = suggestions.context_for_actor(cases[0].id, db, admin)
    assert context.metadata["name"] == cases[0].name
    assert context.metadata["business_objective"] == cases[0].business_objective
    domain = db.get_one(Domain, cases[0].domain_id)
    assert context.metadata["domain"] == {
        "name": domain.name,
        "description": domain.description,
    }
    assert context.metadata["related_data_products"] == [
        {"name": product.name, "description": product.definition}
    ]
    assert context.existing[0].name == "Existing risk reduction"
    before = db.scalar(select(func.count()).select_from(BusinessValue))
    active = []

    @contextmanager
    def session():
        # The provider must receive only the completed snapshot, outside the context read lifetime.
        active.append(True)
        try:
            yield db
        finally:
            active.pop()

    monkeypatch.setattr(suggestions, "SessionLocal", session)
    monkeypatch.setattr(
        router, "agent_settings", lambda: AgentSettings(api_key=SecretStr("test-only"))
    )
    monkeypatch.setitem(
        app.state._state, "agent_model", MagicMock(spec=suggestions.Model)
    )

    async def generate(*_args, **_kwargs):
        # Return one duplicate and one distinct proposal without touching business persistence.
        assert not active
        return SimpleNamespace(
            final_output={
                "suggestions": [
                    dict(
                        name=name,
                        value_type="QUALITATIVE",
                        category="PRODUCTIVITY",
                        estimated_value=None,
                        unit=None,
                        frequency="ONE_OFF",
                        recurrence_period=None,
                        impact="MEDIUM",
                        description="A proposal only.",
                        source="AI_GENERATED",
                        estimate_evidence=None,
                    )
                    for name in ["Existing risk reduction", "Faster portfolio reviews"]
                ]
            }
        )

    monkeypatch.setattr(suggestions.Runner, "run", AsyncMock(side_effect=generate))
    monkeypatch.setattr(admission, "reserve", MagicMock())
    monkeypatch.setattr(admission, "release", MagicMock())
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        # Record business SQL only after scenario creation is complete.
        statements.append(statement.lstrip().upper())

    event.listen(engine, "before_cursor_execute", record)
    try:
        client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
        client.cookies.set(
            SESSION_COOKIE,
            create_session_token(admin.id, session_version=admin.session_version),
        )
        response = client.post(
            f"/use-cases/{cases[0].id}/business-values/suggest",
            json={"prompt": "Suggest distinct business benefits"},
        )
        assert response.status_code == 200, response.text
        assert [item["name"] for item in response.json()["suggestions"]] == [
            "Faster portfolio reviews"
        ]
        assert not any(
            sql.startswith(("INSERT", "UPDATE", "DELETE")) for sql in statements
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert db.scalar(select(func.count()).select_from(BusinessValue)) == before
    # Read access alone and a named parent without authoring authority cannot incur generation.
    client.cookies.set(
        SESSION_COOKIE,
        create_session_token(reader.id, session_version=reader.session_version),
    )
    assert (
        client.post(
            f"/use-cases/{cases[0].id}/business-values/suggest",
            json={"prompt": "Suggest"},
        ).status_code
        == 403
    )
    client.cookies.clear()
    assert (
        client.post(
            f"/use-cases/{cases[0].id}/business-values/suggest",
            json={"prompt": "Suggest"},
        ).status_code
        == 401
    )
