"""Exercise Tag HTTP contracts and existing entity authority on isolated PostgreSQL."""

from collections.abc import Iterator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset, AssetType
from app.audit.model import AuditRecord
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.domains import service as domain_service
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from app.tags import assignment_service, service
from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from app.tags.schemas import TagCreate
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)


@dataclass
class World:
    # Stable references make each scenario explicit about its user and resource scope.
    db: Session
    client: TestClient
    actor: User
    users: dict[str, User]
    domains: list[Domain]
    targets: list[dict[str, int]]
    applications: dict[str, ApplicationDomain]
    assets: dict[str, Asset]
    sources: dict[str, SourceSystem]
    tags: list[Tag]

    def entity_path(self, entity_type: str, index: int = 0) -> str:
        # Routes always use persisted target IDs, never domain IDs supplied by the caller.
        return f"/api/tags/entities/{entity_type}/{self.targets[index][entity_type]}"


@pytest.fixture
def world(mysql_catalogue) -> Iterator[World]:
    # Nested service commits remain inside one outer transaction, rolled back after each scenario.
    # Catalogue-wide counts must not inherit assignments retained by unrelated test modules.
    engine, _ = mysql_catalogue
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db:
            prefix = uuid4().hex
            # Keep platform administration, stewardship and technical custody independent.
            users = {
                role: User(
                    username=f"{prefix}-{role}",
                    password="unused",
                    email=f"{role}@example.test",
                    role="admin" if role == "admin" else "guest",
                )
                for role in ("admin", "reader", "owner", "lead", "steward", "custodian")
            }
            db.add_all(users.values())
            db.flush()
            domains = [
                Domain(
                    name=f"{prefix}-{i}",
                    description="Tag scope",
                    functional_owner_id=users["owner" if i == 0 else "admin"].id,
                )
                for i in range(3)
            ]
            db.add_all(domains)
            db.flush()
            domains[2].parent_domain_id = domains[0].id
            for user, role in (
                ("owner", "data_domain_owner"),
                ("lead", "lead_data_steward"),
                ("steward", "steward"),
            ):
                db.add(
                    UserDomainResponsibility(
                        user_id=users[user].id, domain_id=domains[0].id, role=role
                    )
                )
            # Build the banking branch separately from the exact Data Domain responsibility scope.
            applications: dict[str, ApplicationDomain] = {}
            for name, parent in (
                ("Banking", None),
                ("Payments", "Banking"),
                ("SEPA", "Payments"),
                ("Lending", "Banking"),
                ("Other", None),
            ):
                application = ApplicationDomain(
                    name=f"{prefix}-{name}",
                    description="Application scope",
                    application_domain_owner_id=users["admin"].id,
                    parent_application_domain_id=applications[parent].id
                    if parent
                    else None,
                )
                db.add(application)
                db.flush()
                applications[name] = application
            db.add(
                UserApplicationDomainResponsibility(
                    user_id=users["custodian"].id,
                    application_domain_id=applications["Payments"].id,
                    role="data_custodian",
                )
            )
            asset_type = AssetType(code=prefix, name=prefix)
            db.add(asset_type)
            db.flush()
            # Include shared, unscoped and source-free Assets to exercise default denial.
            sources: dict[str, SourceSystem] = {}
            assets: dict[str, Asset] = {}
            for name in (*applications, "Shared", "Unscoped"):
                source = SourceSystem(
                    code=f"{prefix}-{name}",
                    name=f"{prefix}-{name}",
                    source_type="test",
                    application_domain_id=applications[name].id
                    if name in applications
                    else None,
                    data_domain_id=None if name == "Shared" else domains[0].id,
                )
                db.add(source)
                db.flush()
                asset = Asset(
                    name=f"{prefix}-{name}",
                    asset_type_id=asset_type.id,
                    source_system_id=source.id,
                    origin="manual",
                )
                db.add(asset)
                db.flush()
                sources[name], assets[name] = source, asset
            assets["No source"] = Asset(
                name=prefix, asset_type_id=asset_type.id, origin="manual"
            )
            db.add(assets["No source"])
            db.flush()
            # Each domain has catalogue targets; the unrelated private glossary must remain hidden.
            targets = []
            for i, domain in enumerate(domains):
                glossary = Glossary(
                    name=f"{prefix}-glossary-{i}",
                    description="Business vocabulary",
                    domain_id=domain.id,
                    glossary_owner_id=users["admin"].id,
                    status="private" if i == 1 else "public",
                )
                db.add(glossary)
                db.flush()
                term = BusinessTerm(
                    name=f"{prefix}-term-{i}",
                    definition="A business concept",
                    glossary_id=glossary.id,
                    business_term_owner_id=users["admin"].id,
                )
                case = UseCase(
                    name=f"{prefix}-case-{i}",
                    description="Scenario",
                    business_objective="Outcome",
                    domain_id=domain.id,
                    use_case_owner_id=users["admin"].id,
                    type="offensive",
                    status="active",
                )
                product = DataProduct(
                    name=f"{prefix}-product-{i}",
                    definition="Product definition",
                    domain_id=domain.id,
                    data_product_owner_id=users["admin"].id,
                    type="subject-oriented",
                    update_frequency="daily",
                    status="build",
                    certification_status=False,
                )
                db.add_all([term, case, product])
                db.flush()
                targets.append(
                    dict(
                        business_term=term.id,
                        glossary=glossary.id,
                        use_case=case.id,
                        data_product=product.id,
                        data_asset=assets["Payments" if i == 0 else "Other"].id,
                    )
                )
            tags = [
                Tag(name=f"{prefix}-Tag-{i}", slug=f"{prefix}-tag-{i}")
                for i in range(2)
            ]
            db.add_all(tags)
            db.commit()
            # Only the HTTP dependencies change; every request still runs real policies and SQL.
            with TestClient(app) as client:
                old = app.dependency_overrides.copy()
                value = World(
                    db,
                    client,
                    users["admin"],
                    users,
                    domains,
                    targets,
                    applications,
                    assets,
                    sources,
                    tags,
                )
                app.dependency_overrides[get_db] = lambda: db
                app.dependency_overrides[get_current_user] = lambda: value.actor
                try:
                    yield value
                finally:
                    app.dependency_overrides.clear()
                    app.dependency_overrides.update(old)
        transaction.rollback()


def assign(world: World, entity_type: str = "use_case", index: int = 0, tag: int = 0):
    # Exercise the real HTTP dependency and service path for every assignment assertion.
    return world.client.post(
        world.entity_path(entity_type, index), json={"tag_id": world.tags[tag].id}
    )


def test_tag_crud_search_pagination_validation_and_audit(world: World) -> None:
    # Administrators own global vocabulary; deactivation preserves current assignments.
    # Migration round-trips may reuse Tag IDs while durable audit receipts survive; isolate this test's receipts.
    audit_start = (
        world.db.scalar(select(AuditRecord.id).order_by(AuditRecord.id.desc()).limit(1))
        or 0
    )
    key = uuid4().hex
    response = world.client.post(
        "/api/tags",
        json={"name": f" {key} Name ", "slug": f"{key}_SLUG", "color": "#AB12cd"},
    )
    assert response.status_code == 201, response.text
    tag = response.json()
    assert tag["slug"] == f"{key}-slug" and tag["color"] == "#ab12cd"
    tag_id = tag["id"]
    assert world.client.get(f"/tags/{tag_id}").status_code == 200
    variant = world.client.post(
        "/tags", json={"name": tag["name"].upper(), "slug": key + "-case"}
    )
    assert variant.status_code == 409
    assert tag["name"] == f"{key} name"
    assert (
        world.client.get("/api/tags", params={"search": key, "limit": 1}).json()[
            "total"
        ]
        == 1
    )
    assert (
        world.client.get("/api/tags", params={"search": key, "offset": 1}).json()[
            "items"
        ]
        == []
    )
    assert (
        world.client.post("/tags", json={"name": tag["name"], "slug": key}).status_code
        == 409
    )
    assert (
        world.client.post(
            "/tags", json={"name": key, "slug": tag["slug"].upper()}
        ).status_code
        == 409
    )
    assert (
        world.client.patch(
            f"/tags/{tag_id}", json={"name": world.tags[0].name}
        ).status_code
        == 409
    )
    assert (
        world.client.post(
            world.entity_path("use_case"), json={"tag_id": tag_id}
        ).status_code
        == 201
    )
    assert (
        world.client.patch(
            f"/tags/{tag_id}",
            json={"is_active": False, "description": "Retained definition"},
        ).status_code
        == 200
    )
    page = world.client.get("/tags", params={"search": key, "is_active": False}).json()
    assert page["total"] == 1
    assert (
        world.client.get(world.entity_path("use_case")).json()["items"][0]["is_active"]
        is False
    )
    assert (
        world.client.post(
            world.entity_path("glossary"), json={"tag_id": tag_id}
        ).status_code
        == 409
    )
    assert (
        world.client.delete(f"{world.entity_path('use_case')}/{tag_id}").status_code
        == 204
    )
    assert world.client.delete(f"/api/tags/{tag_id}").status_code == 204
    assert world.client.get(f"/tags/{tag_id}").status_code == 404
    receipts = list(
        world.db.scalars(
            select(AuditRecord).where(
                AuditRecord.id > audit_start,
                AuditRecord.object_type == "tags",
                AuditRecord.object_id == str(tag_id),
            )
        )
    )
    assert {receipt.operation for receipt in receipts} == {"create", "update", "delete"}
    assert all(receipt.user_id == world.users["admin"].id for receipt in receipts)
    assert any('"is_active": false' in receipt.description for receipt in receipts)
    assigned = list(
        world.db.scalars(
            select(AuditRecord).where(AuditRecord.object_type == "tag_assignments")
        )
    )
    assert any(
        f'"tag_id": {tag_id}' in receipt.description
        and '"entity_type": "use_case"' in receipt.description
        for receipt in assigned
    )


@pytest.mark.parametrize(
    "data",
    [
        {"name": ""},
        {"slug": "bad/slug"},
        {"color": "#fff"},
        {"color": 123},
        {"name": None},
        {"slug": None},
        {"is_active": None},
        {"description": "x" * 501},
        {"unexpected": "value"},
    ],
)
def test_invalid_tag_patches(world: World, data: dict[str, object]) -> None:
    # Malformed or unknown fields cannot bypass the validated global metadata contract.
    response = world.client.patch(f"/tags/{world.tags[0].id}", json=data)
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("role", ["reader", "owner", "lead", "steward", "custodian"])
def test_global_management_is_admin_only(world: World, role: str) -> None:
    # Entity write responsibility never grants the ability to change the shared vocabulary.
    world.actor = world.users[role]
    assert (
        world.client.post(
            "/tags", json={"name": "Denied", "slug": "denied"}
        ).status_code
        == 403
    )
    assert (
        world.client.patch(
            f"/tags/{world.tags[0].id}", json={"is_active": False}
        ).status_code
        == 403
    )
    assert world.client.delete(f"/tags/{world.tags[0].id}").status_code == 403


@pytest.mark.parametrize(
    "entity_type",
    ["business_term", "glossary", "use_case", "data_product", "data_asset"],
)
def test_assignment_contract_duplicates_and_removal(
    world: World, entity_type: str
) -> None:
    # All supported target kinds share validation, attribution, duplicate protection and removal.
    response = assign(world, entity_type)
    assert response.status_code == 201, response.text
    assert response.json()["assigned_by"] == world.actor.id
    assert assign(world, entity_type).status_code == 409
    assert assign(world, entity_type, tag=1).status_code == 201
    assert (
        world.client.get(world.entity_path(entity_type), params={"limit": 1}).json()[
            "total"
        ]
        == 2
    )
    assert (
        world.client.delete(
            f"{world.entity_path(entity_type)}/{world.tags[0].id}"
        ).status_code
        == 204
    )
    assert (
        world.client.delete(
            f"{world.entity_path(entity_type)}/{world.tags[0].id}"
        ).status_code
        == 404
    )


@pytest.mark.parametrize("role", ["owner", "lead", "steward"])
@pytest.mark.parametrize(
    "entity_type", ["business_term", "glossary", "use_case", "data_product"]
)
def test_domain_roles_are_exact_domain_and_check_both_writes(
    world: World, role: str, entity_type: str
) -> None:
    # Stewardship has no parent-domain inheritance and cannot remove another domain's links.
    assert assign(world, entity_type, 2).status_code == 201
    world.actor = world.users[role]
    assert assign(world, entity_type).status_code == 201
    assert (
        world.client.delete(
            f"{world.entity_path(entity_type)}/{world.tags[0].id}"
        ).status_code
        == 204
    )
    assert assign(world, entity_type, 2).status_code == 403
    assert (
        world.client.delete(
            f"{world.entity_path(entity_type, 2)}/{world.tags[0].id}"
        ).status_code
        == 403
    )
    # Private catalogue entities in the unrelated domain remain hidden, even to write requests.
    expected = 404 if entity_type in {"business_term", "glossary"} else 403
    assert assign(world, entity_type, 1).status_code == expected


@pytest.mark.parametrize(
    "scope,allowed",
    [
        ("Payments", {"Payments", "SEPA"}),
        ("Banking", {"Banking", "Payments", "SEPA", "Lending"}),
    ],
)
def test_custodian_inheritance_denies_ancestors_siblings_and_unscoped(
    world: World, scope: str, allowed: set[str]
) -> None:
    # Reuse live canonical Application Domain assignments; shared sources are never a write grant.
    responsibility = world.db.scalar(
        select(UserApplicationDomainResponsibility).where(
            UserApplicationDomainResponsibility.user_id == world.users["custodian"].id
        )
    )
    assert responsibility is not None
    responsibility.application_domain_id = world.applications[scope].id
    world.db.commit()
    world.actor = world.users["custodian"]
    for name, asset in world.assets.items():
        path = f"/api/tags/entities/data_asset/{asset.id}"
        response = world.client.post(path, json={"tag_id": world.tags[0].id})
        assert response.status_code == (201 if name in allowed else 403), (
            name,
            response.text,
        )
        if name in allowed:
            assert world.client.delete(f"{path}/{world.tags[0].id}").status_code == 204
        else:
            # Put a link in place as admin to ensure forbidden removal is also checked.
            world.actor = world.users["admin"]
            assert (
                world.client.post(path, json={"tag_id": world.tags[0].id}).status_code
                == 201
            )
            world.actor = world.users["custodian"]
            assert world.client.delete(f"{path}/{world.tags[0].id}").status_code == 403


@pytest.mark.parametrize("role", ["reader"])
def test_asset_tags_do_not_expand_existing_asset_permissions(
    world: World, role: str
) -> None:
    # A source's Data Domain association or personal ownership does not grant technical custody.
    assert assign(world, "data_asset").status_code == 201
    world.actor = world.users[role]
    assert assign(world, "data_asset", tag=1).status_code == 403
    assert (
        world.client.delete(
            f"{world.entity_path('data_asset')}/{world.tags[0].id}"
        ).status_code
        == 403
    )


def test_readonly_users_cannot_assign_remove_or_bypass_services(world: World) -> None:
    # Direct service callers face the same server-side policy as HTTP callers.
    assert assign(world).status_code == 201
    world.actor = world.users["reader"]
    assert assign(world, tag=1).status_code == 403
    assert (
        world.client.delete(
            f"{world.entity_path('use_case')}/{world.tags[0].id}"
        ).status_code
        == 403
    )
    with pytest.raises(HTTPException) as error:
        assignment_service.assign_tag(
            world.db,
            world.actor,
            TagEntityType.USE_CASE,
            world.targets[0]["use_case"],
            world.tags[1].id,
        )
    assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        service.create_tag(
            world.db, world.actor, TagCreate(name="Denied", slug="denied")
        )
    assert error.value.status_code == 403
    world.actor.is_disabled = True
    with pytest.raises(HTTPException) as error:
        assignment_service.remove_tag(
            world.db,
            world.actor,
            TagEntityType.USE_CASE,
            world.targets[0]["use_case"],
            world.tags[0].id,
        )
    assert error.value.status_code == 403


def test_private_read_reverse_counts_and_pagination_are_filtered(world: World) -> None:
    # Joined SQL excludes private entities and stale targets before counts or page boundaries.
    for entity_type in ("glossary", "business_term", "use_case"):
        for index in (0, 1):
            assert assign(world, entity_type, index).status_code == 201
    world.db.add(
        TagAssignment(
            tag_id=world.tags[0].id, entity_type="use_case", entity_id=2147483647
        )
    )
    world.db.commit()
    world.actor = world.users["reader"]
    assert world.client.get(world.entity_path("glossary", 1)).status_code == 404
    assert world.client.get(world.entity_path("business_term", 1)).status_code == 404
    reverse = f"/tags/{world.tags[0].id}/assignments"
    page = world.client.get(reverse, params={"limit": 1}).json()
    assert page["total"] == 4 and len(page["items"]) == 1
    rows = world.client.get(reverse).json()["items"]
    assert all(
        (row["entity_type"], row["entity_id"])
        not in {
            (kind, world.targets[1][kind]) for kind in ("business_term", "glossary")
        }
        for row in rows
    )
    assert world.client.get(reverse, params={"offset": 4}).json()["items"] == []
    world.actor = world.users["admin"]
    assert world.client.get(reverse).json()["total"] == 6


@pytest.mark.parametrize("entity_type", ["unknown", "asset", "USE_CASE"])
def test_invalid_entity_types_are_rejected(world: World, entity_type: str) -> None:
    # Unsupported discriminators never reach existence or permission queries.
    path = f"/tags/entities/{entity_type}/1"
    assert world.client.get(path).status_code == 422
    assert world.client.post(path, json={"tag_id": world.tags[0].id}).status_code == 422
    assert world.client.delete(f"{path}/{world.tags[0].id}").status_code == 422


def test_missing_entities_tags_and_injected_assignment_fields(world: World) -> None:
    # Missing references are explicit; assignment does not accept caller-supplied authority or label fields.
    assert (
        world.client.post(
            "/tags/entities/use_case/2147483647", json={"tag_id": world.tags[0].id}
        ).status_code
        == 404
    )
    assert (
        world.client.post(
            world.entity_path("use_case"), json={"tag_id": 9223372036854775807}
        ).status_code
        == 404
    )
    for extra in (
        {"name": "Arbitrary tag"},
        {"assigned_by": world.users["admin"].id},
        {"domain_id": world.domains[0].id},
    ):
        assert (
            world.client.post(
                world.entity_path("use_case"),
                json={"tag_id": world.tags[0].id, **extra},
            ).status_code
            == 422
        )


@pytest.mark.parametrize(
    "entity_type,path,envelope",
    [
        ("business_term", "/business-terms", False),
        ("glossary", "/glossaries", False),
        ("use_case", "/use-cases", True),
        ("data_product", "/data-products", False),
        ("data_product", "/data-products/discovery", True),
        ("data_asset", "/assets", True),
    ],
)
def test_tag_filters_any_all_paging_and_existing_visibility(
    world: World, entity_type: str, path: str, envelope: bool
) -> None:
    # SQL Tag matching is identical across all list APIs and paged discovery APIs.
    for index in (0, 2):
        assert assign(world, entity_type, index).status_code == 201
    assert assign(world, entity_type, 0, tag=1).status_code == 201
    params = {"tag_ids": f"{world.tags[0].id},{world.tags[1].id}"}
    response = world.client.get(path, params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    items = body["items"] if envelope else body
    assert {item["id"] for item in items} == {world.targets[0][entity_type]}
    params["tag_match"] = "any"
    body = world.client.get(path, params=params).json()
    items = body["items"] if envelope else body
    assert {item["id"] for item in items} == {
        world.targets[i][entity_type] for i in (0, 2)
    }
    if envelope:
        assert body["total"] == 2
    body = world.client.get(path, params={**params, "offset": 1, "limit": 1}).json()
    items = body["items"] if envelope else body
    assert len(items) == 1
    if envelope:
        assert body["total"] == 2
    assert assign(world, entity_type, 1).status_code == (
        409 if entity_type == "data_asset" else 201
    )
    world.actor = world.users["reader"]
    body = world.client.get(path, params={"tag_ids": world.tags[0].id}).json()
    items = body["items"] if envelope else body
    if entity_type in {"business_term", "glossary"}:
        assert world.targets[1][entity_type] not in {item["id"] for item in items}
    repeated = world.client.get(
        path,
        params=[("tag_ids", str(world.tags[0].id)), ("tag_ids", str(world.tags[0].id))],
    )
    assert repeated.status_code == 200


@pytest.mark.parametrize(
    "query",
    [
        "tag_ids=bad",
        "tag_ids=0",
        "tag_ids=-1",
        "tag_ids=1,,2",
        "tag_match=invalid",
        "tag_ids=9223372036854775808",
        "tag_ids=" + "1," * 100 + "1",
    ],
)
def test_invalid_tag_filter_requests(world: World, query: str) -> None:
    # Bounded parsing prevents invalid identities and oversized SQL predicates.
    assert world.client.get(f"/use-cases?{query}").status_code == 422


def test_reverse_lookup_query_count_is_bounded(world: World) -> None:
    # Query count stays fixed as the page grows; target names are joined rather than loaded per assignment.
    for entity_type in (
        "glossary",
        "business_term",
        "use_case",
        "data_product",
        "data_asset",
    ):
        assert assign(world, entity_type).status_code == 201
    counts = []
    for limit in (1, 100):
        statements = []

        def capture(
            _connection,
            _cursor,
            statement,
            _parameters,
            _context,
            _many,
            captured=statements,
        ):
            # Count only the work done for this single HTTP reverse-lookup request.
            captured.append(statement)

        event.listen(world.db.connection(), "before_cursor_execute", capture)
        try:
            response = world.client.get(
                f"/tags/{world.tags[0].id}/assignments", params={"limit": limit}
            )
            assert response.status_code == 200, response.text
        finally:
            event.remove(world.db.connection(), "before_cursor_execute", capture)
        counts.append(len(statements))
    assert counts[0] == counts[1] and counts[1] <= 4


def test_entity_deletion_cleanup_and_rollback(world: World) -> None:
    # A blocked domain deletion restores Tag links along with every other attempted change.
    for entity_type in ("business_term", "glossary", "use_case", "data_product"):
        assert assign(world, entity_type).status_code == 201
    with pytest.raises(HTTPException) as error:
        domain_service.delete_domain(
            world.domains[0].id, world.db, world.users["admin"]
        )
    assert error.value.status_code == 409
    assert world.client.get(world.entity_path("use_case")).json()["total"] == 1
    # Remove only the blocking source-to-data-domain references, then exercise the real bulk deletion workflow.
    for source in world.sources.values():
        # Clear inherited Asset assignments through the same operation as Source administration.
        update_source_system(
            source.id,
            SourceSystemUpdate(data_domain_id=None),
            world.db,
            world.users["admin"],
        )
    domain_service.delete_domain(world.domains[0].id, world.db, world.users["admin"])
    remaining = world.db.scalars(
        select(TagAssignment).where(TagAssignment.tag_id == world.tags[0].id)
    ).all()
    assert remaining == []
    assert world.db.get(Domain, world.domains[0].id) is None


@pytest.mark.parametrize(
    "entity_type,path",
    [
        ("glossary", "/glossaries"),
        ("data_product", "/data-products"),
        ("data_asset", "/assets"),
    ],
)
def test_individual_delete_workflows_remove_tag_links(
    world: World, entity_type: str, path: str
) -> None:
    # Ordinary delete and archive routes clean their own links, in addition to bulk domain deletion.
    if entity_type == "glossary":
        # This separate empty glossary follows the existing prohibition on deleting glossaries with terms.
        glossary = Glossary(
            name=uuid4().hex,
            description="Empty",
            domain_id=world.domains[0].id,
            glossary_owner_id=world.actor.id,
            status="public",
        )
        world.db.add(glossary)
        world.db.commit()
        identity = glossary.id
    else:
        identity = world.targets[0][entity_type]
    assert (
        world.client.post(
            f"/tags/entities/{entity_type}/{identity}",
            json={"tag_id": world.tags[0].id},
        ).status_code
        == 201
    )
    response = world.client.delete(f"{path}/{identity}")
    assert response.status_code in {200, 204}, response.text
    assert (
        world.db.scalar(
            select(TagAssignment).where(
                TagAssignment.entity_type == entity_type,
                TagAssignment.entity_id == identity,
            )
        )
        is None
    )


def test_failed_assignment_transaction_rolls_back_audit_and_link(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A commit failure after flush must remove the assignment and its audit receipt together.
    def reject_commit() -> None:
        # Simulate a database conflict after both the business write and audit hook ran.
        world.db.flush()
        raise IntegrityError("conflict", None, Exception("test conflict"))

    monkeypatch.setattr(world.db, "commit", reject_commit)
    with pytest.raises(HTTPException) as error:
        assignment_service.assign_tag(
            world.db,
            world.users["admin"],
            TagEntityType.USE_CASE,
            world.targets[0]["use_case"],
            world.tags[0].id,
        )
    assert error.value.status_code == 409
    assert (
        world.db.scalar(
            select(TagAssignment).where(TagAssignment.tag_id == world.tags[0].id)
        )
        is None
    )
    assert (
        world.db.scalar(
            select(AuditRecord).where(
                AuditRecord.object_type == "tag_assignments",
                AuditRecord.user_id == world.users["admin"].id,
            )
        )
        is None
    )


def test_unauthenticated_tag_apis_are_denied(world: World) -> None:
    # Real authentication remains required through both root and /api aliases.
    app.dependency_overrides.pop(get_current_user)
    assert world.client.get("/tags").status_code == 401
    assert (
        world.client.post(
            world.entity_path("use_case"), json={"tag_id": world.tags[0].id}
        ).status_code
        == 401
    )


def test_private_glossary_owner_can_read_but_not_edit_tags(world: World) -> None:
    # Private catalogue ownership grants visibility without becoming domain stewardship.
    assert assign(world, "business_term", 1).status_code == 201
    glossary = world.db.get(Glossary, world.targets[1]["glossary"])
    assert glossary is not None
    glossary.glossary_owner_id = world.users["reader"].id
    world.db.commit()
    world.actor = world.users["reader"]
    assert world.client.get(world.entity_path("business_term", 1)).json()["total"] == 1
    assert assign(world, "business_term", 1, tag=1).status_code == 403
    assert (
        world.client.delete(
            f"{world.entity_path('business_term', 1)}/{world.tags[0].id}"
        ).status_code
        == 403
    )


def test_personal_and_application_ownership_are_not_asset_custody(world: World) -> None:
    # Neither an Asset contact nor its Source System's application owner is an implicit Custodian.
    world.assets["Payments"].data_owner_id = world.users["reader"].id
    world.applications["Payments"].application_domain_owner_id = world.users[
        "reader"
    ].id
    world.sources["Payments"].application_owner_id = world.users["reader"].id
    world.db.commit()
    world.actor = world.users["reader"]
    assert assign(world, "data_asset").status_code == 403


def test_tag_filter_unknown_ids_inactive_links_and_deduplication(world: World) -> None:
    # Deactivation retains searchable historical assignments and repeated IDs do not change all-match.
    assert assign(world).status_code == 201
    assert (
        world.client.patch(
            f"/tags/{world.tags[0].id}", json={"is_active": False}
        ).status_code
        == 200
    )
    params = {"tag_ids": f"{world.tags[0].id},{world.tags[0].id}"}
    assert world.client.get("/use-cases", params=params).json()["total"] == 1
    params["tag_ids"] = f"{world.tags[0].id},9223372036854775807"
    assert world.client.get("/use-cases", params=params).json()["total"] == 0
    assert (
        world.client.get("/use-cases", params={**params, "tag_match": "any"}).json()[
            "total"
        ]
        == 1
    )


def test_global_tag_deletion_audits_assignment_cleanup(world: World) -> None:
    # Global deletion records the existing assignment identity and target before removing it.
    response = assign(world, "glossary")
    assignment_id = response.json()["id"]
    assert world.client.delete(f"/tags/{world.tags[0].id}").status_code == 204
    receipt = world.db.scalar(
        select(AuditRecord).where(
            AuditRecord.object_type == "tag_assignments",
            AuditRecord.object_id == str(assignment_id),
            AuditRecord.operation == "delete",
        )
    )
    assert receipt is not None
    # Structured changes retain the removed assignment; the human summary deliberately omits its values.
    assert receipt.changes is not None
    assert receipt.changes["tag_id"] == {
        "before": {"present": True, "type": "integer", "value": world.tags[0].id},
        "after": {"present": False, "reason": "missing"},
    }
    assert receipt.changes["entity_id"] == {
        "before": {
            "present": True,
            "type": "integer",
            "value": world.targets[0]["glossary"],
        },
        "after": {"present": False, "reason": "missing"},
    }
    assert receipt.timestamp is not None and receipt.user_id == world.actor.id


@pytest.mark.parametrize("role", ["owner", "lead", "steward"])
def test_asset_tagging_accepts_exact_data_domain_stewardship(
    world: World, role: str
) -> None:
    # Tag stewardship follows the Asset assignment refreshed by a managed Source change.
    update_source_system(
        world.sources["Other"].id,
        SourceSystemUpdate(data_domain_id=world.domains[1].id),
        world.db,
        world.users["admin"],
    )
    world.actor = world.users[role]
    assert assign(world, "data_asset").status_code == 201
    authority = world.client.get(
        f"{world.entity_path('data_asset')}/permissions"
    ).json()
    assert authority["can_assign"] is True
    assert {context["scope_type"] for context in authority["contexts"]} == {
        "data_domain"
    }
    assert (
        world.client.delete(
            f"{world.entity_path('data_asset')}/{world.tags[0].id}"
        ).status_code
        == 204
    )
    assert assign(world, "data_asset", 1).status_code == 403
    capabilities = world.client.get(
        "/authorization/capabilities",
        params={
            "resource_type": "data_asset",
            "resource_id": world.targets[0]["data_asset"],
        },
    ).json()
    assert capabilities["edit"] is False


def test_asset_tagging_multiple_paths_and_default_denial(world: World) -> None:
    # A Custodian with stewardship receives both independent valid contexts for the same assignment.
    world.db.add(
        UserDomainResponsibility(
            user_id=world.users["custodian"].id,
            domain_id=world.domains[0].id,
            role="steward",
        )
    )
    world.db.commit()
    world.actor = world.users["custodian"]
    authority = world.client.get(
        f"{world.entity_path('data_asset')}/permissions"
    ).json()
    assert authority["can_assign"] is True
    assert {context["scope_type"] for context in authority["contexts"]} == {
        "data_domain",
        "application_domain",
    }
    assert assign(world, "data_asset").status_code == 201
    shared = f"/tags/entities/data_asset/{world.assets['Shared'].id}"
    assert world.client.get(f"{shared}/permissions").json()["can_assign"] is False
    assert (
        world.client.patch(
            shared, json={"tag_ids": [world.tags[0].id], "expected_tag_ids": []}
        ).status_code
        == 403
    )


def test_atomic_assignment_changes_and_stale_baseline(world: World) -> None:
    # A reviewed multi-change save commits together; stale browser sessions cannot overwrite it.
    assert assign(world).status_code == 201
    path = world.entity_path("use_case")
    response = world.client.patch(
        path,
        json={"tag_ids": [world.tags[1].id], "expected_tag_ids": [world.tags[0].id]},
    )
    assert response.status_code == 200, response.text
    assert [tag["id"] for tag in response.json()["items"]] == [world.tags[1].id]
    response = world.client.patch(
        path, json={"tag_ids": [], "expected_tag_ids": [world.tags[0].id]}
    )
    assert response.status_code == 409
    assert [tag["id"] for tag in world.client.get(path).json()["items"]] == [
        world.tags[1].id
    ]


def test_atomic_assignment_rejects_inactive_additions_without_removing_existing(
    world: World,
) -> None:
    # Validate the complete set before removals so one invalid addition cannot erase saved links.
    assert assign(world).status_code == 201
    world.client.patch(f"/tags/{world.tags[1].id}", json={"is_active": False})
    path = world.entity_path("use_case")
    response = world.client.patch(
        path,
        json={"tag_ids": [world.tags[1].id], "expected_tag_ids": [world.tags[0].id]},
    )
    assert response.status_code == 409
    assert [tag["id"] for tag in world.client.get(path).json()["items"]] == [
        world.tags[0].id
    ]
    world.client.patch(f"/tags/{world.tags[0].id}", json={"is_active": False})
    assert (
        world.client.patch(
            path,
            json={
                "tag_ids": [world.tags[0].id],
                "expected_tag_ids": [world.tags[0].id],
            },
        ).status_code
        == 200
    )
    assert (
        world.client.patch(
            path, json={"tag_ids": [], "expected_tag_ids": [world.tags[0].id]}
        ).status_code
        == 200
    )


def test_atomic_commit_failure_preserves_links_and_audit(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even a failure after flushing additions/removals rolls back the entire reviewed change.
    from app.tags.schemas import TagAssignmentsUpdate

    assert assign(world).status_code == 201
    before = world.db.scalar(
        select(AuditRecord.id).order_by(AuditRecord.id.desc()).limit(1)
    )

    def reject_commit() -> None:
        # Exercise the real flush/audit hooks before the simulated database conflict.
        world.db.flush()
        raise IntegrityError("conflict", None, Exception("test conflict"))

    monkeypatch.setattr(world.db, "commit", reject_commit)
    with pytest.raises(HTTPException):
        assignment_service.update_assignments(
            world.db,
            world.actor,
            TagEntityType.USE_CASE,
            world.targets[0]["use_case"],
            TagAssignmentsUpdate(
                tag_ids=[world.tags[1].id], expected_tag_ids=[world.tags[0].id]
            ),
        )
    assert world.db.scalars(
        select(TagAssignment.tag_id).where(
            TagAssignment.tag_id.in_([tag.id for tag in world.tags])
        )
    ).all() == [world.tags[0].id]
    assert (
        world.db.scalar(select(AuditRecord.id).where(AuditRecord.id > before)) is None
    )


def test_permission_reads_and_batch_writes_preserve_private_boundaries(
    world: World,
) -> None:
    # Capability discovery never reveals hidden catalogue entities and read-only users cannot batch-write.
    world.actor = world.users["reader"]
    assert (
        world.client.get(
            f"{world.entity_path('business_term', 1)}/permissions"
        ).status_code
        == 404
    )
    assert (
        world.client.patch(
            world.entity_path("use_case"),
            json={"tag_ids": [world.tags[0].id], "expected_tag_ids": []},
        ).status_code
        == 403
    )
    assert world.client.get(f"{world.entity_path('use_case')}/permissions").json() == {
        "can_assign": False,
        "contexts": [],
    }


def test_use_case_assignment_context_names_functional_ownership(world: World):
    # Functional ownership permits Use Case maintenance without claiming a separate Data Domain Owner role.
    world.domains[0].functional_owner_id = world.users["reader"].id
    world.db.commit()
    world.actor = world.users["reader"]
    response = world.client.get(world.entity_path("use_case") + "/permissions")
    assert response.status_code == 200
    assert response.json()["can_assign"]
    assert response.json()["contexts"][0]["label"] == "Functional Owner"


@pytest.mark.parametrize("role", ["admin", "owner", "lead", "steward"])
def test_archived_term_tags_remain_read_only(world: World, role: str):
    # The underlying Term edit workflow requires restoration; Tag writes must not bypass that lifecycle guard.
    world.actor = world.users[role]
    url = world.entity_path("business_term")
    assert world.client.post(url, json={"tag_id": world.tags[0].id}).status_code == 201
    term = world.db.get(BusinessTerm, world.targets[0]["business_term"])
    assert term is not None
    term.archived = True
    world.db.commit()
    assert not world.client.get(url + "/permissions").json()["can_assign"]
    assert world.client.get(url).json()["total"] == 1
    assert world.client.post(url, json={"tag_id": world.tags[1].id}).status_code == 403
    assert world.client.delete(url + f"/{world.tags[0].id}").status_code == 403


def test_manual_edit_keeps_the_discovered_link_and_value(world: World) -> None:
    # Each origin shares the definition and can be read independently.
    from app.audit.scan_activity import scan_activity
    from app.tags.source_assignments import reconcile_assets

    entity = world.targets[0]["data_asset"]
    source = world.db.get_one(Asset, entity).source_system_id
    assert source is not None
    discovered = world.tags[0]
    with scan_activity(world.db):
        reconcile_assets(world.db, source, {entity: {discovered.name: "confidential"}})
    world.db.commit()
    path = world.entity_path("data_asset")
    result = world.client.get(path).json()
    assert result["total"] == 1
    assert result["items"][0]["manually_assigned"] is False
    assert result["items"][0]["source_assignments"] == [
        {
            "source_system_id": source,
            "value": "confidential",
            "inherited_from_asset_id": None,
        }
    ]
    assert world.client.delete(f"{path}/{discovered.id}").status_code == 404
    assert (
        world.client.patch(
            path,
            json={
                "tag_ids": [discovered.id],
                "expected_tag_ids": [],
            },
        ).json()["items"][0]["manually_assigned"]
        is True
    )
    assert world.client.delete(f"{path}/{discovered.id}").status_code == 204
    result = world.client.get(path).json()["items"][0]
    assert result["id"] == discovered.id and result["manually_assigned"] is False
    assert result["source_assignments"][0]["value"] == "confidential"


def test_unity_tag_inheritance_prefers_direct_then_nearest_scope(world: World) -> None:
    # Parent evidence remains direct on its origin. Columns do not inherit source tags.
    from app.audit.scan_activity import scan_activity
    from app.tags.source_assignments import reconcile_assets

    source = world.sources["Shared"]
    root = f"unity_catalog://{source.code}/demo"
    assets = {}
    for kind, suffix in (
        ("catalog", ""),
        ("schema", "/core"),
        ("table", "/core/customers"),
        ("column", "/core/customers/id"),
    ):
        asset_type = world.db.scalar(select(AssetType).where(AssetType.code == kind))
        if asset_type is None:
            asset_type = AssetType(code=kind, name=kind)
            world.db.add(asset_type)
            world.db.flush()
        asset = Asset(
            name=f"demo-{kind}",
            asset_type_id=asset_type.id,
            source_system_id=source.id,
            external_qualified_name=root + suffix,
            origin="discovered",
        )
        world.db.add(asset)
        assets[kind] = asset
    world.db.flush()

    def tags_for(kind):
        result = world.client.get(f"/api/tags/entities/data_asset/{assets[kind].id}")
        assert result.status_code == 200
        return {row["name"]: row for row in result.json()["items"]}

    with scan_activity(world.db):
        reconcile_assets(
            world.db,
            source.id,
            {
                assets["catalog"].id: {"Customer": "catalog", "Portfolio": "demo"},
                assets["schema"].id: {"CUSTOMER": "schema"},
                assets["table"].id: {"customer": "direct"},
            },
        )
    world.db.commit()
    assert tags_for("column") == {}
    table = tags_for("table")
    assert table["customer"]["source_assignments"][0]["value"] == "direct"
    assert (
        table["portfolio"]["source_assignments"][0]["inherited_from_asset_id"]
        == assets["catalog"].id
    )
    assert tags_for("schema")["customer"]["id"] == table["customer"]["id"]

    with scan_activity(world.db):
        reconcile_assets(world.db, source.id, {assets["table"].id: {}})
    world.db.commit()
    inherited = tags_for("table")["customer"]["source_assignments"][0]
    assert inherited["value"] == "schema"
    assert inherited["inherited_from_asset_id"] == assets["schema"].id
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(TagAssignment)
            .where(
                TagAssignment.entity_id == assets["table"].id,
                TagAssignment.source_system_id == source.id,
            )
        )
        == 0
    )


def test_tag_overview_searches_and_sorts_distinct_asset_counts(world):
    # The same tag can have two links to one asset without inflating the count.
    used, unused = world.tags
    used.description = "Unique overview annotation"
    used.color = "#dceee3"
    unused.description = used.description
    unused.is_active = False
    asset = world.assets["Payments"]
    world.db.add_all(
        [
            TagAssignment(tag_id=used.id, entity_type="data_asset", entity_id=asset.id),
            TagAssignment(
                tag_id=used.id,
                entity_type="data_asset",
                entity_id=asset.id,
                source_system_id=asset.source_system_id,
            ),
            TagAssignment(
                tag_id=used.id,
                entity_type="glossary",
                entity_id=world.targets[0]["glossary"],
            ),
        ]
    )
    world.db.commit()
    params = {"search": "OVERVIEW annotation", "sort": "-asset_count", "limit": 1}
    first = world.client.get("/api/tags/overview", params=params)
    assert first.status_code == 200
    assert first.json() == {
        "items": [
            {
                "id": used.id,
                "name": used.name,
                "description": used.description,
                "color": "#dceee3",
                "is_active": True,
                "asset_count": 1,
            }
        ],
        "total": 2,
    }
    second = world.client.get("/api/tags/overview", params={**params, "offset": 1})
    assert second.status_code == 200
    assert second.json() == {
        "items": [
            {
                "id": unused.id,
                "name": unused.name,
                "description": unused.description,
                "color": None,
                "is_active": False,
                "asset_count": 0,
            }
        ],
        "total": 2,
    }

    # Readers use the active vocabulary, even when searching for the same definitions.
    world.actor = world.users["reader"]
    reader = world.client.get("/api/tags/overview", params=params)
    assert reader.status_code == 200
    assert reader.json() == {"items": first.json()["items"], "total": 1}
    hidden = world.client.get("/api/tags/overview", params={"search": unused.name})
    assert hidden.status_code == 200
    assert hidden.json() == {"items": [], "total": 0}
