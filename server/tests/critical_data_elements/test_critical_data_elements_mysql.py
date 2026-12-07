"""Real CDE lifecycle, authorization and database integrity in rollback-isolated PostgreSQL."""

from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.assets.model import AssetType
from app.audit.model import AuditRecord
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.critical_data_elements import service
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.glossaries.model import Glossary
from tests.publication_fixture import publish_fixture
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

# Existing users, exact-domain responsibilities, private glossary fixtures and savepoints remain authoritative.
world = tags_world
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)
BASE = "/api/critical-data-elements"


def create(world: World, domain: int | None = 0, term: int = 0, **fields):
    # Test arguments choose fixture positions, while requests always send actual persisted identifiers.
    payload = dict(
        business_term_id=world.targets[term]["business_term"],
        data_domain_id=world.domains[domain].id if domain is not None else None,
        criticality="HIGH",
        justification="Incorrect balances could compromise customer and regulatory decisions.",
    )
    payload.update(fields)
    return world.client.post(BASE, json=payload)


def saved(world: World, domain: int | None = 0, term: int = 0, **fields) -> dict:
    # Fail at the write that broke the contract instead of reporting downstream missing identifiers.
    response = create(world, domain, term, **fields)
    assert response.status_code == 201, response.text
    assert response.headers["etag"] == '"1"'
    return response.json()


def operation(world: World, row: dict, action: str, version: int | None = None):
    # Lifecycle calls use the reviewed ETag; scope and actor never come from the body.
    return world.client.post(
        f"{BASE}/{row['id']}/{action}",
        headers={"If-Match": f'"{version or row["row_version"]}"'},
    )


def test_scopes_coexist_duplicate_conflicts_and_live_summaries(world: World) -> None:
    # The same concept may be critical in several domains and at enterprise scope, but never twice per scope.
    rows = [saved(world, domain) for domain in (None, 0, 1)]
    assert [row["scope"] for row in rows] == ["ENTERPRISE", "DOMAIN", "DOMAIN"]
    assert rows[0]["is_enterprise"] and rows[0]["data_domain"] is None
    assert rows[1]["data_domain"]["id"] == world.domains[0].id
    assert rows[0]["business_term"]["id"] == world.targets[0]["business_term"]
    assert rows[0]["created_at"].endswith("Z")
    for domain in (None, 0, 1):
        assert create(world, domain).status_code == 409
    result = world.client.get(
        f"/api/business-terms/{world.targets[0]['business_term']}/critical-data-elements"
    ).json()
    assert result["total"] == 3
    term = world.db.get(BusinessTerm, world.targets[0]["business_term"])
    assert term is not None
    term.name = "Updated canonical concept name"
    world.db.commit()
    assert (
        world.client.get(f"{BASE}/{rows[0]['id']}").json()["business_term"]["name"]
        == term.name
    )
    assert world.client.delete(f"{BASE}/{rows[0]['id']}").status_code == 405


@pytest.mark.parametrize("domain", [None, 0])
def test_lifecycle_approval_retirement_and_reapproval(
    world: World, domain: int | None
) -> None:
    # Every reopen clears old approval, preserves identity and reserves the scope permanently.
    row = saved(world, domain)
    assert operation(world, row, "reactivate").status_code == 409
    approved = operation(world, row, "approve")
    assert approved.status_code == 200, approved.text
    row = approved.json()
    assert row["status"] == "APPROVED" and row["approved_by"] == world.actor.id
    assert row["approved_at"].endswith("Z") and row["row_version"] == 2
    assert operation(world, row, "approve").status_code == 409
    row = operation(world, row, "retire").json()
    assert (
        row["status"] == "RETIRED"
        and row["retired_by"] == world.actor.id
        and row["retired_at"]
    )
    assert create(world, domain).status_code == 409
    assert operation(world, row, "retire").status_code == 409
    assert (
        world.client.patch(
            f"{BASE}/{row['id']}",
            json={"justification": "Changed"},
            headers={"If-Match": f'"{row["row_version"]}"'},
        ).status_code
        == 409
    )
    row = operation(world, row, "reactivate").json()
    assert (
        row["status"] == "PROPOSED"
        and row["approved_at"] is None
        and row["approved_by"] is None
    )
    assert row["retired_by"] is None and row["retired_at"] is None
    assert row["row_version"] == 4
    assert operation(world, row, "approve").json()["row_version"] == 5


def test_proposed_can_be_retired_and_changes_are_audited(world: World) -> None:
    # Unapproved proposals may be withdrawn without inventing an approval or retaining justification in audit.
    row = saved(world)
    withdrawn = operation(world, row, "retire")
    assert withdrawn.status_code == 200 and withdrawn.json()["approved_by"] is None
    receipts = list(
        world.db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "critical_data_elements",
                AuditRecord.object_id == str(row["id"]),
            )
        )
    )
    assert {receipt.operation for receipt in receipts} >= {"create", "update"}
    assert any("retired_by" in receipt.description for receipt in receipts)
    assert all(row["justification"] not in receipt.description for receipt in receipts)


@pytest.mark.parametrize("role", ["reader", "owner", "lead", "steward", "custodian"])
def test_enterprise_is_read_only_for_all_non_admins(world: World, role: str) -> None:
    # Owning metadata, stewardship or technical custody never becomes enterprise authority.
    row = saved(world, None)
    world.actor = world.users[role]
    assert world.client.get(f"{BASE}/{row['id']}").status_code == 200
    assert create(world, None).status_code == 403
    assert (
        world.client.patch(
            f"{BASE}/{row['id']}",
            json={"criticality": "CRITICAL"},
            headers={"If-Match": '"1"'},
        ).status_code
        == 403
    )
    for action in ("approve", "retire", "reactivate"):
        assert operation(world, row, action).status_code == 403


@pytest.mark.parametrize("role", ["owner", "lead", "steward"])
def test_domain_management_exact_scope_and_approval_distinction(
    world: World, role: str
) -> None:
    # Domain hierarchy and ownership labels cannot extend catalogue authority into sibling or child domains.
    world.actor = world.users[role]
    row = saved(world)
    result = world.client.patch(
        f"{BASE}/{row['id']}",
        json={
            "business_impact": "Delayed reporting",
            "owner_id": world.users["reader"].id,
        },
        headers={"If-Match": '"1"'},
    )
    assert result.status_code == 200 and result.json()["row_version"] == 2
    row = result.json()
    assert create(world, 1).status_code == 403
    assert create(world, 2).status_code == 403
    if role == "steward":
        assert operation(world, row, "approve").status_code == 403
        assert operation(world, row, "retire").status_code == 403
    else:
        assert operation(world, row, "approve").status_code == 200
    world.actor = world.users["admin"]
    other = saved(world, 1)
    world.actor = world.users[role]
    assert (
        world.client.patch(
            f"{BASE}/{other['id']}",
            json={"criticality": "MEDIUM"},
            headers={"If-Match": '"1"'},
        ).status_code
        == 403
    )
    assert operation(world, other, "approve").status_code == 403
    assert operation(world, other, "retire").status_code == 403


def test_plain_reader_and_named_owner_receive_no_write_capability(world: World) -> None:
    # Accountability references are metadata, never implicit authorization grants.
    row = saved(
        world, owner_id=world.users["reader"].id, steward_id=world.users["reader"].id
    )
    world.actor = world.users["reader"]
    assert create(world).status_code == 403
    assert operation(world, row, "approve").status_code == 403
    assert (
        world.client.patch(
            f"{BASE}/{row['id']}",
            json={"criticality": "CRITICAL"},
            headers={"If-Match": '"1"'},
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("business_term_id", 1),
        ("data_domain_id", None),
        ("status", "APPROVED"),
        ("approved_by", 1),
        ("approved_at", "2026-10-01T00:00:00Z"),
        ("created_by", 1),
        ("row_version", 100),
    ],
)
def test_patch_rejects_scope_approval_and_creation_bypass(
    world: World, field: str, value: object
) -> None:
    # Protected fields are forbidden even for administrators, before mutation services run.
    row = saved(world)
    for role in ("admin", "steward"):
        world.actor = world.users[role]
        assert (
            world.client.patch(
                f"{BASE}/{row['id']}", json={field: value}, headers={"If-Match": '"1"'}
            ).status_code
            == 422
        )
    assert world.client.get(f"{BASE}/{row['id']}").json()["row_version"] == 1


def test_update_concurrency_and_validation(world: World) -> None:
    # Missing, malformed and stale tokens follow established HTTP contracts rather than silently losing edits.
    row = saved(world)
    path = f"{BASE}/{row['id']}"
    assert world.client.patch(path, json={"criticality": "MEDIUM"}).status_code == 428
    assert (
        world.client.patch(
            path, json={"criticality": "MEDIUM"}, headers={"If-Match": "bad"}
        ).status_code
        == 400
    )
    assert (
        world.client.patch(
            path, json={"criticality": "MEDIUM"}, headers={"If-Match": '"2"'}
        ).status_code
        == 412
    )
    assert (
        world.client.patch(
            path, json={"criticality": None}, headers={"If-Match": '"1"'}
        ).status_code
        == 422
    )
    assert (
        world.client.patch(
            path, json={"justification": " "}, headers={"If-Match": '"1"'}
        ).status_code
        == 422
    )
    for action in ("approve", "retire", "reactivate"):
        assert world.client.post(path + "/" + action).status_code == 428
        assert operation(world, row, action, 5).status_code == 412
    result = world.client.patch(
        path,
        json={"criticality": "CRITICAL", "review_date": "2026-12-01"},
        headers={"If-Match": '"1"'},
    )
    assert result.status_code == 200 and result.headers["etag"] == '"2"'
    assert (
        world.client.patch(
            path, json={"review_date": None}, headers={"If-Match": '"2"'}
        ).json()["review_date"]
        is None
    )
    assert world.client.get(f"{BASE}/2147483647").status_code == 404
    assert create(world, criticality="UNKNOWN").status_code == 422
    assert create(world, owner_id=2147483647).status_code == 422


def test_filters_pagination_and_private_glossary_counts(world: World) -> None:
    # Every facet and count is computed only after actual term visibility, including enterprise designations.
    first = saved(
        world, None, review_date="2026-11-01", owner_id=world.users["reader"].id
    )
    second = saved(
        world,
        0,
        criticality="MEDIUM",
        review_date="2026-12-01",
        steward_id=world.users["steward"].id,
    )
    hidden = saved(world, 1, 1)
    term = world.db.get(BusinessTerm, world.targets[1]["business_term"])
    assert term is not None
    glossary = world.db.get(Glossary, term.glossary_id)
    assert glossary is not None
    glossary.status = "private"
    world.db.commit()
    world.actor = world.users["reader"]
    assert world.client.get(BASE).json()["total"] == 2
    assert (
        world.client.get(BASE, params={"limit": 1}).json()["items"][0]["id"]
        == second["id"]
    )
    assert (
        world.client.get(BASE, params={"limit": 1, "offset": 1}).json()["items"][0][
            "id"
        ]
        == first["id"]
    )
    cases = [
        ({"enterprise_only": "true"}, first["id"]),
        ({"enterprise_only": "false"}, second["id"]),
        ({"data_domain_id": world.domains[0].id}, second["id"]),
        ({"criticality": "MEDIUM"}, second["id"]),
        ({"owner_id": world.users["reader"].id}, first["id"]),
        ({"steward_id": world.users["steward"].id}, second["id"]),
        ({"review_date": "2026-11-01"}, first["id"]),
        (
            {"review_date_from": "2026-11-15", "review_date_to": "2027-01-01"},
            second["id"],
        ),
    ]
    for filters, identity in cases:
        page = world.client.get(BASE, params=filters)
        assert page.status_code == 200, page.text
        assert page.json()["total"] == 1 and page.json()["items"][0]["id"] == identity
    assert world.client.get(BASE, params={"status": "RETIRED"}).json()["total"] == 0
    assert (
        world.client.get(BASE, params={"business_term_id": term.id}).json()["total"]
        == 0
    )
    assert world.client.get(f"{BASE}/{hidden['id']}").status_code == 404
    assert (
        world.client.get(
            f"/api/business-terms/{term.id}/critical-data-elements"
        ).status_code
        == 404
    )
    assert (
        world.client.get(
            BASE,
            params={"enterprise_only": "true", "data_domain_id": world.domains[0].id},
        ).status_code
        == 422
    )
    assert world.client.get(BASE, params={"limit": 101}).status_code == 422


def test_list_query_count_is_bounded(world: World) -> None:
    # Related summaries are loaded in the same query; expanding a page must not issue one query per designation.
    for domain in (None, 0, 1):
        saved(world, domain)
    world.db.expire_all()
    queries: list[str] = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        # Count only statements executed by the actual HTTP read.
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    connection = world.db.connection()
    event.listen(connection, "before_cursor_execute", capture)
    try:
        response = world.client.get(BASE)
        assert response.status_code == 200 and response.json()["total"] == 3
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    assert 0 < len(queries) <= 6


@pytest.mark.parametrize("domain", [None, 0])
def test_database_uniqueness_including_retired_rows(
    world: World, domain: int | None
) -> None:
    # Bypass application conflict checks to prove MySQL enforces both nullable and ordinary scope uniqueness.
    row = saved(world, domain)
    row = operation(world, row, "retire").json()
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            CDE(
                business_term_id=row["business_term_id"],
                data_domain_id=row["data_domain_id"],
                created_by=world.users["admin"].id,
                criticality=Criticality.HIGH,
                justification="Duplicate designation",
            )
        )
        world.db.flush()


@pytest.mark.parametrize(
    "field",
    [
        "business_term_id",
        "data_domain_id",
        "owner_id",
        "steward_id",
        "created_by",
        "approved_by",
    ],
)
def test_foreign_keys_and_approval_constraints(world: World, field: str) -> None:
    # Invalid references cannot be inserted even outside request/service validation.
    values: dict[str, object] = dict(
        business_term_id=world.targets[0]["business_term"],
        data_domain_id=world.domains[0].id,
        created_by=world.users["admin"].id,
        criticality=Criticality.HIGH,
        justification="Valid reasoning",
    )
    values[field] = 2147483647
    if field == "approved_by":
        values.update(
            status=CDEStatus.APPROVED,
            approved_at=datetime.now(UTC).replace(tzinfo=None),
        )
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(CDE(**values))
        world.db.flush()


def test_database_requires_approval_and_orm_prevents_scope_change(world: World) -> None:
    # Approval metadata, permanent scope identity and retained designations have persistence-level guards too.
    row = saved(world)
    with pytest.raises(DatabaseError), world.db.begin_nested():
        world.db.connection().execute(
            text("UPDATE critical_data_elements SET status='APPROVED' WHERE id=:id"),
            {"id": row["id"]},
        )
    value = world.db.get(CDE, row["id"])
    assert value is not None
    with pytest.raises(ValueError, match="immutable"), world.db.begin_nested():
        value.data_domain_id = None
        world.db.flush()
    with pytest.raises(ValueError, match="retired"), world.db.begin_nested():
        world.db.delete(value)
        world.db.flush()


def test_orm_stale_writes_and_lifecycle_failure_roll_back(world: World) -> None:
    # SQLAlchemy's version predicate also protects non-HTTP writers, and failed decisions retain the original proposal.
    row = saved(world)
    old = world.db.get(CDE, row["id"])
    assert old is not None
    with pytest.raises(StaleDataError), world.db.begin_nested():
        world.db.connection().execute(
            text(
                "UPDATE critical_data_elements SET row_version=row_version+1 WHERE id=:id"
            ),
            {"id": row["id"]},
        )
        old.business_impact = "A stale update"
        world.db.flush()
    # Inject a late commit conflict after approval fields were staged, exercising whole-operation rollback.
    with patch.object(
        world.db,
        "commit",
        side_effect=IntegrityError("commit", {}, Exception("constraint")),
    ):
        result = operation(world, row, "approve")
        assert result.status_code == 409
    assert world.client.get(f"{BASE}/{row['id']}").json()["status"] == "PROPOSED"


def test_archived_term_and_disabled_actor_are_denied(world: World) -> None:
    # Existing designation history remains readable, but archived terms cannot acquire a new approval.
    row = saved(world)
    term = world.db.get(BusinessTerm, row["business_term_id"])
    assert term is not None
    term.archived = True
    world.db.commit()
    assert create(world, None).status_code == 409
    assert operation(world, row, "approve").status_code == 409
    permissions = world.client.get(f"{BASE}/{row['id']}/permissions").json()
    assert not permissions["approve"] and permissions["retire"]
    world.actor.is_disabled = True
    assert world.client.get(BASE).status_code == 403
    assert operation(world, row, "retire").status_code == 403


def test_related_assets_uses_published_product_links_without_propagating(
    world: World,
) -> None:
    # The only existing physical path is indirect through a published Product association, never a new CDE-Asset mapping.
    row = saved(world)
    product = world.targets[0]["data_product"]
    term = row["business_term_id"]
    asset = world.assets["Payments"]
    table_type = world.db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table_type is not None
    asset.asset_type = table_type
    asset.external_qualified_name = f"mysql://cde/{uuid4().hex}/payments"
    asset.metadata_json = {
        "primary_key": None,
        "foreign_keys": [],
        "indexes": [],
        "constraints": [],
    }
    world.db.add_all(
        [
            DataProductBusinessTerm(
                data_product_id=product,
                business_term_id=term,
                state="published",
                created_by_user_id=world.actor.id,
                updated_by_user_id=world.actor.id,
            ),
            DataProductAsset(data_product_id=product, asset_id=asset.id),
        ]
    )
    world.db.flush()
    publish_fixture(
        world.db, world.db.get_one(DataProduct, product), actor=world.users["admin"]
    )
    world.db.commit()
    assert [
        item.id
        for item in service.related_physical_assets(world.db, world.actor, row["id"])
    ] == [asset.id]
    asset.status = "archived"
    world.db.commit()
    assert service.related_physical_assets(world.db, world.actor, row["id"]) == []
    assert world.db.scalar(select(func.count()).select_from(CDE)) == 1


def test_enterprise_admin_updates_and_write_payloads_cannot_approve(
    world: World,
) -> None:
    # Administrators may edit enterprise reasoning, but creation is always a proposal with server attribution.
    response = create(world, None, status="APPROVED", approved_by=world.actor.id)
    assert response.status_code == 422
    row = saved(world, None)
    response = world.client.patch(
        f"{BASE}/{row['id']}",
        json={
            "justification": "Revised enterprise risk assessment.",
            "business_impact": "Missed reporting obligations.",
        },
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 200 and response.json()["scope"] == "ENTERPRISE"
    assert (
        response.json()["status"] == "PROPOSED"
        and response.json()["approved_by"] is None
    )
    assert "password" not in response.json() and "email" not in response.json()
    assert create(world, business_term_id=2147483647).status_code == 404
    assert create(world, data_domain_id=2147483647).status_code == 404
    assert (
        world.client.get(
            BASE,
            params={"review_date_from": "2026-12-01", "review_date_to": "2026-01-01"},
        ).status_code
        == 422
    )


def test_cross_domain_term_visibility_and_reactivation_authority(world: World) -> None:
    # A domain's designation can reference another domain's readable concept, without granting access to a private glossary.
    term = world.db.get(BusinessTerm, world.targets[1]["business_term"])
    assert term is not None
    glossary = world.db.get(Glossary, term.glossary_id)
    assert glossary is not None
    # The shared authorization fixture starts this other domain's glossary private.
    glossary.status = "public"
    world.db.commit()
    world.actor = world.users["steward"]
    row = saved(world, 0, 1)
    world.actor = world.users["lead"]
    retired = operation(world, row, "retire").json()
    world.actor = world.users["steward"]
    reopened = operation(world, retired, "reactivate")
    assert reopened.status_code == 200 and reopened.json()["status"] == "PROPOSED"
    assert operation(world, reopened.json(), "approve").status_code == 403
    term = world.db.get(BusinessTerm, row["business_term_id"])
    assert term is not None
    glossary = world.db.get(Glossary, term.glossary_id)
    assert glossary is not None
    glossary.status = "private"
    world.db.commit()
    assert create(world, 0, 1).status_code == 404
    assert world.client.get(f"{BASE}/{row['id']}").status_code == 404
    assert world.client.get(BASE).json()["total"] == 0


def test_ui_statistics_search_sort_and_permissions(world: World) -> None:
    # Read-only UI additions preserve visibility, exact-domain policy and lifecycle distinctions.
    enterprise = saved(world, None, review_date="2000-01-01")
    domain = saved(world, 0, review_date="2000-01-01")
    retired = saved(world, 1, 1, review_date="2000-01-01")
    assert operation(world, retired, "retire").status_code == 200
    assert world.client.get(f"{BASE}/statistics").json() == {
        "total": 3,
        "enterprise": 1,
        "domain": 2,
        "due_for_review": 2,
    }
    due = world.client.get(BASE, params={"due_for_review": True}).json()
    assert due["total"] == 2
    for sort in ("updated", "name-asc", "name-desc", "review"):
        assert (
            world.client.get(BASE, params={"sort": sort, "limit": 1}).json()["total"]
            == 3
        )
    assert (
        world.client.get(BASE, params={"search": "nonexistent term"}).json()["total"]
        == 0
    )
    assert world.client.get(BASE, params={"search": "%"}).json()["total"] == 0
    for role, edit, decide in (
        ("reader", False, False),
        ("steward", True, False),
        ("owner", True, True),
        ("lead", True, True),
    ):
        world.actor = world.users[role]
        assert world.client.get(f"{BASE}/{domain['id']}/permissions").json() == {
            "edit": edit,
            "approve": decide,
            "retire": decide,
            "reactivate": False,
        }
        assert not any(
            world.client.get(f"{BASE}/{enterprise['id']}/permissions").json().values()
        )
        scopes = world.client.get(f"{BASE}/options").json()
        assert scopes["enterprise"] is False
        assert [scope["id"] for scope in scopes["domains"]] == (
            [world.domains[0].id] if edit else []
        )
    world.actor = world.users["admin"]
    term = world.db.get(BusinessTerm, world.targets[1]["business_term"])
    assert term is not None
    glossary = world.db.get(Glossary, term.glossary_id)
    assert glossary is not None
    glossary.status = "private"
    world.db.commit()
    world.actor = world.users["reader"]
    assert world.client.get(f"{BASE}/statistics").json()["total"] == 2
    assert world.client.get(f"{BASE}/{retired['id']}/permissions").status_code == 404
    assert world.client.get(f"{BASE}/{retired['id']}/assets").status_code == 404
    assert world.client.get(f"{BASE}/{domain['id']}/assets").status_code == 200


def test_cde_mutation_timestamps_remain_utc_in_non_utc_mysql_session(world: World):
    # Governance dates must agree even when MySQL's local session clock differs from UTC.
    original = world.db.scalar(text("SHOW TIME ZONE"))
    row = saved(world)
    try:
        world.db.execute(text("SET TIME ZONE INTERVAL '+05:00' HOUR TO MINUTE"))
        before = datetime.now(UTC).replace(microsecond=0)
        response = world.client.patch(
            f"{BASE}/{row['id']}",
            headers={"If-Match": f'"{row["row_version"]}"'},
            json={"business_impact": "Customer reporting depends on these values."},
        )
        assert response.status_code == 200, response.text
        edited = response.json()
        timestamp = datetime.fromisoformat(edited["updated_at"])
        assert before <= timestamp <= datetime.now(UTC)
        approved = operation(world, edited, "approve")
        assert approved.status_code == 200, approved.text
        assert approved.json()["updated_at"] == approved.json()["approved_at"]
    finally:
        world.db.execute(
            text("SELECT set_config('TimeZone', :zone, false)"), {"zone": original}
        )


def test_multiple_exact_domain_filters_exclude_enterprise_and_validate_scope(
    world: World,
) -> None:
    # Several governed Domains can be selected without treating an enterprise designation as unassigned.
    enterprise = saved(world, None)
    selected = [saved(world, index) for index in (0, 1)]
    result = world.client.get(
        BASE, params={"data_domain_ids": [domain.id for domain in world.domains[:2]]}
    )
    assert result.status_code == 200, result.text
    assert {row["id"] for row in result.json()["items"]} == {
        row["id"] for row in selected
    }
    assert enterprise["id"] not in {row["id"] for row in result.json()["items"]}
    assert world.client.get(BASE, params={"data_domain_ids": [0]}).status_code == 422
    assert (
        world.client.get(
            BASE,
            params={"data_domain_ids": [world.domains[0].id], "enterprise_only": True},
        ).status_code
        == 422
    )
