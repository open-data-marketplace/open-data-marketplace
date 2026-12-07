"""Business Rule schema, service and HTTP contracts without a substitute database."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from psycopg.errors import DeadlockDetected
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.business_rules import repository, service
from app.business_rules.model import BusinessRule
from app.business_rules.router import router
from app.business_rules.schemas import (
    BusinessRuleCreate,
    BusinessRuleFilters,
    BusinessRuleSummary,
    BusinessRuleVersionCreate,
)
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.users.model import User

PAYLOAD = {
    "rule_key": "CUSTOMER-DATES",
    "name": "Dates must be consistent",
    "code": "BR-DATES",
    "rule_type": "VALIDATION",
    "data_domain_id": 1,
}
BASE = "/api/business-rules"


@pytest.mark.parametrize("command", [BusinessRuleCreate, BusinessRuleVersionCreate])
@pytest.mark.parametrize(
    "name",
    [
        "id",
        "version",
        "previous_version_id",
        "created_by_id",
        "created_at",
        "updated_at",
        "row_version",
        "unexpected",
    ],
)
def test_server_controlled_inputs_are_rejected(command, name: str) -> None:
    body = PAYLOAD if command is BusinessRuleCreate else {"name": "New name"}
    with pytest.raises(ValidationError):
        command.model_validate({**body, name: 1})


@pytest.mark.parametrize("name", ["rule_key", "name", "code"])
@pytest.mark.parametrize("value", ["", "  ", None])
def test_required_names_are_nonblank(name: str, value) -> None:
    with pytest.raises(ValidationError):
        BusinessRuleCreate.model_validate({**PAYLOAD, name: value})


@pytest.mark.parametrize(
    "name,values",
    [
        ("data_domain_id", [None, 0, -1, 2147483648]),
        ("status", ["DRAFT", "approved", None]),
        ("severity", ["HIGH", "urgent", None]),
        ("rule_type", ["validation", "invalid", None]),
    ],
)
def test_controlled_values_and_positive_identity(name: str, values: list) -> None:
    for value in values:
        with pytest.raises(ValidationError):
            BusinessRuleCreate.model_validate({**PAYLOAD, name: value})


@pytest.mark.parametrize("name", list(repository.LINK_MODELS))
@pytest.mark.parametrize(
    "value", [[1, 1], [0], [-1], [2147483648], None, list(range(1, 1002))]
)
def test_relationship_inputs_are_explicit_unique_bounded_positive_sets(
    name: str, value
) -> None:
    with pytest.raises(ValidationError):
        BusinessRuleCreate.model_validate({**PAYLOAD, name: value})
    with pytest.raises(ValidationError):
        BusinessRuleVersionCreate.model_validate({name: value})


def test_omitted_null_and_empty_update_semantics() -> None:
    assert (
        BusinessRuleCreate.model_validate({**PAYLOAD, "name": "  Dates  "}).name
        == "Dates"
    )
    assert BusinessRuleVersionCreate(owner_id=None).model_dump(exclude_unset=True) == {
        "owner_id": None
    }
    assert BusinessRuleVersionCreate(logical_entity_ids=[]).model_dump(
        exclude_unset=True
    ) == {"logical_entity_ids": []}
    with pytest.raises(ValidationError):
        BusinessRuleVersionCreate()
    with pytest.raises(ValidationError):
        BusinessRuleVersionCreate.model_validate({"rule_key": "OTHER"})
    for name in ("name", "code", "rule_type", "status", "severity", "data_domain_id"):
        with pytest.raises(ValidationError):
            BusinessRuleVersionCreate.model_validate({name: None})


@pytest.mark.parametrize(
    "filters",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"sort_by": "expression"},
        {"sort_direction": "sideways"},
        {"data_domain_id": 0},
        {"search": "x" * 256},
        {"unknown": True},
    ],
)
def test_list_query_is_bounded_and_whitelisted(filters: dict) -> None:
    with pytest.raises(ValidationError):
        BusinessRuleFilters.model_validate(filters)


def test_latest_selection_is_functional_and_filtering_is_outside_the_aggregate() -> (
    None
):
    statement = repository.latest_statement(
        BusinessRuleFilters(
            search="literal_%",
            status="draft",
            rule_type="VALIDATION",
            severity="high",
            data_domain_id=2,
            owner_id=3,
            steward_id=4,
        )
    )
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "max(business_rule.version)" in sql
    assert "max(business_rule.id)" not in sql
    assert "GROUP BY business_rule.rule_key" in sql
    assert "business_rule.version = anon_1.version" in sql
    assert sql.index("GROUP BY") < sql.index("WHERE")
    assert "literal/_/%" in compiled.params.values()
    for field_name in (
        "status",
        "rule_type",
        "severity",
        "data_domain_id",
        "owner_id",
        "steward_id",
    ):
        assert f"business_rule.{field_name} =" in sql


def test_repository_page_and_counts_are_two_selects_without_row_multiplication() -> (
    None
):
    db = MagicMock(spec=Session)
    db.execute.return_value.mappings.return_value.one.return_value = {
        "rule_count": 20,
        "domain_count": 2,
        "linked_check_rule_count": 7,
    }
    db.execute.return_value.all.return_value = []
    rows, total, summary = repository.list_rules(
        db, BusinessRuleFilters(offset=5, limit=10)
    )
    assert rows == [] and total == 20
    assert summary.domain_count == 2 and summary.linked_check_rule_count == 7
    db.scalar.assert_not_called()
    assert db.execute.call_count == 2
    compiled = db.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert sql.count("SELECT count(") == 3
    for table in (
        "business_rule_logical_entity",
        "business_rule_logical_attribute",
        "business_rule_data_quality_check",
    ):
        assert f"{table}.business_rule_id = business_rule.id" in sql
        assert f"JOIN {table}" not in sql
    assert "business_rule.expression," not in sql
    assert "ORDER BY business_rule.name ASC, business_rule.id" in sql
    assert (
        "LIMIT" in sql
        and 5 in compiled.params.values()
        and 10 in compiled.params.values()
    )


@pytest.mark.parametrize(
    "field,table",
    [
        ("has_logical_entities", "business_rule_logical_entity"),
        ("has_logical_attributes", "business_rule_logical_attribute"),
        ("has_data_quality_checks", "business_rule_data_quality_check"),
    ],
)
@pytest.mark.parametrize("value", [True, False])
def test_presence_filters_use_independent_visible_exists_after_latest(
    field, table, value
):
    sql = str(
        repository.latest_statement(
            BusinessRuleFilters.model_validate({field: value})
        ).compile(dialect=postgresql.dialect())
    )
    assert ("NOT (EXISTS" if not value else "EXISTS") in sql
    assert f"{table}.business_rule_id = business_rule.id" in sql
    assert sql.index("GROUP BY business_rule.rule_key") < sql.index("WHERE")
    if field != "has_data_quality_checks":
        assert "logical_data_model.status =" in sql and "logical_entity.status =" in sql
    if field == "has_logical_attributes":
        assert "logical_attribute.status =" in sql
        assert "business_rule_logical_entity" not in sql


def test_locking_queries_are_current_reads_and_do_not_lock_summary_joins() -> None:
    db = MagicMock(spec=Session)
    repository.get(db, 9, lock=True)
    sql = str(db.scalar.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql and "JOIN users" not in sql and "JOIN domain" not in sql
    db.execute.return_value.one.return_value = (10, 2)
    assert repository.latest(db, "KEY", lock=True) == (10, 2)
    sql = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "ORDER BY business_rule.version DESC" in sql
    assert "FOR UPDATE" in sql and "LIMIT" in sql


@dataclass
class UnitWorld:
    """Repository collaborators are isolated; MySQL tests prove real persistence."""

    db: MagicMock
    actor: User
    domains: dict[int, Domain]
    rows: dict[int, BusinessRule] = field(default_factory=dict)
    links: dict[int, dict[str, list[int]]] = field(default_factory=dict)


@pytest.fixture
def unit_world(monkeypatch: pytest.MonkeyPatch) -> UnitWorld:
    # This fake store isolates Rule versioning and authority; real PostgreSQL tests cover contribution denials.
    monkeypatch.setattr(service, "require_contribution", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        service, "require_resource_contribution", lambda *args, **kwargs: None
    )
    db = MagicMock(spec=Session)
    actor = User(
        id=7, username="author", firstname="Ada", lastname="Author", role="admin"
    )
    domains = {
        identity: Domain(id=identity, name=f"Domain {identity}", functional_owner_id=7)
        for identity in (1, 2)
    }
    world = UnitWorld(db=db, actor=actor, domains=domains)
    db.get.side_effect = lambda model, identity: (
        domains.get(identity) if model is Domain else actor
    )
    db.scalar.return_value = None
    db.execute.return_value.all.return_value = [(7, False)]
    monkeypatch.setattr(service, "set_audit_actor", MagicMock())
    monkeypatch.setattr(
        service.policy, "can_manage_catalog_domain", lambda *_args: True
    )
    monkeypatch.setattr(
        repository, "get", lambda _db, identity, **_kwargs: world.rows.get(identity)
    )
    monkeypatch.setattr(
        repository,
        "latest",
        lambda _db, key, **_kwargs: max(
            (
                (row.id, row.version)
                for row in world.rows.values()
                if row.rule_key == key
            ),
            key=lambda pair: pair[1],
        ),
    )
    monkeypatch.setattr(
        repository, "link_ids", lambda _db, identity: world.links[identity]
    )
    monkeypatch.setattr(
        repository, "reference_ids", lambda _db, _name, identities: set(identities)
    )
    monkeypatch.setattr(repository, "direct_relationships", lambda *_args: ([], [], []))
    monkeypatch.setattr(
        repository,
        "deletion_history",
        lambda _db, key: sorted(
            (row for row in world.rows.values() if row.rule_key == key),
            key=lambda row: row.version,
            reverse=True,
        ),
    )

    def delete_history(_db, rows: list[BusinessRule]) -> None:
        # Fake removal models identity disappearance; real MySQL tests prove restrictive link cleanup.
        for row in rows:
            world.rows.pop(row.id)
            world.links.pop(row.id)

    monkeypatch.setattr(repository, "delete_history", delete_history)

    def insert(_db, row: BusinessRule, links: dict[str, list[int]]) -> None:
        row.id = len(world.rows) + 1
        row.data_domain = domains[row.data_domain_id]
        row.created_by = actor
        row.owner = actor if row.owner_id else None
        row.steward = actor if row.steward_id else None
        world.rows[row.id] = row
        world.links[row.id] = links

    monkeypatch.setattr(repository, "insert", insert)
    return world


def saved(world: UnitWorld, **changes) -> BusinessRule:
    result = service.create(
        world.db, world.actor, BusinessRuleCreate.model_validate({**PAYLOAD, **changes})
    )
    return world.rows[result.id]


def test_create_attributes_are_server_assigned_and_optional_checks_remain_empty(
    unit_world: UnitWorld,
) -> None:
    row = saved(unit_world)
    assert row.version == 1 and row.previous_version_id is None
    assert row.created_by_id == unit_world.actor.id
    assert row.status == "draft" and row.severity == "medium"
    assert all(not identities for identities in unit_world.links[row.id].values())
    unit_world.db.commit.assert_called_once()
    service.set_audit_actor.assert_called_once_with(unit_world.db, unit_world.actor)


def test_edit_inserts_complete_snapshot_and_never_changes_the_source(
    unit_world: UnitWorld,
) -> None:
    first = saved(
        unit_world,
        owner_id=7,
        steward_id=7,
        expression="end >= start",
        logical_entity_ids=[8],
        logical_attribute_ids=[9],
        data_quality_check_ids=[10],
    )
    snapshot = {name: getattr(first, name) for name in service.SNAPSHOT_FIELDS}
    result = service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(
            name="New requirement",
            data_domain_id=2,
            owner_id=None,
            status="published",
            code="REVISED-CODE",
        ),
    )
    second = unit_world.rows[result.id]
    assert second.id != first.id and second.version == 2
    assert second.previous_version_id == first.id and second.rule_key == first.rule_key
    assert second.data_domain_id == 2 and first.data_domain_id == 1
    assert second.owner_id is None and second.steward_id == 7
    assert second.expression == first.expression and second.status == "published"
    assert second.code == "REVISED-CODE"
    assert {name: getattr(first, name) for name in service.SNAPSHOT_FIELDS} == snapshot
    assert unit_world.links[first.id] == unit_world.links[second.id]
    assert not service.read(unit_world.db, unit_world.actor, first.id).is_latest_version
    assert result.is_latest_version and result.latest_version == 2


def test_replace_empty_and_omitted_relationship_sets_are_independent(
    unit_world: UnitWorld,
) -> None:
    first = saved(
        unit_world,
        logical_entity_ids=[1],
        logical_attribute_ids=[2],
        data_quality_check_ids=[3],
    )
    second = service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(
            logical_attribute_ids=[4, 5], data_quality_check_ids=[]
        ),
    )
    assert unit_world.links[first.id] == {
        "logical_entity_ids": [1],
        "logical_attribute_ids": [2],
        "data_quality_check_ids": [3],
    }
    assert unit_world.links[second.id] == {
        "logical_entity_ids": [1],
        "logical_attribute_ids": [4, 5],
        "data_quality_check_ids": [],
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"name": PAYLOAD["name"]},
        {"change_reason": "Explanation alone"},
        {"logical_entity_ids": [2, 1]},
    ],
)
def test_material_noop_is_rejected_even_when_link_order_changes(
    unit_world: UnitWorld, changes: dict
) -> None:
    first = saved(unit_world, logical_entity_ids=[1, 2])
    with pytest.raises(HTTPException) as error:
        service.create_version(
            unit_world.db,
            unit_world.actor,
            first.id,
            BusinessRuleVersionCreate.model_validate(changes),
        )
    assert error.value.status_code == 422 and len(unit_world.rows) == 1
    unit_world.db.rollback.assert_called_once()


def test_stale_source_conflicts_instead_of_retrying_from_latest(
    unit_world: UnitWorld,
) -> None:
    first = saved(unit_world)
    service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(status="published"),
    )
    with pytest.raises(HTTPException) as error:
        service.create_version(
            unit_world.db,
            unit_world.actor,
            first.id,
            BusinessRuleVersionCreate(status="retired"),
        )
    assert error.value.status_code == 409 and len(unit_world.rows) == 2
    assert first.status == "draft"


@pytest.mark.parametrize("which", ["source", "destination"])
def test_domain_management_is_checked_for_both_sides_of_reassignment(
    unit_world: UnitWorld, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    first = saved(unit_world)
    denied = 1 if which == "source" else 2
    monkeypatch.setattr(
        service.policy,
        "can_manage_catalog_domain",
        lambda _db, _actor, domain: domain != denied,
    )
    with pytest.raises(HTTPException) as error:
        service.create_version(
            unit_world.db,
            unit_world.actor,
            first.id,
            BusinessRuleVersionCreate(data_domain_id=2),
        )
    assert error.value.status_code == 403 and len(unit_world.rows) == 1


@pytest.mark.parametrize("field_name", list(repository.LINK_MODELS))
def test_invalid_reference_is_not_silently_dropped(
    unit_world: UnitWorld, monkeypatch: pytest.MonkeyPatch, field_name: str
) -> None:
    monkeypatch.setattr(repository, "reference_ids", lambda *_args: set())
    with pytest.raises(HTTPException) as error:
        saved(unit_world, **{field_name: [1]})
    assert error.value.status_code == 404 and not unit_world.rows
    unit_world.db.rollback.assert_called_once()
    unit_world.db.commit.assert_not_called()


def test_missing_domain_and_duplicate_rule_key(unit_world: UnitWorld) -> None:
    for changes, code in (({"data_domain_id": 99}, 404), ({}, 409)):
        if code == 409:
            unit_world.db.scalar.return_value = 3
        with pytest.raises(HTTPException) as error:
            saved(unit_world, **changes)
        assert error.value.status_code == code
    assert not unit_world.rows


@pytest.mark.parametrize("people,expected", [([], 404), ([(7, True)], 422)])
def test_accountability_requires_existing_enabled_people(
    unit_world: UnitWorld, people, expected: int
) -> None:
    unit_world.db.execute.return_value.all.return_value = people
    with pytest.raises(HTTPException) as error:
        saved(unit_world, owner_id=7)
    assert error.value.status_code == expected and not unit_world.rows


@pytest.mark.parametrize("operation", ["create", "version"])
@pytest.mark.parametrize("failure", [IntegrityError, OperationalError])
def test_database_races_roll_back_without_exposing_exception_details(
    unit_world: UnitWorld, monkeypatch: pytest.MonkeyPatch, operation: str, failure
) -> None:
    first = saved(unit_world) if operation == "version" else None
    monkeypatch.setattr(
        repository,
        "insert",
        MagicMock(
            side_effect=failure(
                "private SQL", {}, DeadlockDetected("private database error")
            )
        ),
    )
    with pytest.raises(HTTPException) as error:
        if first:
            service.create_version(
                unit_world.db,
                unit_world.actor,
                first.id,
                BusinessRuleVersionCreate(status="published"),
            )
        else:
            saved(unit_world)
    assert error.value.status_code == 409 and "private" not in error.value.detail
    unit_world.db.rollback.assert_called_once()


def test_unrelated_operational_failure_is_rolled_back_and_propagated(
    unit_world: UnitWorld,
) -> None:
    error = OperationalError("SQL", {}, Exception(2006, "server unavailable"))
    with pytest.raises(OperationalError):
        service._database_conflict(unit_world.db, error)
    unit_world.db.rollback.assert_called_once()


@pytest.mark.parametrize("operation", ["read", "list", "history", "create", "version"])
def test_suspended_account_cannot_bypass_routes_through_services(
    unit_world: UnitWorld, operation: str
) -> None:
    unit_world.actor.is_disabled = True
    with pytest.raises(HTTPException) as error:
        if operation == "read":
            service.read(unit_world.db, unit_world.actor, 1)
        elif operation == "list":
            service.list_rules(unit_world.db, unit_world.actor, BusinessRuleFilters())
        elif operation == "history":
            service.history(unit_world.db, unit_world.actor, 1, 0, 25)
        elif operation == "create":
            saved(unit_world)
        else:
            service.create_version(
                unit_world.db,
                unit_world.actor,
                1,
                BusinessRuleVersionCreate(status="published"),
            )
    assert error.value.status_code == 403
    unit_world.db.commit.assert_not_called()


@pytest.fixture
def api_client(unit_world: UnitWorld) -> Iterator[TestClient]:
    overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: unit_world.db
    app.dependency_overrides[get_current_user] = lambda: unit_world.actor
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)


def test_http_creation_historical_details_and_stale_conflict(
    api_client: TestClient,
) -> None:
    first_response = api_client.post(BASE, json=PAYLOAD)
    assert first_response.status_code == 201, first_response.text
    first = first_response.json()
    assert first["version"] == 1 and first["created_by"]["display_name"] == "Ada Author"
    assert first["data_domain"] == {"id": 1, "name": "Domain 1"}
    assert first["created_at"].endswith("Z")
    assert (
        first["logical_entities"]
        == first["logical_attributes"]
        == first["data_quality_checks"]
        == []
    )
    response = api_client.post(
        f"{BASE}/{first['id']}/versions", json={"status": "published"}
    )
    assert response.status_code == 201, response.text
    assert response.json()["version"] == 2
    historical = api_client.get(f"{BASE}/{first['id']}").json()
    assert historical["status"] == "draft" and not historical["is_latest_version"]
    assert historical["latest_version_id"] == response.json()["id"]
    conflict = api_client.post(
        f"{BASE}/{first['id']}/versions", json={"status": "retired"}
    )
    assert conflict.status_code == 409 and "detail" in conflict.json()
    assert api_client.get(f"{BASE}/999").status_code == 404
    assert api_client.get(f"{BASE}/0").status_code == 422
    assert (
        api_client.patch(
            f"{BASE}/{first['id']}", json={"status": "retired"}
        ).status_code
        == 405
    )
    assert api_client.delete(f"{BASE}/{first['id']}").status_code == 409


def test_http_list_and_history_dispatch_with_flat_validated_pagination(
    api_client: TestClient, unit_world: UnitWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = saved(unit_world)
    second = service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(status="published"),
    )
    monkeypatch.setattr(
        repository,
        "list_rules",
        lambda *_args: (
            [(unit_world.rows[second.id], 1, 2, 3)],
            1,
            BusinessRuleSummary(
                rule_count=1, domain_count=1, linked_check_rule_count=1
            ),
        ),
    )
    monkeypatch.setattr(
        repository, "history", lambda *_args: ([unit_world.rows[second.id], first], 2)
    )
    response = api_client.get(
        BASE, params={"status": "published", "offset": 3, "limit": 5}
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["offset"] == 3 and page["limit"] == 5 and page["total"] == 1
    assert "expression" not in page["items"][0]
    assert page["items"][0]["logical_attribute_count"] == 2
    versions = api_client.get(f"{BASE}/{first.id}/versions").json()
    assert [row["version"] for row in versions["items"]] == [2, 1]
    assert "expression" not in versions["items"][0]
    assert "logical_entities" not in versions["items"][0]
    assert api_client.get(BASE, params={"sort_by": "SQL"}).status_code == 422
    assert api_client.get(BASE, params={"unexpected": "true"}).status_code == 422
    assert api_client.post(BASE, json={**PAYLOAD, "version": 100}).status_code == 422


def test_delete_never_published_draft_family_returns_no_content(
    api_client: TestClient, unit_world: UnitWorld
) -> None:
    # A reviewed latest draft owns deletion of its working history, not the referenced concepts.
    first = saved(unit_world)
    second = service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(name="Revised draft"),
    )
    unit_world.db.commit.reset_mock()
    response = api_client.delete(f"{BASE}/{second.id}")
    assert response.status_code == 204 and response.content == b""
    assert api_client.get(f"{BASE}/{first.id}").status_code == 404
    assert api_client.get(f"{BASE}/{second.id}").status_code == 404
    assert api_client.delete(f"{BASE}/{second.id}").status_code == 404
    assert api_client.delete(f"{BASE}/0").status_code == 422
    unit_world.db.commit.assert_called_once()


@pytest.mark.parametrize("status", ["published", "retired"])
def test_delete_rejects_non_draft_rules(unit_world: UnitWorld, status: str) -> None:
    # Published and retired catalogue requirements retain immutable history.
    row = saved(unit_world, status=status)
    unit_world.db.commit.reset_mock()
    with pytest.raises(HTTPException) as error:
        service.delete_rule(unit_world.db, unit_world.actor, row.id)
    assert error.value.status_code == 409
    assert row.id in unit_world.rows
    unit_world.db.commit.assert_not_called()
    unit_world.db.rollback.assert_called()


def test_delete_rejects_draft_after_publication_and_stale_versions(
    unit_world: UnitWorld,
) -> None:
    # Returning to draft cannot erase the Rule's previously published requirement.
    first = saved(unit_world, status="published")
    second = service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(status="draft"),
    )
    for identity in (first.id, second.id):
        with pytest.raises(HTTPException) as error:
            service.delete_rule(unit_world.db, unit_world.actor, identity)
        assert error.value.status_code == 409
    assert len(unit_world.rows) == 2


def test_delete_checks_enabled_actor_and_every_historical_domain(
    unit_world: UnitWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Authority over today's Domain does not grant permission to erase another Domain's history.
    first = saved(unit_world)
    second = service.create_version(
        unit_world.db,
        unit_world.actor,
        first.id,
        BusinessRuleVersionCreate(data_domain_id=2),
    )
    monkeypatch.setattr(
        service.policy,
        "can_manage_catalog_domain",
        lambda _db, _actor, identity: identity == 2,
    )
    with pytest.raises(HTTPException) as error:
        service.delete_rule(unit_world.db, unit_world.actor, second.id)
    assert error.value.status_code == 403
    unit_world.actor.is_disabled = True
    with pytest.raises(HTTPException) as error:
        service.delete_rule(unit_world.db, unit_world.actor, second.id)
    assert error.value.status_code == 403
    assert len(unit_world.rows) == 2


def test_delete_reference_conflict_rolls_back_without_exposing_database_details(
    unit_world: UnitWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Restrictive references produce a deliberate conflict rather than a partial deletion.
    row = saved(unit_world)

    def fail(*_args) -> None:
        raise IntegrityError("private SQL", {}, Exception("private reference"))

    monkeypatch.setattr(repository, "delete_history", fail)
    unit_world.db.commit.reset_mock()
    with pytest.raises(HTTPException) as error:
        service.delete_rule(unit_world.db, unit_world.actor, row.id)
    assert error.value.status_code == 409 and "private" not in error.value.detail
    unit_world.db.rollback.assert_called()
    unit_world.db.commit.assert_not_called()


def test_delete_eligibility_is_one_bulk_history_and_domain_query(
    unit_world: UnitWorld,
) -> None:
    # Eligibility examines all prior publication and Domain assignments without per-Rule requests.
    unit_world.actor.role = "guest"
    unit_world.db.scalars.return_value = [7]
    assert service._deletable_ids(unit_world.db, unit_world.actor, [7, 8]) == {7}
    sql = str(
        unit_world.db.scalars.call_args.args[0].compile(dialect=postgresql.dialect())
    )
    assert (
        "NOT (EXISTS" in sql
        and "business_rule_1.rule_key = business_rule.rule_key" in sql
    )
    assert "business_rule_1.status" in sql and "business_rule_1.data_domain_id" in sql
    assert "business_rule_1.version > business_rule.version" in sql
    unit_world.db.scalars.assert_called_once()


def test_openapi_operations_are_registered_once_and_generate_reusable_contracts() -> (
    None
):
    assert (
        sum(getattr(route, "original_router", None) is router for route in app.routes)
        == 1
    )
    paths = app.openapi()["paths"]
    expected = {
        "/business-rules": {"get", "post"},
        "/business-rules/{business_rule_id}": {"get", "delete"},
        "/business-rules/{business_rule_id}/versions": {"get", "post"},
    }
    for path, methods in expected.items():
        assert paths[path].keys() == methods
        for method in methods:
            matches = [
                route
                for route in router.routes
                if isinstance(route, APIRoute)
                and route.path == path
                and method.upper() in (route.methods or set())
            ]
            assert len(matches) == 1
            assert paths[path][method]["summary"]
    params = {item["name"] for item in paths["/business-rules"]["get"]["parameters"]}
    assert {
        "search",
        "status",
        "rule_type",
        "severity",
        "data_domain_id",
        "owner_id",
        "steward_id",
        "sort_by",
        "sort_direction",
        "offset",
        "limit",
    } <= params
    assert "filters" not in params
    schemas = app.openapi()["components"]["schemas"]
    assert schemas["BusinessRuleCreate"]["additionalProperties"] is False
    assert schemas["BusinessRuleVersionCreate"]["additionalProperties"] is False
    assert "rule_key" not in schemas["BusinessRuleVersionCreate"]["properties"]
    assert "expression" not in schemas["BusinessRuleListItem"]["properties"]
