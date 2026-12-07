"""Real discussion HTTP contracts and reused catalogue-governance authorization."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.comments.models import Comment, CommentRevision
from app.core.database.session import engine
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

# Share persisted catalogue fixtures while retaining Comments-specific requests and assertions.
world = tags_world

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)


def path(world: World, kind: str = "data_product", index: int = 0) -> str:
    # Reuse the already-tested catalogue fixture and its actual target IDs.
    return f"/api/comments/entities/{kind}/{world.targets[index][kind]}"


def post(
    world: World,
    kind: str = "data_product",
    index: int = 0,
    body: str = "A question",
    parent: int | None = None,
):
    # Authors are supplied by the real session dependency, never the request payload.
    response = world.client.post(
        path(world, kind, index), json={"body": body, "parent_id": parent}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_read_create_reply_and_author_edit(world: World) -> None:
    # Every enabled reader can collaborate, but only the author may change their own words.
    world.actor = world.users["reader"]
    root = post(world)
    reply = post(world, parent=root["id"], body="A reply")
    nested = post(world, parent=reply["id"], body="A nested reply")
    page = world.client.get(path(world)).json()
    assert page["total"] == 1 and page["comment_count"] == 3 and page["can_post"]
    assert page["items"][0]["reply_count"] == 1
    assert root["can_edit"] and not root["can_delete"]
    assert (
        world.client.get(f"/api/comments/{reply['id']}/replies").json()["items"][0][
            "id"
        ]
        == nested["id"]
    )
    response = world.client.patch(
        f"/api/comments/{root['id']}",
        json={"body": "Updated question"},
        headers={"If-Match": '"1"'},
    )
    assert (
        response.status_code == 200
        and response.json()["edited"]
        and response.json()["row_version"] == 2
    )
    assert response.headers["ETag"] == '"2"'
    assert (
        world.db.scalar(
            select(CommentRevision.body).where(CommentRevision.comment_id == root["id"])
        )
        == "A question"
    )
    assert world.client.get(f"{path(world)}/count").json() == {"count": 3}


def test_no_author_impersonation_or_entity_moves(world: World) -> None:
    # Public write schemas prohibit author, target and parent changes during edits.
    response = world.client.post(
        path(world), json={"body": "Unsafe", "author_id": world.users["reader"].id}
    )
    assert response.status_code == 422
    root = post(world)
    assert (
        world.client.patch(
            f"/api/comments/{root['id']}",
            json={"body": "Move", "entity_id": 123},
            headers={"If-Match": '"1"'},
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "kind", ["data_product", "business_term", "use_case", "data_asset"]
)
@pytest.mark.parametrize("role", ["admin", "owner", "lead", "steward"])
def test_governance_moderation_scope_and_no_rewriting(
    world: World, kind: str, role: str
) -> None:
    # A domain governance grant permits moderation, never editing another author's content.
    world.actor = world.users["reader"]
    root = post(world, kind)
    reply = post(world, kind, parent=root["id"], body="Preserved answer")
    world.actor = world.users[role]
    view = world.client.get(f"/api/comments/{root['id']}").json()
    assert view["can_delete"] and not view["can_edit"]
    assert (
        world.client.patch(
            f"/api/comments/{root['id']}",
            json={"body": "Rewrite"},
            headers={"If-Match": '"1"'},
        ).status_code
        == 403
    )
    response = world.client.request(
        "DELETE",
        f"/api/comments/{root['id']}",
        json={"reason": "Private moderation reason"},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 200
    deleted = response.json()
    assert (
        deleted["body"] is None and deleted["deleted_at"] and not deleted["can_reply"]
    )
    assert "deletion_reason" not in deleted
    assert (
        world.client.get(f"/api/comments/{root['id']}/replies").json()["items"][0]["id"]
        == reply["id"]
    )
    world.actor = world.users["reader"]
    assert world.client.get(path(world, kind)).json()["items"][0]["body"] is None
    assert (
        world.client.post(
            path(world, kind), json={"body": "Forbidden reply", "parent_id": root["id"]}
        ).status_code
        == 409
    )
    assert (
        world.client.patch(
            f"/api/comments/{root['id']}",
            json={"body": "Restore"},
            headers={"If-Match": '"2"'},
        ).status_code
        == 409
    )


@pytest.mark.parametrize("role", ["reader", "owner", "lead", "steward", "custodian"])
def test_unrelated_domain_and_regular_author_cannot_delete(
    world: World, role: str
) -> None:
    # Being an author, a custodian or a steward elsewhere is not a global moderation permission.
    root = post(world, index=1)
    world.actor = world.users[role]
    response = world.client.request(
        "DELETE", f"/api/comments/{root['id']}", json={}, headers={"If-Match": '"1"'}
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "name,allowed",
    [
        ("Payments", True),
        ("SEPA", True),
        ("Banking", False),
        ("Lending", False),
        ("Other", False),
        ("Shared", False),
        ("Unscoped", False),
        ("No source", False),
    ],
)
def test_custodian_inherits_only_descendant_moderation(
    world: World, name: str, allowed: bool
) -> None:
    # Source custody follows the same downward application-domain resolver already used by Tags.
    response = world.client.post(
        f"/api/comments/entities/data_asset/{world.assets[name].id}",
        json={"body": "Asset question"},
    )
    assert response.status_code == 201
    world.actor = world.users["custodian"]
    identity = response.json()["id"]
    view = world.client.get(f"/api/comments/{identity}").json()
    assert view["can_delete"] is allowed
    deletion = world.client.request(
        "DELETE", f"/api/comments/{identity}", json={}, headers={"If-Match": '"1"'}
    )
    assert deletion.status_code == (200 if allowed else 403)


def test_private_reads_and_parent_scope_do_not_leak(world: World) -> None:
    # Direct Comment IDs, count endpoints and reply pages preserve private-glossary visibility.
    hidden = post(world, "business_term", 1)
    public = post(world)
    world.actor = world.users["reader"]
    for url in (
        path(world, "business_term", 1),
        f"{path(world, 'business_term', 1)}/count",
        f"/api/comments/{hidden['id']}",
        f"/api/comments/{hidden['id']}/replies",
    ):
        assert world.client.get(url).status_code == 404
    assert (
        world.client.post(
            path(world), json={"body": "Probe", "parent_id": hidden["id"]}
        ).status_code
        == 404
    )
    assert (
        world.client.post(
            path(world, "use_case"),
            json={"body": "Wrong entity", "parent_id": public["id"]},
        ).status_code
        == 404
    )


def test_stale_preconditions_validation_and_ordering(world: World) -> None:
    # Roots are newest first, replies oldest first, and stale edits never overwrite newer bodies.
    root = post(world)
    second = post(world, body="Second root")
    replies = [post(world, parent=root["id"], body=f"Reply {i}") for i in range(12)]
    assert (
        world.client.get(path(world), params={"limit": 1}).json()["items"][0]["id"]
        == second["id"]
    )
    page = world.client.get(
        f"/api/comments/{root['id']}/replies", params={"offset": 10, "limit": 2}
    ).json()
    assert [item["id"] for item in page["items"]] == [
        item["id"] for item in replies[10:]
    ] and page["total"] == 12
    url = f"/api/comments/{root['id']}"
    assert world.client.patch(url, json={"body": "No precondition"}).status_code == 428
    assert (
        world.client.patch(
            url, json={"body": "New"}, headers={"If-Match": '"1"'}
        ).status_code
        == 200
    )
    assert (
        world.client.patch(
            url, json={"body": "Stale"}, headers={"If-Match": '"1"'}
        ).status_code
        == 409
    )
    assert world.client.get(url).json()["body"] == "New"
    for body in (" ", "\u200b", "bad\u0000", "x" * 5001):
        assert world.client.post(path(world), json={"body": body}).status_code == 422
    for kind in ("glossary", "unknown"):
        assert world.client.get(f"/api/comments/entities/{kind}/1").status_code == 422
    assert world.client.get(path(world), params={"limit": 101}).status_code == 422


def test_corrupted_ancestry_is_rejected(world: World) -> None:
    # Defend against cycles inserted by maintenance SQL; ordinary APIs never allow reparenting.
    root = post(world)
    reply = post(world, parent=root["id"])
    world.db.connection().execute(
        text("UPDATE comments SET parent_id=:child WHERE id=:root"),
        {"child": reply["id"], "root": root["id"]},
    )
    world.db.commit()
    response = world.client.post(
        path(world), json={"body": "Cannot attach", "parent_id": reply["id"]}
    )
    assert response.status_code == 409


def test_failed_edit_commit_restores_body_and_history(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even after the repository flushes, a commit failure rolls back content, revision and audit together.
    root = post(world)

    def fail() -> None:
        # Simulate a final database conflict without exposing its internal exception to the browser.
        raise IntegrityError("conflict", None, Exception("private"))

    monkeypatch.setattr(world.db, "commit", fail)
    response = world.client.patch(
        f"/api/comments/{root['id']}",
        json={"body": "Should roll back"},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 409
    assert "private" not in response.text
    world.db.expire_all()
    current = world.db.get(Comment, root["id"])
    assert (
        current is not None
        and current.body == "A question"
        and current.row_version == 1
    )
    assert (
        world.db.scalar(
            select(CommentRevision.id).where(CommentRevision.comment_id == root["id"])
        )
        is None
    )


@pytest.mark.parametrize("role", ["owner", "lead", "steward"])
def test_asset_data_domain_moderation_denies_other_and_shared_domains(
    world: World, role: str
) -> None:
    # Managed Source updates refresh the Asset domain used for comment moderation.
    update_source_system(
        world.sources["Other"].id,
        SourceSystemUpdate(data_domain_id=world.domains[1].id),
        world.db,
        world.users["admin"],
    )
    ids = []
    for name in ("Payments", "Other", "Shared"):
        response = world.client.post(
            f"/api/comments/entities/data_asset/{world.assets[name].id}",
            json={"body": "Asset governance question"},
        )
        assert response.status_code == 201
        ids.append(response.json()["id"])
    world.actor = world.users[role]
    for identity, allowed in zip(ids, (True, False, False), strict=True):
        assert (
            world.client.get(f"/api/comments/{identity}").json()["can_delete"]
            is allowed
        )
        response = world.client.request(
            "DELETE", f"/api/comments/{identity}", json={}, headers={"If-Match": '"1"'}
        )
        assert response.status_code == (200 if allowed else 403)


def test_archived_term_discussions_keep_scoped_moderation(world: World):
    # Read-only catalogue metadata must not prevent governance roles from moderating retained public comments.
    from app.business_terms.models.term import BusinessTerm

    world.actor = world.users["reader"]
    root = post(world, "business_term")
    term = world.db.get(BusinessTerm, world.targets[0]["business_term"])
    assert term is not None
    term.archived = True
    world.db.commit()
    world.actor = world.users["steward"]
    response = world.client.request(
        "DELETE", f"/api/comments/{root['id']}", headers={"If-Match": '"1"'}, json={}
    )
    assert response.status_code == 200 and response.json()["body"] is None
