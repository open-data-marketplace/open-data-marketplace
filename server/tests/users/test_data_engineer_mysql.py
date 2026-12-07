"""Data Engineers add metadata authority without adding governance or assignment rights."""

from uuid import uuid4

import pytest

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import (
    UserApplicationDomainResponsibility as Responsibility,
)
from app.core.database.session import engine
from app.source_systems.model import SourceSystem
from tests.application_domains.test_application_domain_custodians_mysql import World
from tests.application_domains.test_application_domain_custodians_mysql import (
    world as world,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.mark.parametrize("administrator", [False, True])
def test_assignment_coexistence_attribution_candidate_selection_and_removal(
    world: World, administrator: bool
) -> None:
    # The same enabled user can hold both roles, each with independent identity and revocation.
    world.actor = world.admin if administrator else world.owner
    path = f"/application-domains/{world.domains[0].id}/custodians"
    custodian = world.client.post(path, json={"user_id": world.custodian.id})
    assert custodian.status_code == 201
    candidates = world.client.get(
        f"{path}/candidates",
        params={"role": "data_engineer", "search": world.custodian.username},
    )
    assert world.custodian.id in {row["id"] for row in candidates.json()}
    added = world.client.post(
        path, json={"user_id": world.custodian.id, "role": "data_engineer"}
    )
    assert added.status_code == 201, added.text
    assignment = world.db.get(Responsibility, added.json()["id"])
    assert assignment is not None
    assert assignment.created_by_user_id == world.actor.id
    assert assignment.created_at and assignment.updated_at
    assert (
        world.client.post(
            path, json={"user_id": world.custodian.id, "role": "data_engineer"}
        ).status_code
        == 409
    )
    assert world.custodian.id not in {
        row["id"]
        for row in world.client.get(
            f"{path}/candidates",
            params={"role": "data_engineer", "search": world.custodian.username},
        ).json()
    }
    contacts = world.client.get(path).json()["assignments"]
    assert {row["role"] for row in contacts} == {"data_engineer", "data_custodian"}
    detail = world.client.get(f"/users/{world.custodian.id}").json()
    assert {
        row["role_label"] for row in detail["application_domain_responsibilities"]
    } == {"Data Engineer", "Data Custodian"}
    # Legacy removal remains custody-only; the role must identify an Engineer assignment explicitly.
    assert world.client.delete(f"{path}/{assignment.id}").status_code == 404
    assert (
        world.client.delete(f"{path}/{assignment.id}?role=data_engineer").status_code
        == 204
    )
    assert world.db.get(Responsibility, custodian.json()["id"]) is not None


@pytest.mark.parametrize("method", ["POST", "DELETE", "GET"])
def test_engineer_alone_cannot_manage_responsibilities(
    world: World, method: str
) -> None:
    # Metadata authority does not delegate the owner's roster-management powers.
    path = f"/application-domains/{world.domains[0].id}/custodians"
    added = world.client.post(
        path, json={"user_id": world.custodian.id, "role": "data_engineer"}
    ).json()
    world.actor = world.custodian
    route = (
        f"{path}/{added['id']}?role=data_engineer"
        if method == "DELETE"
        else f"{path}/candidates?role=data_engineer"
        if method == "GET"
        else path
    )
    response = world.client.request(
        method, route, json={"user_id": world.other.id, "role": "data_engineer"}
    )
    assert response.status_code == 403
    assert (
        world.client.get(path).json()["permissions"]["can_manage_custodians"] is False
    )


def test_exact_owner_authority_disabled_candidates_and_spoofing(world: World) -> None:
    # Owning the parent grants Source System management but never inherited roster authority.
    child = ApplicationDomain(
        name=uuid4().hex,
        description="Child",
        application_domain_owner_id=world.other.id,
        parent_application_domain_id=world.domains[0].id,
    )
    world.db.add(child)
    world.db.commit()
    assert (
        world.client.post(
            f"/application-domains/{child.id}/custodians",
            json={"user_id": world.custodian.id, "role": "data_engineer"},
        ).status_code
        == 403
    )
    path = f"/application-domains/{world.domains[0].id}/custodians"
    world.custodian.is_disabled = True
    world.db.commit()
    assert (
        world.client.post(
            path, json={"user_id": world.custodian.id, "role": "data_engineer"}
        ).status_code
        == 422
    )
    assert (
        world.client.post(
            path,
            json={
                "user_id": world.other.id,
                "role": "data_engineer",
                "created_by_user_id": world.admin.id,
            },
        ).status_code
        == 422
    )


def test_engineer_not_automatically_an_issue_assignee(world: World) -> None:
    # Existing issue routing roles stay explicit when the responsibility enum grows.
    from app.data_issues.service import assignment_candidates

    domain = world.domains[0]
    world.client.post(
        f"/application-domains/{domain.id}/custodians",
        json={"user_id": world.custodian.id, "role": "data_engineer"},
    )
    candidates = assignment_candidates(world.db, world.owner, None, domain.id)
    assert world.custodian.id not in {row.id for row in candidates}


def test_managed_user_directory_displays_and_filters_technical_assignments(
    world: World,
) -> None:
    # Search and role filtering work across pages and use canonical Application Domain ownership.
    domain = world.domains[0]
    source = SourceSystem(
        code=uuid4().hex,
        name="Payments catalogue",
        source_type="manual",
        application_domain_id=domain.id,
        application_owner_id=world.other.id,
    )
    world.db.add(source)
    world.db.add_all(
        [
            Responsibility(
                user_id=world.custodian.id, application_domain_id=domain.id, role=role
            )
            for role in ("data_custodian", "data_engineer")
        ]
    )
    world.db.add(
        Responsibility(
            user_id=world.other.id,
            application_domain_id=domain.id,
            role="application_domain_owner",
        )
    )
    world.db.commit()
    assert (
        world.client.get(
            "/api/admin/users", params={"technical_role": "data_engineer"}
        ).status_code
        == 403
    )
    world.actor = world.admin
    for role, expected, scope_name in (
        ("data_custodian", world.custodian, domain.name),
        ("data_engineer", world.custodian, domain.name),
        ("application_domain_owner", world.owner, domain.name),
        ("application_owner", world.other, source.name),
    ):
        response = world.client.get(
            "/api/admin/users",
            params={"technical_role": role, "search": expected.username},
        )
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["total"] == 1
        assert [row["id"] for row in page["items"]] == [expected.id]
        assert any(
            row["role"] == role and row["scope_name"] == scope_name
            for row in page["items"][0]["technical_responsibilities"]
        )
    named_source = world.client.get("/api/admin/users", params={"search": source.name})
    assert world.other.id in {row["id"] for row in named_source.json()["items"]}
    stale = world.client.get(
        "/api/admin/users",
        params={
            "technical_role": "application_domain_owner",
            "search": world.other.username,
        },
    )
    assert stale.json()["total"] == 0
