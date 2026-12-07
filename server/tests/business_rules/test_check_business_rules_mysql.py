"""Check-side evidence commands preserve immutable governance on isolated PostgreSQL."""

from unittest.mock import patch

import pytest
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.business_rules import repository, service
from app.business_rules.model import BusinessRule
from app.core.database.session import engine
from app.domains.feature_scope import DomainFeatureScope
from tests.business_rules.test_business_rule_api_mysql import saved
from tests.business_rules.test_business_rule_api_mysql import targets as rule_targets
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

world = tags_world
targets = rule_targets
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database; run sequentially",
)
BASE = "/api/business-rules/checks"


@pytest.fixture(scope="module")
def mysql_catalogue():
    # Use the already migrated isolated test database; each World rolls back its own records.
    assert (engine.url.database or "").endswith("_test")
    yield engine, Config("alembic.ini")


def test_replace_is_atomic_versioned_and_preserves_other_links(world: World, targets):
    # One check can evidence several requirements; changing one leaves the others untouched.
    original = saved(world, targets)
    target = saved(
        world, targets, rule_key=targets.key + "-target", data_quality_check_ids=[]
    )
    other = saved(world, targets, rule_key=targets.key + "-other")
    check_id = targets.checks[0].id
    response = world.client.post(
        f"{BASE}/{check_id}",
        json={"source_rule_id": original["id"], "target_rule_id": target["id"]},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert {item["rule_key"] for item in items} == {
        target["rule_key"],
        other["rule_key"],
    }
    assert (
        next(item for item in items if item["rule_key"] == target["rule_key"])[
            "version"
        ]
        == 2
    )
    for rule in (original, target):
        # Historical snapshots and logical applicability remain unchanged.
        current = service.read(world.db, world.actor, rule["id"]).model_dump(
            mode="json"
        )
        historical = {
            key: value
            for key, value in rule.items()
            if key not in {"is_latest_version", "latest_version_id", "latest_version"}
        }
        assert {key: current[key] for key in historical} == historical
    latest_id, _ = repository.latest(world.db, original["rule_key"])
    latest = service.read(world.db, world.actor, latest_id)
    assert [check.id for check in latest.data_quality_checks] == [targets.checks[1].id]
    assert [entity.id for entity in latest.logical_entities] == [
        entity["id"] for entity in original["logical_entities"]
    ]


def test_unlink_preserves_history_applicability_and_unrelated_evidence(
    world: World, targets
):
    # Removing this check changes only the reviewed Rule's latest evidence snapshot.
    original = saved(world, targets)
    other = saved(world, targets, rule_key=targets.key + "-other")
    check_id = targets.checks[0].id
    response = world.client.post(
        f"{BASE}/{check_id}",
        json={"source_rule_id": original["id"], "target_rule_id": None},
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [other["id"]]
    latest_id, version = repository.latest(world.db, original["rule_key"])
    latest = service.read(world.db, world.actor, latest_id)
    assert version == 2
    assert latest.previous_version_id == original["id"]
    assert (
        latest.change_reason
        == f"Removed evidence link for Data Quality Check {check_id}"
    )
    assert [check.id for check in latest.data_quality_checks] == [targets.checks[1].id]
    assert [entity.id for entity in latest.logical_entities] == [
        entity["id"] for entity in original["logical_entities"]
    ]
    assert [attribute.id for attribute in latest.logical_attributes] == [
        attribute["id"] for attribute in original["logical_attributes"]
    ]
    historical = service.read(world.db, world.actor, original["id"])
    assert {check.id for check in historical.data_quality_checks} == {
        check.id for check in targets.checks
    }
    assert world.client.get(f"{BASE}/{targets.checks[1].id}").json()["total"] == 2


@pytest.mark.parametrize("actor", ["reader", "steward"])
def test_unlink_requires_source_domain_authority(world: World, targets, actor):
    # Read access or stewardship of another Domain cannot remove governed evidence.
    original = saved(world, targets, data_domain_id=world.domains[1].id)
    world.actor = world.users[actor]
    response = world.client.post(
        f"{BASE}/{targets.checks[0].id}",
        json={"source_rule_id": original["id"], "target_rule_id": None},
    )
    assert response.status_code == 403
    assert repository.latest(world.db, original["rule_key"])[1] == 1


def test_unlink_rejects_stale_missing_and_empty_commands(world: World, targets):
    # Every removal needs a currently linked reviewed version, never an implicit latest-version guess.
    original = saved(world, targets)
    check_id = targets.checks[0].id
    latest = world.client.post(
        f"/api/business-rules/{original['id']}/versions", json={"name": "Revised"}
    ).json()
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": original["id"], "target_rule_id": None},
        ).status_code
        == 409
    )
    assert world.client.post(f"{BASE}/{check_id}", json={}).status_code == 422
    assert (
        world.client.post(
            f"{BASE}/{check_id}", json={"target_rule_id": None}
        ).status_code
        == 422
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}", json={"source_rule_id": latest["id"]}
        ).status_code
        == 422
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": 2147483647, "target_rule_id": None},
        ).status_code
        == 404
    )
    assert (
        world.client.post(
            f"{BASE}/2147483647",
            json={"source_rule_id": latest["id"], "target_rule_id": None},
        ).status_code
        == 404
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": latest["id"], "target_rule_id": None},
        ).status_code
        == 200
    )
    # Repeating the reviewed unlink cannot create another successor or resurrect history.
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": latest["id"], "target_rule_id": None},
        ).status_code
        == 409
    )
    assert world.client.get(f"{BASE}/{check_id}").json()["total"] == 0


def test_failed_unlink_rolls_back_successor_and_evidence(world: World, targets):
    # A failed database write must leave the check linked to the same current Rule version.
    original = saved(world, targets)
    before = world.db.scalar(select(func.count()).select_from(BusinessRule))
    insert = repository.insert

    def fail(db, row, links):
        # Fail after flushing the successor so rollback also exercises its relationship writes.
        insert(db, row, links)
        raise IntegrityError("insert", {}, Exception("conflict"))

    with patch.object(repository, "insert", side_effect=fail):
        response = world.client.post(
            f"{BASE}/{targets.checks[0].id}",
            json={"source_rule_id": original["id"], "target_rule_id": None},
        )
    assert response.status_code == 409
    assert world.db.scalar(select(func.count()).select_from(BusinessRule)) == before
    assert repository.latest(world.db, original["rule_key"])[0] == original["id"]
    assert world.client.get(f"{BASE}/{targets.checks[0].id}").json()["total"] == 1


def test_unlink_requires_an_existing_current_mapping(world: World, targets):
    # An unrelated requirement cannot gain a new version from a removal that never applied to it.
    original = saved(world, targets, data_quality_check_ids=[])
    response = world.client.post(
        f"{BASE}/{targets.checks[0].id}",
        json={"source_rule_id": original["id"], "target_rule_id": None},
    )
    assert response.status_code == 409
    assert repository.latest(world.db, original["rule_key"])[1] == 1


def test_add_choices_permissions_and_latest_only(world: World, targets):
    # Readers can inspect links but cannot select or mutate requirements outside their authority.
    linked = saved(world, targets)
    target = saved(
        world, targets, rule_key=targets.key + "-choice", data_quality_check_ids=[]
    )
    check_id = targets.checks[0].id
    choices = world.client.get(
        f"{BASE}/{check_id}/choices", params={"data_domain_id": world.domains[0].id}
    ).json()
    assert {item["id"] for item in choices["items"]} == {target["id"]}
    world.actor = world.users["reader"]
    page = world.client.get(f"{BASE}/{check_id}").json()
    assert page["total"] == 1 and not page["can_link"]
    assert not page["items"][0]["can_manage"]
    assert (
        world.client.get(
            f"{BASE}/{check_id}/choices", params={"data_domain_id": world.domains[0].id}
        ).json()["total"]
        == 0
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}", json={"target_rule_id": target["id"]}
        ).status_code
        == 403
    )
    world.actor = world.users["admin"]
    response = world.client.post(
        f"{BASE}/{check_id}", json={"target_rule_id": target["id"]}
    )
    assert response.status_code == 200
    assert response.json()["total"] == 2
    # Removing a mapping in a newer Rule version cannot resurrect its historical association.
    world.client.post(
        f"/api/business-rules/{linked['id']}/versions",
        json={"data_quality_check_ids": []},
    )
    assert world.client.get(f"{BASE}/{check_id}").json()["total"] == 1


def test_conflicts_and_failed_second_insert_leave_no_partial_version(
    world: World, targets
):
    # A stale source and a competing writer must fail without detaching existing evidence.
    original = saved(world, targets)
    target = saved(
        world, targets, rule_key=targets.key + "-target", data_quality_check_ids=[]
    )
    check_id = targets.checks[0].id
    before = world.db.scalar(select(func.count()).select_from(BusinessRule))
    insert = repository.insert
    calls = 0

    def fail_second(db, row, links):
        # Fail after the first successor has actually been flushed to exercise rollback.
        nonlocal calls
        calls += 1
        if calls == 2:
            raise IntegrityError("insert", {}, Exception("conflict"))
        insert(db, row, links)

    with patch.object(repository, "insert", side_effect=fail_second):
        response = world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": original["id"], "target_rule_id": target["id"]},
        )
    assert response.status_code == 409
    assert world.db.scalar(select(func.count()).select_from(BusinessRule)) == before
    assert (
        world.client.get(f"{BASE}/{check_id}").json()["items"][0]["id"]
        == original["id"]
    )
    world.client.post(
        f"/api/business-rules/{target['id']}/versions", json={"name": "Changed"}
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": original["id"], "target_rule_id": target["id"]},
        ).status_code
        == 409
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}", json={"target_rule_id": original["id"]}
        ).status_code
        == 409
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": original["id"], "target_rule_id": original["id"]},
        ).status_code
        == 422
    )
    assert world.client.get(f"{BASE}/2147483647").status_code == 404
    assert world.client.get(f"{BASE}/{check_id}?limit=101").status_code == 422


def test_replacement_requires_both_domains_and_reviewed_source(world: World, targets):
    # Permission to manage the destination never grants authority to remove a source requirement.
    original = saved(world, targets, data_domain_id=world.domains[1].id)
    target = saved(
        world, targets, rule_key=targets.key + "-destination", data_quality_check_ids=[]
    )
    check_id = targets.checks[0].id
    world.actor = world.users["steward"]
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": original["id"], "target_rule_id": target["id"]},
        ).status_code
        == 403
    )
    assert (
        world.client.get(f"{BASE}/{check_id}").json()["items"][0]["id"]
        == original["id"]
    )
    world.actor = world.users["admin"]
    world.client.post(
        f"/api/business-rules/{original['id']}/versions",
        json={"name": "Reviewed elsewhere"},
    )
    assert (
        world.client.post(
            f"{BASE}/{check_id}",
            json={"source_rule_id": original["id"], "target_rule_id": target["id"]},
        ).status_code
        == 409
    )


def test_quality_switch_in_check_domain_keeps_existing_rule_evidence_readable(
    world: World, targets
):
    # The check's domain can be restricted even when the linked Rule's own domain permits editing.
    check = targets.checks[0]
    domain = check.asset.resolve_domain_id()
    assert domain is not None
    rule_domain = next(item.id for item in world.domains if item.id != domain)
    original = saved(world, targets, data_domain_id=rule_domain)
    world.db.add(
        DomainFeatureScope(domain_id=domain, quality_remediation_enabled=False)
    )
    world.db.flush()
    path = f"{BASE}/{check.id}"
    response = world.client.get(path)
    assert response.status_code == 200
    assert response.json()["can_link"] is False
    assert [(item["id"], item["can_manage"]) for item in response.json()["items"]] == [
        (original["id"], False)
    ]
    assert (
        world.client.post(
            path, json={"source_rule_id": original["id"], "target_rule_id": None}
        ).status_code
        == 403
    )
    assert repository.latest(world.db, original["rule_key"])[1] == 1
