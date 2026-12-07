"""CDEs share global tagging while retaining governance authorization and history."""

import pytest
from sqlalchemy import delete, select

from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.critical_data_elements import service
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.tags.assignment_repository import delete_for_entities
from app.tags.models import TagAssignment
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

world = tags_world
# Keep these scenarios on the existing rollback-isolated PostgreSQL world.

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL",
)


def designation(w: World, index: int = 0, enterprise: bool = False) -> CDE:
    # The designation domain may differ from the Term's domain; assignment follows designation scope.
    row = CDE(
        business_term_id=w.targets[index]["business_term"],
        data_domain_id=None if enterprise else w.domains[index].id,
        criticality=Criticality.HIGH,
        status=CDEStatus.PROPOSED,
        justification="Governed reporting depends on reliable information.",
        owner_id=w.users["owner"].id,
        created_by=w.users["admin"].id,
    )
    w.db.add(row)
    w.db.commit()
    return row


def path(row: CDE) -> str:
    # Use the shared assignment API rather than a special CDE route.
    return f"/api/tags/entities/critical_data_element/{row.id}"


@pytest.mark.parametrize(
    "role,allowed",
    [
        ("admin", True),
        ("owner", True),
        ("lead", True),
        ("steward", True),
        ("custodian", False),
        ("reader", False),
    ],
)
def test_assignment_permissions_mutations_and_audit(
    world: World, role: str, allowed: bool
):
    # Governance capabilities, never asset custody, determine both adding and removing Tags.
    w = world
    row = designation(w)
    w.actor = w.users[role]
    permission = w.client.get(path(row) + "/permissions")
    assert permission.status_code == 200
    assert permission.json()["can_assign"] is allowed
    if allowed and role != "admin":
        assert permission.json()["contexts"][0]["scope_id"] == w.domains[0].id
    response = w.client.post(path(row), json={"tag_id": w.tags[0].id})
    assert response.status_code == (201 if allowed else 403), response.text
    if allowed:
        assert w.client.get(path(row)).json()["total"] == 1
        assert (
            w.client.post(path(row), json={"tag_id": w.tags[0].id}).status_code == 409
        )
        assert w.client.delete(path(row) + f"/{w.tags[0].id}").status_code == 204
    else:
        # Direct removal of an administrator's assignment must also fail.
        w.actor = w.users["admin"]
        assert (
            w.client.post(path(row), json={"tag_id": w.tags[0].id}).status_code == 201
        )
        w.actor = w.users[role]
        assert w.client.delete(path(row) + f"/{w.tags[0].id}").status_code == 403


@pytest.mark.parametrize("role", ["owner", "lead", "steward", "custodian", "reader"])
def test_no_cross_domain_or_enterprise_writes(world: World, role: str):
    # A descendant Data Domain is not an inherited governance grant; enterprise remains administrative.
    w = world
    other = designation(w, 2)
    enterprise = designation(w, enterprise=True)
    w.actor = w.users[role]
    for row in (other, enterprise):
        assert (
            w.client.patch(
                path(row), json={"tag_ids": [w.tags[0].id], "expected_tag_ids": []}
            ).status_code
            == 403
        )
    assert (
        w.client.get("/api/tags/entities/critical_data_element/2147483647").status_code
        == 404
    )


def test_atomic_selection_conflicts_inactive_and_retirement(world: World):
    # Atomic dialog saves preserve the baseline on validation/concurrency failure and on retirement.
    w = world
    row = designation(w, enterprise=True)
    url = path(row)
    first = {"tag_ids": [w.tags[0].id, w.tags[1].id], "expected_tag_ids": []}
    assert w.client.patch(url, json=first).status_code == 200
    assert w.client.patch(url, json=first).status_code == 409
    w.tags[1].is_active = False
    w.db.commit()
    assert (
        w.client.patch(
            url, json={"tag_ids": [], "expected_tag_ids": [w.tags[0].id, w.tags[1].id]}
        ).status_code
        == 200
    )
    assert w.client.patch(url, json=first).status_code == 409
    assert w.client.get(url).json()["total"] == 0
    assert w.client.post(url, json={"tag_id": w.tags[0].id}).status_code == 201
    service.transition(w.db, w.actor, row.id, "retire", row.row_version)
    assert w.client.get(url).json()["total"] == 1
    assert not w.client.get(url + "/permissions").json()["can_assign"]
    assert w.client.delete(url + f"/{w.tags[0].id}").status_code == 403


def test_reverse_search_filters_counts_paging_private_and_archived(world: World):
    # CDE names, counts and facets are projected only after existing glossary visibility applies.
    w = world
    rows = [designation(w, i) for i in range(3)]
    for row in rows:
        w.db.add(
            TagAssignment(
                tag_id=w.tags[0].id,
                entity_type="critical_data_element",
                entity_id=row.id,
            )
        )
    w.db.commit()
    w.actor = w.users["reader"]
    url = f"/api/tags/{w.tags[0].id}/results"
    data = w.client.get(url).json()
    assert data["total"] == data["counts"]["critical_data_elements"] == 2
    assert {r["id"] for r in data["results"]} == {rows[0].id, rows[2].id}
    assert w.domains[1].name not in str(data["facets"])
    for row in data["results"]:
        assert row["title"] and row["status"] == "PROPOSED" and row["updated_at"]
    first = w.client.get(
        url, params={"entity_type": "critical_data_element", "limit": 1}
    ).json()
    second = w.client.get(
        url, params={"entity_type": "critical_data_element", "limit": 1, "offset": 1}
    ).json()
    assert first["results"][0]["id"] != second["results"][0]["id"]
    assert (
        w.client.get(
            url,
            params={"domain_ids": w.domains[0].id, "owner_ids": w.users["owner"].id},
        ).json()["total"]
        == 1
    )
    reverse = w.client.get(f"/api/tags/{w.tags[0].id}/assignments").json()
    assert reverse["total"] == 2 and all(r["name"] for r in reverse["items"])
    assert w.client.get(path(rows[1])).status_code == 404
    term = w.db.get(BusinessTerm, rows[0].business_term_id)
    assert term is not None
    term.archived = True
    w.db.commit()
    assert w.client.get(url).json()["total"] == 1
    assert w.client.get(f"/api/tags/{w.tags[0].id}/assignments").json()["total"] == 1
    assert (
        w.client.get(path(rows[0])).json()["total"] == 1
    )  # Historical detail retains labels.


def test_cleanup_is_transactional_without_adding_a_delete_workflow(world: World):
    # CDE retirement is normal; an explicit maintenance erasure can reuse the locked cleanup primitive.
    w = world
    row = designation(w)
    assert w.client.post(path(row), json={"tag_id": w.tags[0].id}).status_code == 201
    with w.db.begin_nested() as transaction:
        delete_for_entities(w.db, "critical_data_element", [row.id])
        w.db.execute(delete(CDE).where(CDE.id == row.id))
        assert not w.db.scalar(
            select(TagAssignment.id).where(
                TagAssignment.entity_type == "critical_data_element",
                TagAssignment.entity_id == row.id,
            )
        )
        transaction.rollback()
    assert w.db.get(CDE, row.id) is not None
    assert w.client.get(path(row)).json()["total"] == 1
