"""Designation discussions reuse the existing author, privacy and domain moderation policies."""

import pytest
from sqlalchemy import select

from app.comments.models import CommentRevision
from app.core.database.session import engine
from app.critical_data_elements import service
from tests.critical_data_elements.test_cde_tags_mysql import designation
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

world = tags_world
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test",
)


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
def test_cde_discussion_author_and_scoped_moderation(
    world: World, role: str, allowed: bool
):
    # Asset custody cannot grant governance over the designation; only the author may rewrite content.
    row = designation(world)
    url = f"/api/comments/entities/critical_data_element/{row.id}"
    world.actor = world.users["reader"]
    created = world.client.post(
        url, json={"body": "Which quality checks support this designation?"}
    )
    assert created.status_code == 201, created.text
    root = created.json()
    reply = world.client.post(
        url,
        json={
            "body": "Daily reconciliation covers the reporting key.",
            "parent_id": root["id"],
        },
    )
    assert reply.status_code == 201
    edited = world.client.patch(
        f"/api/comments/{root['id']}",
        json={"body": "Which daily quality checks support this designation?"},
        headers={"If-Match": '"1"'},
    )
    assert edited.status_code == 200 and edited.json()["edited"]
    assert (
        world.db.scalar(
            select(CommentRevision.body).where(CommentRevision.comment_id == root["id"])
        )
        == root["body"]
    )
    world.actor = world.users[role]
    page = world.client.get(url).json()
    assert page["comment_count"] == 2 and page["items"][0]["can_delete"] is allowed
    deleted = world.client.request(
        "DELETE", f"/api/comments/{root['id']}", headers={"If-Match": '"2"'}, json={}
    )
    assert deleted.status_code == (200 if allowed else 403)
    if allowed:
        assert deleted.json()["body"] is None
        assert (
            world.client.get(f"/api/comments/{root['id']}/replies").json()["items"][0][
                "id"
            ]
            == reply.json()["id"]
        )


def test_cde_discussion_private_scope_and_retired_moderation(world: World):
    # Counts cannot reveal hidden designations, while retiring metadata does not disable necessary moderation.
    private = designation(world, index=1)
    public = designation(world)
    url = f"/api/comments/entities/critical_data_element/{public.id}"
    world.actor = world.users["reader"]
    assert (
        world.client.get(
            f"/api/comments/entities/critical_data_element/{private.id}/count"
        ).status_code
        == 404
    )
    root = world.client.post(
        url,
        json={"body": "Please retain the reconciliation reference for this review."},
    ).json()
    world.actor = world.users["admin"]
    service.transition(world.db, world.actor, public.id, "retire", public.row_version)
    world.actor = world.users["steward"]
    result = world.client.request(
        "DELETE", f"/api/comments/{root['id']}", headers={"If-Match": '"1"'}, json={}
    )
    assert result.status_code == 200 and result.json()["body"] is None
    # The same steward has no domain authority over a separately scoped designation.
    elsewhere = designation(world, index=2)
    world.actor = world.users["reader"]
    other_url = f"/api/comments/entities/critical_data_element/{elsewhere.id}"
    other = world.client.post(other_url, json={"body": "Who owns this review?"}).json()
    world.actor = world.users["steward"]
    assert (
        world.client.request(
            "DELETE",
            f"/api/comments/{other['id']}",
            headers={"If-Match": '"1"'},
            json={},
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "role", ["admin", "owner", "lead", "steward", "custodian", "reader"]
)
def test_enterprise_discussion_moderation_stays_administrator_only(
    world: World, role: str
):
    # Ownership of the Term's domain never grants enterprise governance over its designation.
    row = designation(world, enterprise=True)
    url = f"/api/comments/entities/critical_data_element/{row.id}"
    world.actor = world.users["reader"]
    root = world.client.post(
        url, json={"body": "Which enterprise standard governs this identifier?"}
    ).json()
    assert root["created_at"].endswith("Z") and root["updated_at"].endswith("Z")
    world.actor = world.users[role]
    response = world.client.request(
        "DELETE", f"/api/comments/{root['id']}", headers={"If-Match": '"1"'}, json={}
    )
    assert response.status_code == (200 if role == "admin" else 403)
    if role == "admin":
        assert response.json()["deleted_at"].endswith("Z")
