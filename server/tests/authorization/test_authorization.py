from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Enum

from app.authorization.contributions import ContributionDecision
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User

client = TestClient(app)


@pytest.fixture(autouse=True)
def enabled_contributions(monkeypatch):
    # These fake-session tests isolate role policy; migrated PostgreSQL tests cover availability projections.
    monkeypatch.setattr(
        "app.authorization.capabilities.availability",
        lambda *args: ContributionDecision(allowed=True),
    )


@pytest.fixture
def authorization_context() -> Generator[tuple[User, MagicMock], None, None]:
    actor = User(id=7, username="catalog-user", role="guest")
    session = MagicMock()
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        yield actor, session
    finally:
        app.dependency_overrides.clear()


def test_guest_capabilities_are_read_only_for_platform_administration(
    authorization_context,
) -> None:
    _actor, _session = authorization_context

    response = client.get(
        "/authorization/capabilities?resource_type=platform_administration"
    )

    assert response.status_code == 200
    assert response.json()["create"] is False
    assert response.json()["edit"] is False
    assert response.json()["delete"] is False


def test_admin_capabilities_include_platform_administration(
    authorization_context,
) -> None:
    actor, _session = authorization_context
    actor.role = "admin"

    response = client.get(
        "/authorization/capabilities?resource_type=platform_administration"
    )

    assert response.status_code == 200
    assert response.json()["create"] is True
    assert response.json()["edit"] is True
    assert response.json()["delete"] is True


def test_capability_batch_returns_one_result_per_resource_id(
    authorization_context,
) -> None:
    _actor, _session = authorization_context

    response = client.get(
        "/authorization/capabilities/batch",
        params=[
            ("resource_type", "platform_administration"),
            ("resource_ids", "11"),
            ("resource_ids", "12"),
        ],
    )

    assert response.status_code == 200
    assert response.json()["resource_type"] == "platform_administration"
    assert [item["resource_id"] for item in response.json()["items"]] == [11, 12]
    assert all(not item["capabilities"]["edit"] for item in response.json()["items"])


def test_capability_batch_rejects_nonpositive_resource_ids(
    authorization_context,
) -> None:
    response = client.get(
        "/authorization/capabilities/batch",
        params=[
            ("resource_type", "platform_administration"),
            ("resource_ids", "0"),
        ],
    )

    assert response.status_code == 422


def test_ownership_alone_does_not_grant_business_term_edit_or_publication() -> None:
    from app.authorization.capabilities import effective_capabilities

    actor = User(id=7, role="guest")
    term = BusinessTerm(
        id=31,
        glossary_id=22,
        kind="business_term",
        name="Customer",
        definition="A customer.",
        business_term_owner_id=actor.id,
        archived=False,
        working_revision_id=41,
    )
    glossary = Glossary(
        id=22,
        name="Customers",
        description="Customer terms",
        domain_id=10,
        glossary_owner_id=actor.id,
        status="public",
    )
    session = MagicMock()
    session.get.side_effect = lambda model, identifier, **_kwargs: {
        (BusinessTerm, 31): term,
        (Glossary, 22): glossary,
    }.get((model, identifier))
    session.scalar.return_value = None

    capabilities = effective_capabilities(
        session, actor, "business_term", resource_id=term.id
    )

    assert capabilities.edit is False
    assert capabilities.publish is False
    assert capabilities.archive is False


@pytest.mark.parametrize(
    ("responsibility", "can_publish"),
    [("steward", False), ("lead_data_steward", True)],
)
def test_business_term_publication_uses_domain_responsibility(
    responsibility: str, can_publish: bool
) -> None:
    from app.authorization.capabilities import effective_capabilities

    actor = User(id=7, role="guest")
    term = BusinessTerm(
        id=31,
        glossary_id=22,
        kind="business_term",
        name="Customer",
        definition="A customer.",
        business_term_owner_id=9,
        archived=False,
        working_revision_id=41,
    )
    glossary = Glossary(
        id=22,
        name="Customers",
        description="Customer terms",
        domain_id=10,
        glossary_owner_id=9,
        status="public",
    )
    session = MagicMock()
    session.get.side_effect = lambda model, identifier, **_kwargs: {
        (BusinessTerm, 31): term,
        (Glossary, 22): glossary,
    }.get((model, identifier))

    def has_responsibility(statement) -> int | None:
        roles = next(
            (
                value
                for name, value in statement.compile().params.items()
                if name.startswith("role_")
            ),
            (),
        )
        return 1 if responsibility in roles else None

    session.scalar.side_effect = has_responsibility

    capabilities = effective_capabilities(
        session, actor, "business_term", resource_id=term.id
    )

    assert capabilities.edit is True
    assert capabilities.publish is can_publish
    assert capabilities.archive is can_publish

    # The same domain responsibility permits immediate publication before a Term exists.
    creation = effective_capabilities(
        session, actor, "business_term", glossary_id=glossary.id
    )
    assert creation.create is True
    assert creation.publish is can_publish


def test_functional_owner_can_create_use_case_in_owned_domain() -> None:
    from app.authorization.capabilities import effective_capabilities

    actor = User(id=7, role="guest")
    domain = Domain(
        id=10,
        name="Customers",
        description="Customer domain",
        functional_owner_id=actor.id,
    )
    session = MagicMock()
    session.get.return_value = domain

    capabilities = effective_capabilities(
        session, actor, "use_case", domain_id=domain.id
    )

    assert capabilities.create is True


def test_permission_reference_is_admin_only(authorization_context) -> None:
    # Platform roles that can browse or view maturity data cannot open user administration.
    actor, _session = authorization_context
    for role in ("guest", "central_data_steward"):
        actor.role = role
        assert client.get("/authorization/permission-reference").status_code == 403
    actor.role = "admin"
    response = client.get("/authorization/permission-reference")
    assert response.status_code == 200
    assert response.json()["experiences"][0]["label"] == "Business Terms"


def test_permission_reference_role_values_and_business_term_grants() -> None:
    from typing import get_args

    from app.application_domains.responsibility import (
        ROLE_LABELS as APPLICATION_ROLE_LABELS,
    )
    from app.authorization import policy
    from app.authorization.permission_reference import PERMISSION_REFERENCE
    from app.users.domain_responsibility import DomainResponsibilityRole
    from app.users.roles import PLATFORM_ROLE_VALUES

    # Stored account roles and domain responsibilities each have a visible column.
    role_type = User.__table__.c.role.type
    assert isinstance(role_type, Enum)
    assert set(role_type.enums) == set(PLATFORM_ROLE_VALUES)
    assert {role.id for role in PERMISSION_REFERENCE.roles} == {
        *PLATFORM_ROLE_VALUES,
        *get_args(DomainResponsibilityRole),
        *APPLICATION_ROLE_LABELS,
        "application_owner",
    }
    actions = {
        action.name: action
        for experience in PERMISSION_REFERENCE.experiences
        for action in experience.actions
    }
    assert len(actions) == sum(
        len(experience.actions) for experience in PERMISSION_REFERENCE.experiences
    )
    assert all(name.startswith("can_") for name in actions)
    assert all(
        set(action.grants) | action.conditions.keys()
        <= {role.id for role in PERMISSION_REFERENCE.roles}
        for action in actions.values()
    )

    # Compare the reference to the real baseline predicates for each role in a matching domain.
    term = BusinessTerm(glossary_id=2)
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        db = MagicMock()
        db.get.return_value = Glossary(domain_id=3)
        db.scalar.side_effect = [
            1 if role.scope == "data_domain" else None,
            1 if role.id in {"lead_data_steward", "data_domain_owner"} else None,
        ]
        for check in (
            policy.can_manage_business_term,
            policy.can_publish_business_term,
        ):
            assert check(db, term, actor) == (role.id in actions[check.__name__].grants)
