"""Starter kit transaction behavior on an isolated PostgreSQL database."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.relationships.type_service as relationship_type_service
from app.activity.model import MarketplaceActivity
from app.core.dependencies import get_current_user
from app.main import app
from app.relationships.models.relationship import BusinessTermRelationship
from tests.relationships.test_relationships_mysql import World, client, make_type
from tests.relationships.test_relationships_mysql import pytestmark as mysql_marker

pytest_plugins = ("tests.relationships.test_relationships_mysql",)
pytestmark = mysql_marker

EXPECTED = [
    (
        "is_a",
        "is a kind of",
        "has subtype",
        "Indicates that the subject is a subtype or specialization of the object.",
        True,
        True,
    ),
    (
        "part_of",
        "is part of",
        "has part",
        "Indicates that the subject is a constituent part of the object.",
        True,
        True,
    ),
    (
        "derived_from",
        "is derived from",
        "is source of",
        "Indicates that the subject originates from or is based on the object.",
        False,
        False,
    ),
    (
        "related_to",
        "is related to",
        "is related to",
        "Indicates a general association between the subject and the object.",
        False,
        False,
    ),
]


def path(glossary_id: int) -> str:
    return f"/glossaries/{glossary_id}/relationship-types/starter-kit"


def rows(glossary_id: int) -> list[dict]:
    response = client.get(
        f"/glossaries/{glossary_id}/relationship-types?include_retired=true"
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_starter_exact_vocabulary_metadata_and_glossary_isolation(
    world: World, db: Session
) -> None:
    preview = client.get(path(world.glossary_a))
    assert preview.status_code == 200
    response = client.post(path(world.glossary_a))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["created_count"] == 4 and result["skipped_count"] == 0
    assert [item["key"] for item in result["results"]] == [item[0] for item in EXPECTED]
    assert all(item["outcome"] == "created" for item in result["results"])
    persisted = {row["key"]: row for row in rows(world.glossary_a)}
    for index, (key, label, inverse, description, hierarchical, acyclic) in enumerate(
        EXPECTED
    ):
        row = persisted[key]
        expected = {
            "key": key,
            "label": label,
            "inverse_label": inverse,
            "description": description,
            "hierarchical": hierarchical,
            "acyclic": acyclic,
            "allow_self": False,
        }
        assert preview.json()[index] == expected
        assert {name: row[name] for name in expected} == expected
        assert row["id"] == result["results"][index]["relationship_type_id"]
        assert row["glossary_id"] == world.glossary_a
        assert row["state"] == "active" and row["row_version"] == 1
        assert row["created_by_id"] == row["updated_by_id"] == world.owner.id
        assert row["retired_at"] is None and row["retired_by_id"] is None
        assert row["created_at"] and row["updated_at"]
    assert rows(world.glossary_b) == []
    assert client.post(path(world.glossary_b)).json()["created_count"] == 4
    assert {row["key"] for row in rows(world.glossary_b)} == set(persisted)
    assert {row["id"] for row in rows(world.glossary_b)}.isdisjoint(
        row["id"] for row in persisted.values()
    )
    # Inspect the same isolated catalogue used by the actual HTTP requests.
    with Session(db.get_bind()) as session:
        assert list(session.scalars(select(BusinessTermRelationship))) == []
        assert list(session.scalars(select(MarketplaceActivity))) == []


def test_starter_preserves_customized_and_retired_records_and_is_repeatable(
    world: World,
) -> None:
    make_type(
        world.glossary_a,
        "related_to",
        label="Custom association",
        description="Customized policy",
        inverse_label="custom inverse",
        allow_self=True,
    )
    retired = make_type(world.glossary_a, "is_a", label="Custom subtype")
    retired_response = client.post(
        f"/glossaries/{world.glossary_a}/relationship-types/{retired['id']}/retire",
        headers={"If-Match": '"1"'},
    )
    assert retired_response.status_code == 200
    before = {row["key"]: row for row in rows(world.glossary_a)}
    response = client.post(path(world.glossary_a)).json()
    assert response["created_count"] == 2 and response["skipped_count"] == 2
    outcomes = {item["key"]: item["outcome"] for item in response["results"]}
    assert outcomes["is_a"] == "existing_retired"
    assert outcomes["related_to"] == "existing_active"
    after = {row["key"]: row for row in rows(world.glossary_a)}
    for key, row in before.items():
        assert after[key] == row
    repeated = client.post(path(world.glossary_a)).json()
    assert repeated["created_count"] == 0 and repeated["skipped_count"] == 4
    assert rows(world.glossary_a) == sorted(after.values(), key=lambda row: row["key"])
    # The manual creation path remains available after installation.
    assert make_type(world.glossary_a, "custom")["key"] == "custom"


def test_starter_authorization_and_missing_glossary(world: World) -> None:
    world.act_as(world.other)
    for method in (client.get, client.post):
        assert method(path(world.glossary_a)).status_code == 403
        assert method(path(99999999)).status_code == 404
    world.act_as(world.owner)
    # Stewardship in another domain must not reveal that a private glossary exists.
    assert client.post(path(world.glossary_private)).status_code == 404
    world.act_as(world.admin)
    assert client.post(path(world.glossary_private)).json()["created_count"] == 4
    assert all(
        row["created_by_id"] == world.admin.id for row in rows(world.glossary_private)
    )
    app.dependency_overrides.pop(get_current_user)
    assert client.post(path(world.glossary_a)).status_code == 401


def test_concurrent_starter_requests_create_each_key_once(world: World) -> None:
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(
            pool.map(lambda _: client.post(path(world.glossary_a)), range(6))
        )
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses
    ]
    assert sum(response.json()["created_count"] for response in responses) == 4
    persisted = rows(world.glossary_a)
    assert len(persisted) == 4 and len({row["key"] for row in persisted}) == 4
    assert (
        len(
            {
                item["relationship_type_id"]
                for response in responses
                for item in response.json()["results"]
            }
        )
        == 4
    )


def test_expected_key_conflict_keeps_other_inserts(world: World, monkeypatch) -> None:
    existing = make_type(world.glossary_a, "part_of", label="Existing custom part")
    original = relationship_type_service.repository.list_types
    monkeypatch.setattr(
        relationship_type_service.repository,
        "list_types",
        lambda *args, **kwargs: [
            item for item in original(*args, **kwargs) if item.key != "part_of"
        ],
    )
    response = client.post(path(world.glossary_a))
    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 3
    assert response.json()["results"][1] == {
        "key": "part_of",
        "relationship_type_id": existing["id"],
        "outcome": "existing_active",
    }
    monkeypatch.undo()
    assert len(rows(world.glossary_a)) == 4
    assert (
        next(row for row in rows(world.glossary_a) if row["key"] == "part_of")
        == existing
    )


def test_client_cannot_supply_definitions_or_actor_ids(world: World) -> None:
    for payload in (
        {"created_by_id": world.other.id},
        {"glossary_id": world.glossary_b},
        {"definitions": [{"key": "malicious", "allow_self": True}]},
    ):
        assert client.post(path(world.glossary_a), json=payload).status_code == 422
    assert rows(world.glossary_a) == []


def test_manual_creation_racing_a_kit_preserves_the_winner(world: World) -> None:
    def manual():
        return client.post(
            f"/glossaries/{world.glossary_a}/relationship-types",
            json={
                "key": "is_a",
                "label": "Customized subtype",
                "description": "Custom",
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        manual_future = pool.submit(manual)
        kit_future = pool.submit(client.post, path(world.glossary_a))
        manual_response, kit_response = manual_future.result(), kit_future.result()
    assert manual_response.status_code in (201, 409), manual_response.text
    assert kit_response.status_code == 200, kit_response.text
    assert len(rows(world.glossary_a)) == 4
    subtype = next(row for row in rows(world.glossary_a) if row["key"] == "is_a")
    if manual_response.status_code == 201:
        assert subtype == manual_response.json()
        assert kit_response.json()["created_count"] == 3
    else:
        assert subtype["label"] == "is a kind of"
        assert kit_response.json()["created_count"] == 4


def test_domain_validation_error_is_clear_and_atomic(world: World, monkeypatch) -> None:
    original = relationship_type_service.create_type

    def validate(*args, **kwargs):
        if args[2].key == "part_of":
            raise HTTPException(
                status_code=422, detail="Starter semantic flags are invalid"
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(relationship_type_service, "create_type", validate)
    response = client.post(path(world.glossary_a))
    assert response.status_code == 422
    assert response.json()["detail"] == "Starter semantic flags are invalid"
    assert rows(world.glossary_a) == []


@pytest.mark.parametrize("failure", ["insert", "integrity", "commit"])
def test_unexpected_failure_rolls_back_whole_kit(
    world: World, monkeypatch, failure: str
) -> None:
    existing = make_type(world.glossary_a, "custom")
    original = relationship_type_service.create_type

    def fail_insert(*args, **kwargs):
        if args[2].key == "derived_from":
            if failure == "integrity":
                raise IntegrityError(
                    "insert", {}, RuntimeError("unexpected constraint")
                )
            raise RuntimeError("unexpected insert failure")
        return original(*args, **kwargs)

    def fail_commit(_session):
        raise RuntimeError("unexpected commit failure")

    if failure == "commit":
        monkeypatch.setattr(Session, "commit", fail_commit)
    else:
        monkeypatch.setattr(relationship_type_service, "create_type", fail_insert)
    with TestClient(app, raise_server_exceptions=False) as api:
        response = api.post(path(world.glossary_a))
    assert response.status_code == 500
    assert "unexpected" not in response.text
    assert rows(world.glossary_a) == [existing]
