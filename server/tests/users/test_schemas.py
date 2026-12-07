from types import SimpleNamespace
from typing import Literal

import pytest
from pydantic import ValidationError

from app.users.schemas import DBModel, UserDomainResponsibilityInput, UserResponse


def test_db_model_has_requested_fields() -> None:
    model = DBModel(
        username="alice", password="Valid-Password9!", email="alice@example.com"
    )

    assert model.model_dump() == {
        "username": "alice",
        "password": "Valid-Password9!",
        "email": "alice@example.com",
        "firstname": "",
        "lastname": "",
    }


def test_user_response_does_not_expose_password() -> None:
    user = SimpleNamespace(
        id=1,
        username="alice",
        firstname="Alice",
        lastname="Example",
        password="hashed",
        email="alice@example.com",
        domain_id=None,
        role="guest",
        is_disabled=False,
        roles_and_responsibilities=[],
    )

    response = UserResponse.model_validate(user)

    assert response.model_dump() == {
        "id": 1,
        "username": "alice",
        "firstname": "Alice",
        "lastname": "Example",
        "email": "alice@example.com",
        "role": "guest",
        "is_disabled": False,
        "last_login_at": None,
        "roles_and_responsibilities": [],
    }


@pytest.mark.parametrize("role", ["guest", "admin"])
def test_user_response_accepts_platform_roles(role: Literal["guest", "admin"]) -> None:
    response = UserResponse(
        id=1,
        username="alice",
        firstname="Alice",
        lastname="Example",
        email="",
        role=role,
        is_disabled=False,
        roles_and_responsibilities=[],
    )

    assert response.role == role


def test_user_response_rejects_unknown_role() -> None:
    with pytest.raises(ValidationError):
        UserResponse.model_validate(
            {
                "id": 1,
                "username": "alice",
                "firstname": "Alice",
                "lastname": "Example",
                "email": "",
                "role": "owner",
                "is_disabled": False,
                "roles_and_responsibilities": [],
            }
        )


@pytest.mark.parametrize("domain_id", [0, -1])
def test_db_model_rejects_legacy_domain_id(domain_id: int) -> None:
    with pytest.raises(ValidationError):
        DBModel.model_validate(
            {
                "username": "alice",
                "password": "secret",
                "email": "alice@example.com",
                "domain_id": domain_id,
            }
        )


@pytest.mark.parametrize("domain_id", [0, -1])
def test_responsibility_rejects_nonpositive_domain_ids(domain_id: int) -> None:
    with pytest.raises(ValidationError):
        UserDomainResponsibilityInput(domain_id=domain_id, role="steward")
