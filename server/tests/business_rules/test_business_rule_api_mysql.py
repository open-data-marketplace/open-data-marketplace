"""Real Business Rule API versioning, query bounds and transactions on isolated PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord, AuditRecordSubject
from app.business_rules import repository, service
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
)
from app.business_rules.schemas import BusinessRuleCreate, BusinessRuleVersionCreate
from app.core.database.session import engine
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

world = tags_world
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an owned migrated MySQL _test database; run sequentially",
)
BASE = "/api/business-rules"


@dataclass
class Targets:
    entities: list[LogicalEntity]
    attributes: list[LogicalAttribute]
    checks: list[DataQualityCheck]
    key: str


@pytest.fixture
def targets(world: World) -> Targets:
    key = uuid4().hex
    models = [
        LogicalDataModel(
            name=f"Model {index}", code=f"M{index}-{key}", status="published"
        )
        for index in range(2)
    ]
    entities = [
        LogicalEntity(
            logical_data_model=model,
            name=f"Entity {index}",
            code=f"E{index}",
            status="published",
        )
        for index, model in enumerate(models)
    ]
    attributes = [
        LogicalAttribute(
            logical_entity=entity,
            name=f"Attribute {index}",
            code=f"A{index}",
            status="published",
        )
        for index, entity in enumerate(entities)
    ]
    checks = [
        DataQualityCheck(
            asset_id=world.assets[name].id,
            name=f"Check {index}",
            check_type="VALIDATION",
        )
        for index, name in enumerate(("Banking", "Other"))
    ]
    world.db.add_all([*models, *entities, *attributes, *checks])
    world.db.commit()
    return Targets(entities=entities, attributes=attributes, checks=checks, key=key)


def payload(world: World, targets: Targets, **changes) -> dict:
    return {
        "rule_key": targets.key,
        "name": "Customer dates",
        "code": f"BR-{targets.key}",
        "rule_type": "VALIDATION",
        "data_domain_id": world.domains[0].id,
        "description": "Date consistency requirement",
        "expression": "end >= start",
        "expression_language": "pseudo_code",
        "owner_id": world.users["owner"].id,
        "steward_id": world.users["steward"].id,
        "logical_entity_ids": [entity.id for entity in targets.entities],
        "logical_attribute_ids": [attribute.id for attribute in targets.attributes],
        "data_quality_check_ids": [check.id for check in targets.checks],
        **changes,
    }


def saved(world: World, targets: Targets, **changes) -> dict:
    response = world.client.post(BASE, json=payload(world, targets, **changes))
    assert response.status_code == 201, response.text
    return response.json()


def next_version(world: World, row: dict, **changes):
    return world.client.post(f"{BASE}/{row['id']}/versions", json=changes)


def test_creation_and_exact_historical_details_preserve_explicit_cross_model_scope(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets)
    assert first["version"] == 1 and first["previous_version_id"] is None
    assert first["created_by"]["id"] == world.actor.id
    assert first["owner"]["id"] == world.users["owner"].id
    assert first["steward"]["id"] == world.users["steward"].id
    assert first["data_domain"]["id"] == world.domains[0].id
    assert {
        entity["logical_data_model_id"] for entity in first["logical_entities"]
    } == {entity.logical_data_model_id for entity in targets.entities}
    assert {
        attribute["logical_entity_id"] for attribute in first["logical_attributes"]
    } == {entity.id for entity in targets.entities}
    assert {check["asset_id"] for check in first["data_quality_checks"]} == {
        check.asset_id for check in targets.checks
    }
    response = next_version(
        world,
        first,
        name="Revised requirement",
        owner_id=world.users["reader"].id,
        steward_id=None,
        data_domain_id=world.domains[1].id,
        status="published",
    )
    assert response.status_code == 201, response.text
    second = response.json()
    assert second["id"] != first["id"] and second["version"] == 2
    assert (
        second["previous_version_id"] == first["id"]
        and second["rule_key"] == first["rule_key"]
    )
    assert second["expression"] == first["expression"]
    assert second["steward"] is None
    assert second["owner"]["id"] == world.users["reader"].id
    assert second["data_domain"]["id"] == world.domains[1].id
    historical = world.client.get(f"{BASE}/{first['id']}").json()
    assert {
        key: historical[key]
        for key in first
        if key not in {"is_latest_version", "latest_version_id", "latest_version"}
    } == {
        key: value
        for key, value in first.items()
        if key not in {"is_latest_version", "latest_version_id", "latest_version"}
    }
    assert (
        not historical["is_latest_version"]
        and historical["latest_version_id"] == second["id"]
    )
    assert next_version(world, first, status="retired").status_code == 409
    assert world.client.get(f"{BASE}/2147483647").status_code == 404


def test_copy_replace_and_clear_links_never_rewrite_previous_associations(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets)
    second_response = next_version(
        world,
        first,
        logical_entity_ids=[],
        logical_attribute_ids=[targets.attributes[1].id],
        change_reason="Narrowed applicability",
    )
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()
    assert second["logical_entities"] == []
    assert [attribute["id"] for attribute in second["logical_attributes"]] == [
        targets.attributes[1].id
    ]
    assert second["data_quality_checks"] == first["data_quality_checks"]
    assert (
        world.client.get(f"{BASE}/{first['id']}").json()["logical_entities"]
        == first["logical_entities"]
    )
    third_response = next_version(
        world, second, data_quality_check_ids=[], status="retired"
    )
    assert third_response.status_code == 201
    assert third_response.json()["data_quality_checks"] == []
    assert third_response.json()["version"] == 3
    # Removing governed mappings does not remove physical Checks or recalculate evidence.
    assert all(
        world.db.get(DataQualityCheck, check.id) is not None for check in targets.checks
    )


def test_zero_mappings_and_attribute_only_scope_are_valid(
    world: World, targets: Targets
) -> None:
    row = saved(world, targets, logical_entity_ids=[], data_quality_check_ids=[])
    assert row["logical_entities"] == row["data_quality_checks"] == []
    assert len(row["logical_attributes"]) == 2
    assert (
        saved(
            world,
            targets,
            rule_key=uuid4().hex,
            logical_attribute_ids=[],
            logical_entity_ids=[],
            data_quality_check_ids=[],
        )["logical_attributes"]
        == []
    )


@pytest.mark.parametrize(
    "field_name",
    [
        "data_domain_id",
        "owner_id",
        "steward_id",
        "logical_entity_ids",
        "logical_attribute_ids",
        "data_quality_check_ids",
    ],
)
def test_unknown_targets_fail_before_creation_and_do_not_leave_partial_rows(
    world: World, targets: Targets, field_name: str
) -> None:
    value = [2147483647] if field_name.endswith("_ids") else 2147483647
    response = world.client.post(
        BASE, json=payload(world, targets, **{field_name: value})
    )
    assert response.status_code == 404, response.text
    assert (
        world.db.scalar(
            select(func.count(BusinessRule.id)).where(
                BusinessRule.rule_key == targets.key
            )
        )
        == 0
    )


@pytest.mark.parametrize("kind", ["model", "entity", "attribute"])
def test_unpublished_logical_target_hierarchy_cannot_be_newly_associated(
    world: World, targets: Targets, kind: str
) -> None:
    row = targets.attributes[0] if kind == "attribute" else targets.entities[0]
    if kind == "model":
        row = world.db.get(LogicalDataModel, targets.entities[0].logical_data_model_id)
    assert row is not None
    row.status = "draft"
    world.db.commit()
    assert world.client.post(BASE, json=payload(world, targets)).status_code == 404


def test_omitted_historical_relationships_can_be_copied_after_retirement(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets)
    targets.attributes[0].status = "retired"
    world.db.commit()
    second = next_version(world, first, status="published")
    assert second.status_code == 201, second.text
    assert second.json()["logical_attributes"] == first["logical_attributes"]


@pytest.mark.parametrize("role", ["owner", "lead", "steward"])
def test_exact_domain_governance_and_destination_authorization(
    world: World, targets: Targets, role: str
) -> None:
    world.actor = world.users[role]
    first = saved(world, targets)
    assert next_version(world, first, status="published").status_code == 201
    latest = world.client.get(BASE, params={"search": targets.key}).json()["items"][0]
    assert (
        next_version(world, latest, data_domain_id=world.domains[1].id).status_code
        == 403
    )
    # Parent responsibility does not automatically extend into the child Domain.
    assert (
        world.client.post(
            BASE,
            json=payload(
                world, targets, rule_key=uuid4().hex, data_domain_id=world.domains[2].id
            ),
        ).status_code
        == 403
    )


@pytest.mark.parametrize("role", ["reader", "custodian"])
def test_shared_reads_do_not_grant_governance_to_metadata_owners_or_asset_custodians(
    world: World, targets: Targets, role: str
) -> None:
    first = saved(world, targets, owner_id=world.users[role].id)
    world.actor = world.users[role]
    assert world.client.get(f"{BASE}/{first['id']}").status_code == 200
    assert world.client.get(BASE).status_code == 200
    assert world.client.get(f"{BASE}/{first['id']}/versions").status_code == 200
    assert next_version(world, first, status="published").status_code == 403
    assert (
        world.client.post(
            BASE, json=payload(world, targets, rule_key=uuid4().hex)
        ).status_code
        == 403
    )


def test_disabled_people_cannot_be_newly_assigned_but_historical_assignments_survive(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets)
    person = world.users["reader"]
    person.is_disabled = True
    world.db.commit()
    assert next_version(world, first, owner_id=person.id).status_code == 422
    assert (
        world.client.post(
            BASE,
            json=payload(world, targets, rule_key=uuid4().hex, steward_id=person.id),
        ).status_code
        == 422
    )
    world.users["owner"].is_disabled = True
    world.db.commit()
    assert next_version(world, first, status="published").status_code == 201


def test_duplicate_key_uses_mysql_identity_collation_and_never_changes_history(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets, rule_key="Rule-" + targets.key)
    duplicate = world.client.post(
        BASE, json=payload(world, targets, rule_key=first["rule_key"].upper())
    )
    assert duplicate.status_code == 409
    assert world.client.get(f"{BASE}/{first['id']}/versions").json()["total"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "Customer dates"},
        {"change_reason": "Notes only"},
        {"description": "Date consistency requirement"},
    ],
)
def test_noop_does_not_create_a_version(
    world: World, targets: Targets, changes: dict
) -> None:
    first = saved(world, targets)
    response = next_version(world, first, **changes)
    assert response.status_code == 422
    assert world.client.get(f"{BASE}/{first['id']}/versions").json()["total"] == 1


def test_latest_filters_search_paging_sort_and_counts_are_consistent(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets, name="Zulu", status="draft")
    response = next_version(
        world, first, status="published", severity="high", name="Alpha"
    )
    assert response.status_code == 201, response.text
    latest = response.json()
    other = saved(
        world,
        targets,
        rule_key="other-" + targets.key,
        name="Beta",
        code="SECOND",
        logical_entity_ids=[],
        logical_attribute_ids=[],
        data_quality_check_ids=[],
    )
    page = world.client.get(BASE, params={"search": targets.key, "limit": 1}).json()
    assert page["total"] == 2 and [row["id"] for row in page["items"]] == [latest["id"]]
    assert page["items"][0]["logical_entity_count"] == 2
    assert page["items"][0]["logical_attribute_count"] == 2
    assert page["items"][0]["data_quality_check_count"] == 2
    assert page["items"][0]["data_domain_name"] == world.domains[0].name
    assert page["items"][0]["owner_name"]
    assert "expression" not in page["items"][0]
    page2 = world.client.get(
        BASE, params={"search": targets.key, "offset": 1, "limit": 1}
    ).json()
    assert page2["total"] == 2 and [row["id"] for row in page2["items"]] == [
        other["id"]
    ]
    for filters, expected in [
        ({"status": "draft"}, [other["id"]]),
        ({"status": "published"}, [latest["id"]]),
        ({"severity": "high"}, [latest["id"]]),
        ({"rule_type": "OTHER"}, []),
        ({"rule_type": "VALIDATION"}, [latest["id"], other["id"]]),
        ({"data_domain_id": world.domains[1].id}, []),
        ({"owner_id": world.users["reader"].id}, []),
        ({"steward_id": world.users["steward"].id}, [latest["id"], other["id"]]),
        ({"sort_direction": "desc"}, [other["id"], latest["id"]]),
    ]:
        result = world.client.get(
            BASE, params={"search": targets.key, **filters}
        ).json()
        assert [row["id"] for row in result["items"]] == expected
    for search in ("Alpha", latest["code"], "consistency requirement"):
        assert (
            world.client.get(
                BASE, params={"search": search, "status": "published"}
            ).json()["total"]
            == 1
        )
    assert world.client.get(BASE, params={"search": "%_"}).json()["total"] == 0


def test_history_has_only_this_rule_and_is_bounded_newest_first(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets)
    second = next_version(
        world, first, status="published", change_reason="Approved definition"
    ).json()
    world.actor = world.users["owner"]
    third_response = next_version(
        world, second, status="retired", change_reason="Superseded policy"
    )
    assert third_response.status_code == 201, third_response.text
    third = third_response.json()
    saved(world, targets, rule_key=uuid4().hex)
    history = world.client.get(
        f"{BASE}/{first['id']}/versions", params={"limit": 2}
    ).json()
    assert history["total"] == 3
    assert [row["version"] for row in history["items"]] == [3, 2]
    assert history["items"][0]["created_by"]["id"] == world.actor.id
    assert history["items"][0]["change_reason"] == "Superseded policy"
    assert history["items"][0]["previous_version_id"] == second["id"]
    assert (
        "expression" not in history["items"][0]
        and "logical_entities" not in history["items"][0]
    )
    tail = world.client.get(
        f"{BASE}/{third['id']}/versions", params={"offset": 2}
    ).json()
    assert [row["id"] for row in tail["items"]] == [first["id"]]


def test_overview_filters_latest_before_status_domain_and_independent_links(
    world: World, targets: Targets
) -> None:
    first = saved(world, targets, status="published")
    response = next_version(
        world,
        first,
        status="draft",
        data_domain_id=world.domains[1].id,
        logical_entity_ids=[],
        data_quality_check_ids=[],
    )
    assert response.status_code == 201, response.text
    latest = response.json()
    for filters in (
        {"status": "published"},
        {"data_domain_id": world.domains[0].id},
        {"has_logical_entities": True},
        {"has_data_quality_checks": True},
        {"has_logical_attributes": False},
    ):
        page = world.client.get(BASE, params={"search": targets.key, **filters}).json()
        assert page["items"] == [] and page["summary"]["rule_count"] == 0
    page = world.client.get(
        BASE,
        params={
            "search": targets.key,
            "status": "draft",
            "data_domain_id": world.domains[1].id,
            "has_logical_entities": False,
            "has_logical_attributes": True,
            "has_data_quality_checks": False,
        },
    ).json()
    assert [row["id"] for row in page["items"]] == [latest["id"]]
    assert page["items"][0]["logical_entity_count"] == 0
    assert page["items"][0]["logical_attribute_count"] == 2
    assert page["summary"] == {
        "rule_count": 1,
        "domain_count": 1,
        "linked_check_rule_count": 0,
    }


def test_filtered_summary_is_complete_across_pages_and_has_no_join_multiplication(
    world: World, targets: Targets
) -> None:
    saved(world, targets)
    saved(
        world,
        targets,
        rule_key="second-" + targets.key,
        data_domain_id=world.domains[1].id,
        logical_entity_ids=[],
        logical_attribute_ids=[],
        data_quality_check_ids=[],
    )
    pages = [
        world.client.get(
            BASE, params={"search": targets.key, "limit": 1, "offset": offset}
        ).json()
        for offset in (0, 1)
    ]
    assert (
        pages[0]["summary"]
        == pages[1]["summary"]
        == {
            "rule_count": 2,
            "domain_count": 2,
            "linked_check_rule_count": 1,
        }
    )
    assert pages[0]["total"] == pages[1]["total"] == 2
    linked = world.client.get(
        BASE, params={"search": targets.key, "has_data_quality_checks": True}
    ).json()
    assert linked["summary"] == {
        "rule_count": 1,
        "domain_count": 1,
        "linked_check_rule_count": 1,
    }
    assert len(linked["items"]) == 1
    assert linked["items"][0]["logical_entity_count"] == 2


def test_unpublished_logical_metadata_is_not_disclosed_by_counts_or_filters(
    world: World, targets: Targets
) -> None:
    saved(world, targets)
    for entity in targets.entities:
        entity.status = "retired"
    world.db.commit()
    page = world.client.get(BASE, params={"search": targets.key}).json()
    assert page["items"][0]["logical_entity_count"] == 0
    assert page["items"][0]["logical_attribute_count"] == 0
    for field in ("has_logical_entities", "has_logical_attributes"):
        linked = world.client.get(
            BASE, params={"search": targets.key, field: True}
        ).json()
        unlinked = world.client.get(
            BASE, params={"search": targets.key, field: False}
        ).json()
        assert linked["total"] == 0 and unlinked["total"] == 1
    # Check reads are shared across Domains; private Glossary restrictions grant no Rule authority.
    assert page["items"][0]["data_quality_check_count"] == 2


@pytest.mark.parametrize("operation", ["create", "version"])
def test_midway_failure_rolls_back_snapshot_links_and_audit_atomically(
    world: World, targets: Targets, operation: str
) -> None:
    first = saved(world, targets) if operation == "version" else None
    original = repository.insert

    def fail(db, row, links):
        original(db, row, links)
        raise IntegrityError("simulated reference race", {}, Exception("private"))

    with patch.object(repository, "insert", fail):
        response = (
            next_version(world, first, status="published")
            if first
            else world.client.post(BASE, json=payload(world, targets))
        )
    assert response.status_code == 409
    expected = 1 if first else 0
    assert (
        world.db.scalar(
            select(func.count(BusinessRule.id)).where(
                BusinessRule.rule_key == targets.key
            )
        )
        == expected
    )
    for model in (
        BusinessRuleLogicalEntity,
        BusinessRuleLogicalAttribute,
        BusinessRuleDataQualityCheck,
    ):
        count = world.db.scalar(
            select(func.count(model.id))
            .join(BusinessRule)
            .where(BusinessRule.rule_key == targets.key)
        )
        assert count == 2 * expected
    receipts = list(
        world.db.scalars(
            select(AuditRecord).where(AuditRecord.object_type == "business_rule")
        )
    )
    assert len(receipts) == expected


def test_governed_audit_references_domain_and_retains_no_expression_content(
    world: World, targets: Targets
) -> None:
    row = saved(world, targets)
    receipts = list(
        world.db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "business_rule",
                AuditRecord.object_id == str(row["id"]),
            )
        )
    )
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt.data_domain_id == row["data_domain"]["id"]
    assert row["expression"] not in str(receipt.changes)
    assert row["description"] not in str(receipt.changes)
    subjects = list(
        world.db.scalars(
            select(AuditRecordSubject).where(
                AuditRecordSubject.audit_record_id == receipt.id
            )
        )
    )
    assert any(
        subject.subject_type == "data_domain"
        and subject.subject_id == str(world.domains[0].id)
        for subject in subjects
    )


def test_read_query_count_is_constant_for_page_and_detail_size(
    world: World, targets: Targets
) -> None:
    row = saved(world, targets)
    saved(world, targets, rule_key="other-" + targets.key)
    selects = []

    def capture(_conn, _cursor, sql, _params, _context, _many):
        if sql.lstrip().upper().startswith("SELECT"):
            selects.append(sql)

    connection = world.db.connection()
    event.listen(connection, "before_cursor_execute", capture)
    try:
        for limit in (1, 100):
            selects.clear()
            assert (
                world.client.get(
                    BASE, params={"search": targets.key, "limit": limit}
                ).status_code
                == 200
            )
            assert len(selects) == 3
        selects.clear()
        assert world.client.get(f"{BASE}/{row['id']}").status_code == 200
        assert len(selects) == 5
        selects.clear()
        assert world.client.get(f"{BASE}/{row['id']}/versions").status_code == 200
        assert len(selects) == 3
    finally:
        event.remove(connection, "before_cursor_execute", capture)


def test_delete_draft_history_cleans_links_and_keeps_targets_and_audit(
    world: World, targets: Targets
) -> None:
    # Draft history is removable as one transaction; governed targets and audit receipts are retained.
    first = saved(world, targets)
    second = next_version(world, first, name="Revised draft").json()
    page = world.client.get(BASE, params={"search": targets.key}).json()
    assert page["items"][0]["can_delete"] is True
    assert world.client.delete(f"{BASE}/{first['id']}").status_code == 409
    response = world.client.delete(f"{BASE}/{second['id']}")
    assert response.status_code == 204, response.text
    world.db.expire_all()
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(BusinessRule)
            .where(BusinessRule.rule_key == targets.key)
        )
        == 0
    )
    for model, _ in repository.LINK_MODELS.values():
        assert (
            world.db.scalar(
                select(func.count())
                .select_from(model)
                .where(model.business_rule_id.in_([first["id"], second["id"]]))
            )
            == 0
        )
    for entity in targets.entities:
        assert world.db.get(LogicalEntity, entity.id) is not None
    for check in targets.checks:
        assert world.db.get(DataQualityCheck, check.id) is not None
    assert world.client.get(f"{BASE}/{first['id']}").status_code == 404
    assert world.client.get(BASE, params={"search": targets.key}).json()["total"] == 0
    receipts = world.db.scalar(
        select(func.count())
        .select_from(AuditRecord)
        .where(
            AuditRecord.user_id == world.actor.id,
            AuditRecord.object_type == "business_rule",
            AuditRecord.operation == "DELETE",
        )
    )
    assert receipts is not None and receipts > 0


def test_delete_preserves_previously_published_history(
    world: World, targets: Targets
) -> None:
    # Retiring or redrafting an approved requirement never makes its published evidence deletable.
    first = saved(world, targets, status="published")
    second = next_version(world, first, status="draft").json()
    page = world.client.get(BASE, params={"search": targets.key}).json()
    assert page["items"][0]["can_delete"] is False
    assert world.client.delete(f"{BASE}/{second['id']}").status_code == 409
    assert world.client.get(f"{BASE}/{first['id']}").json()["status"] == "published"
    assert world.client.get(f"{BASE}/{second['id']}/versions").json()["total"] == 2


def test_delete_eligibility_requires_management_of_every_historical_domain(
    world: World, targets: Targets
) -> None:
    # Today's Domain authority cannot erase a draft snapshot owned by a different Domain.
    first = saved(world, targets)
    second = next_version(world, first, data_domain_id=world.domains[1].id).json()
    actor = world.users["reader"]
    world.db.add(
        UserDomainResponsibility(
            user_id=actor.id, domain_id=world.domains[1].id, role="steward"
        )
    )
    world.db.commit()
    world.db.expire(actor)
    world.actor = actor
    page = world.client.get(BASE, params={"search": targets.key}).json()
    assert page["items"][0]["can_delete"] is False
    assert world.client.delete(f"{BASE}/{second['id']}").status_code == 403
    world.db.add(
        UserDomainResponsibility(
            user_id=actor.id, domain_id=world.domains[0].id, role="steward"
        )
    )
    world.db.commit()
    world.db.expire(actor)
    page = world.client.get(BASE, params={"search": targets.key}).json()
    assert page["items"][0]["can_delete"] is True
    assert world.client.delete(f"{BASE}/{second['id']}").status_code == 204


def test_delete_draft_history_failure_rolls_back_every_removed_link(
    world: World, targets: Targets
) -> None:
    # A late failure cannot leave a surviving Rule without its applicability.
    first = saved(world, targets)
    second = next_version(world, first, name="Revised draft").json()
    original = repository.delete_history

    def fail(db: Session, rows: list[BusinessRule]) -> None:
        original(db, rows)
        raise IntegrityError("private SQL", {}, Exception("reference changed"))

    with patch.object(repository, "delete_history", fail):
        response = world.client.delete(f"{BASE}/{second['id']}")
    assert response.status_code == 409
    for identity in (first["id"], second["id"]):
        detail = world.client.get(f"{BASE}/{identity}").json()
        assert len(detail["logical_entities"]) == len(targets.entities)
        assert len(detail["logical_attributes"]) == len(targets.attributes)
        assert len(detail["data_quality_checks"]) == len(targets.checks)


def test_concurrent_requests_from_same_source_cannot_branch(mysql_catalogue) -> None:
    catalogue, _ = mysql_catalogue
    with Session(catalogue, expire_on_commit=False) as db:
        actor = User(
            username=uuid4().hex,
            password="not-a-real-secret",
            email="rule@example.test",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name="Concurrent rules",
            description="Concurrency test",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.commit()
        first = service.create(
            db,
            actor,
            BusinessRuleCreate(
                rule_key=uuid4().hex,
                name="Concurrent",
                code="CONCURRENT",
                rule_type="VALIDATION",
                data_domain_id=domain.id,
            ),
        )
        actor_id, source_id = actor.id, first.id
    barrier = Barrier(2)
    original = repository.get

    def synchronize(db, identity, *, lock=False):
        if lock:
            barrier.wait(timeout=10)
        return original(db, identity, lock=lock)

    def write(status):
        with Session(catalogue) as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            try:
                return service.create_version(
                    db, actor, source_id, BusinessRuleVersionCreate(status=status)
                ).version
            except HTTPException as error:
                return error.status_code

    with (
        patch.object(repository, "get", synchronize),
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        results = list(executor.map(write, ["published", "retired"]))
    assert sorted(results) == [2, 409]
    with Session(catalogue) as db:
        versions = db.scalars(
            select(BusinessRule)
            .where(BusinessRule.rule_key == first.rule_key)
            .order_by(BusinessRule.version)
        ).all()
        assert [row.version for row in versions] == [1, 2]
        assert versions[1].previous_version_id == source_id


@pytest.mark.parametrize("role", ["owner", "lead", "steward", "reader", "admin"])
def test_editor_domains_use_exact_current_responsibilities(
    world: World, role: str
) -> None:
    # Browsing a child or unrelated domain does not authorize selecting it for a rule.
    world.actor = world.users[role]
    response = world.client.get(f"{BASE}/management-domains")
    assert response.status_code == 200
    expected = (
        world.domains
        if role == "admin"
        else world.domains[:1]
        if role != "reader"
        else []
    )
    expected_ids = (
        set(world.db.scalars(select(Domain.id)))
        if role == "admin"
        else {domain.id for domain in expected}
    )
    assert {item["id"] for item in response.json()} == expected_ids
    assert len(world.client.get("/api/domains").json()) >= len(world.domains)


def test_multiple_assignments_form_a_union_without_duplicate_domains(
    world: World,
) -> None:
    # Different responsibilities accumulate authority; multiple roles in one domain yield one choice.
    world.actor = world.users["steward"]
    world.db.add_all(
        [
            UserDomainResponsibility(
                user_id=world.actor.id,
                domain_id=world.domains[0].id,
                role="lead_data_steward",
            ),
            UserDomainResponsibility(
                user_id=world.actor.id,
                domain_id=world.domains[1].id,
                role="data_domain_owner",
            ),
        ]
    )
    world.db.commit()
    choices = world.client.get(f"{BASE}/management-domains").json()
    assert len(choices) == 2
    assert {item["id"] for item in choices} == {
        domain.id for domain in world.domains[:2]
    }


@pytest.mark.parametrize("operation", ["create", "edit", "move"])
def test_revoked_assignment_is_rechecked_before_saving(
    world: World, targets: Targets, operation: str
) -> None:
    # An earlier lookup and open snapshot cannot preserve a revoked source or destination grant.
    world.actor = world.users["steward"]
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id, domain_id=world.domains[1].id, role="steward"
        )
    )
    world.db.commit()
    first = saved(world, targets)
    assert len(world.client.get(f"{BASE}/management-domains").json()) == 2
    revoked = world.domains[1 if operation == "move" else 0].id
    world.db.execute(
        delete(UserDomainResponsibility).where(
            UserDomainResponsibility.user_id == world.actor.id,
            UserDomainResponsibility.domain_id == revoked,
        )
    )
    world.db.commit()
    if operation == "create":
        response = world.client.post(
            BASE, json=payload(world, targets, rule_key=uuid4().hex)
        )
    else:
        changes = (
            {"data_domain_id": revoked} if operation == "move" else {"name": "Changed"}
        )
        response = next_version(world, first, **changes)
    assert response.status_code == 403
    assert (
        world.db.scalar(
            select(func.count(BusinessRule.id)).where(
                BusinessRule.rule_key == targets.key
            )
        )
        == 1
    )
    assert (
        world.client.get(f"{BASE}/{first['id']}").json()["data_domain"]["id"]
        == first["data_domain"]["id"]
    )


@pytest.mark.parametrize("kind", ["entities", "attributes", "checks"])
def test_relationship_lookup_is_bounded_searchable_and_has_context(
    world: World, targets: Targets, kind: str
) -> None:
    # Relationship choices share save-time visibility and identify their model or physical evidence.
    response = world.client.get(f"{BASE}/lookups/{kind}", params={"limit": 1})
    assert response.status_code == 200, response.text
    page = response.json()
    assert len(page["items"]) == 1 and page["total"] == 2
    assert page["items"][0]["context"]
    second = world.client.get(
        f"{BASE}/lookups/{kind}", params={"limit": 1, "offset": 1}
    ).json()
    assert second["items"][0]["id"] != page["items"][0]["id"]
    assert (
        world.client.get(
            f"{BASE}/lookups/{kind}", params={"search": "no-such-choice"}
        ).json()["total"]
        == 0
    )
    if kind != "checks":
        targets.entities[0].status = "draft"
        world.db.commit()
        assert world.client.get(f"{BASE}/lookups/{kind}").json()["total"] == 1
    assert (
        world.client.get(f"{BASE}/lookups/{kind}", params={"limit": 101}).status_code
        == 422
    )


def test_global_steward_label_does_not_grant_business_rule_management(
    world: World, targets: Targets
) -> None:
    # Platform reporting authority is separate from exact-domain governance assignments.
    world.actor = world.users["reader"]
    world.actor.role = "central_data_steward"
    world.db.commit()
    assert world.client.get(f"{BASE}/management-domains").json() == []
    assert world.client.post(BASE, json=payload(world, targets)).status_code == 403


def test_multiple_exact_domains_filter_latest_rules_before_summary_and_paging(
    world: World, targets: Targets
) -> None:
    # Domain membership is an OR choice, while latest-version visibility and other filters remain unchanged.
    first = saved(world, targets, rule_key="multi-first-" + targets.key)
    second = saved(
        world,
        targets,
        rule_key="multi-second-" + targets.key,
        data_domain_id=world.domains[1].id,
    )
    result = world.client.get(
        BASE,
        params={
            "search": targets.key,
            "data_domain_ids": [world.domains[0].id, world.domains[1].id],
            "limit": 1,
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["total"] == 2
    assert result.json()["summary"]["domain_count"] == 2
    exact = world.client.get(
        BASE, params={"search": targets.key, "data_domain_ids": [world.domains[0].id]}
    )
    assert [row["id"] for row in exact.json()["items"]] == [first["id"]]
    assert second["id"] != first["id"]
    assert world.client.get(BASE, params={"data_domain_ids": [-1]}).status_code == 422
