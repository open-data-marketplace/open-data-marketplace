"""Bounded catalogue queries on isolated PostgreSQL; fixture rows are rolled back."""

from collections.abc import Generator
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

import app.core.database.model_registry  # noqa: F401
from app.authorization.capabilities import (
    effective_capabilities,
    effective_capabilities_for_domains,
)
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.discovery import discover_data_products
from app.data_products.model import DataProduct, DataProductAsset
from app.data_quality.schemas import DataQualityProductAssessment
from app.domains.model import Domain
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL test database",
)


@pytest.fixture
def catalogue() -> Generator[
    tuple[Session, User, list[Domain], list[DataProduct], str], None, None
]:
    # Separate identities and an uncommitted transaction preserve other development/test records.
    prefix = f"catalogue-{uuid4().hex[:10]}"
    with SessionLocal() as db:
        try:
            actor = User(
                username=prefix,
                firstname="Catalogue",
                lastname=prefix,
                password="unused",
                email=f"{prefix}@example.test",
                role="guest",
            )
            db.add(actor)
            db.flush()
            domains = [
                Domain(
                    name=f"{prefix} {name}",
                    description="",
                    functional_owner_id=actor.id,
                )
                for name in ("Finance", "Risk")
            ]
            db.add_all(domains)
            db.flush()
            records = [
                DataProduct(
                    name=f"{prefix} {index:02}",
                    definition="Literal 100%_quality"
                    if index == 0
                    else "Governed records",
                    type="subject-oriented" if index % 2 else "use case-specific",
                    publication_method="programmatic" if index == 0 else "steward_ui",
                    status="design",
                    update_frequency="daily",
                    data_product_owner_id=actor.id,
                    domain_id=domains[index % 2].id,
                    certification_status=index % 3 == 0,
                    icon="database",
                    last_updated=datetime(2026, 1, 1) + timedelta(days=index),
                )
                for index in range(31)
            ]
            db.add_all(records)
            db.add(
                UserDomainResponsibility(
                    user_id=actor.id,
                    domain_id=domains[0].id,
                    role="steward",
                    created_by_user_id=actor.id,
                )
            )
            db.flush()
            for index, product in enumerate(records):
                if index % 2:
                    publish_fixture(db, product)
                    product.last_updated = datetime(2026, 1, 1) + timedelta(days=index)
            db.flush()
            yield db, actor, domains, records, prefix
        finally:
            db.rollback()


def test_pages_filters_literal_search_and_counts(catalogue) -> None:
    # The result count and aggregate domain badges must remain correct beyond the first page.
    db, actor, domains, records, prefix = catalogue
    first = discover_data_products(db, search=prefix, limit=20)
    second = discover_data_products(db, search=prefix, offset=20, limit=20)
    assert first.total == second.total == 31
    assert [item.id for item in first.items + second.items] == [
        item.id for item in records
    ]
    assert len(first.items) == 20 and len(second.items) == 11
    assert {row.id: row.count for row in first.facets.domains}[domains[0].id] == 16
    assert {row.id: row.count for row in first.facets.domains}[domains[1].id] == 15
    assert first.items[0].domain_name == domains[0].name
    assert first.items[0].owner_name == f"Catalogue {prefix}"
    assert (
        discover_data_products(
            db, search="100%_quality", domain_ids=[d.id for d in domains]
        ).total
        == 1
    )
    assert (
        discover_data_products(
            db, search=prefix, domain_ids=[domains[0].id], statuses=["published"]
        ).total
        == 0
    )
    filtered = discover_data_products(
        db,
        search=prefix,
        domain_ids=[domains[1].id],
        statuses=["published"],
        types=["subject-oriented"],
        certifications=[True],
    )
    assert {item.id for item in filtered.items} == {
        records[i].id for i in range(31) if i % 2 and i % 3 == 0
    }
    assert {row.id: row.count for row in filtered.facets.domains}[domains[0].id] == 16
    assert (
        discover_data_products(db, search=prefix, sort="updated", limit=1).items[0].id
        == records[-1].id
    )
    assert (
        discover_data_products(db, search=prefix, sort="name-desc", limit=1).items[0].id
        == records[-1].id
    )
    assert discover_data_products(db, search=prefix, offset=100).items == []


def test_domain_batches_match_authoritative_permissions_with_one_query(
    catalogue,
) -> None:
    # Stewards and functional owners must retain their distinct exact-domain permissions.
    db, actor, domains, _records, _prefix = catalogue
    for resource in ("data_product", "glossary", "use_case"):
        expected = [
            effective_capabilities(db, actor, resource, domain_id=domain.id)
            for domain in domains
        ]
        statements: list[str] = []

        def record(
            _conn,
            _cursor,
            statement,
            _parameters,
            _context,
            _many,
            statements=statements,
        ):
            # Count server round trips independently of how many domains are selected.
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            batch = effective_capabilities_for_domains(
                db, actor, resource, [d.id for d in domains]
            )
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert len(statements) == 1
        assert [item.capabilities for item in batch.items] == expected
    actor.role = "admin"
    assert all(
        item.capabilities.create
        for item in effective_capabilities_for_domains(
            db, actor, "data_product", [d.id for d in domains]
        ).items
    )


def test_personal_ownership_filters_before_pagination_and_combines_with_filters(
    catalogue,
) -> None:
    # Another owner's product is excluded even when it shares the same name and domain.
    db, actor, domains, records, prefix = catalogue
    other_owner = User(
        username=f"{prefix}-other",
        firstname="Another",
        lastname="Owner",
        password="unused",
        email=f"{prefix}-other@example.test",
        role="guest",
    )
    db.add(other_owner)
    db.flush()
    records[0].data_product_owner_id = other_owner.id
    db.flush()
    first = discover_data_products(db, search=prefix, owner_id=actor.id, limit=20)
    second = discover_data_products(
        db, search=prefix, owner_id=actor.id, offset=20, limit=20
    )
    assert first.total == second.total == 30
    assert [item.id for item in first.items + second.items] == [
        item.id for item in records[1:]
    ]
    assert first.catalogue_total == discover_data_products(db).catalogue_total
    filtered = discover_data_products(
        db,
        search=prefix,
        owner_id=other_owner.id,
        domain_ids=[domains[0].id],
        statuses=["design"],
    )
    assert [item.id for item in filtered.items] == [records[0].id]
    assert (
        discover_data_products(
            db, search=prefix, owner_id=other_owner.id, statuses=["published"]
        ).total
        == 0
    )


def test_quality_filter_sort_and_counts_use_the_complete_filtered_population(
    catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Quality decisions are applied before pagination, while summary counts ignore only that filter.
    db, _actor, domains, records, prefix = catalogue
    qualities: dict[
        int, tuple[str | None, Literal["green", "amber", "red", "unknown"]]
    ] = {
        records[0].id: ("98.00", "green"),
        records[1].id: ("84.00", "amber"),
        records[2].id: ("73.00", "red"),
    }

    def product_assessment(product_id: int) -> DataQualityProductAssessment:
        score, rag_status = qualities.get(product_id, (None, "unknown"))
        has_score = score is not None
        return DataQualityProductAssessment(
            product_id=product_id,
            score=Decimal(score) if score is not None else None,
            rag_status=rag_status,
            coverage=Decimal("100.00") if has_score else Decimal("0.00"),
            asset_coverage=Decimal("100.00") if has_score else Decimal("0.00"),
            total_assets=1 if has_score else 0,
            assets_with_valid_assessments=1 if has_score else 0,
            assets_without_assessments=0 if has_score else 0,
            assets_with_unknown_assessments=0,
            total_checks=1 if has_score else 0,
            passed_checks=1 if has_score and rag_status == "green" else 0,
            warned_checks=1 if has_score and rag_status == "amber" else 0,
            failed_checks=1 if has_score and rag_status == "red" else 0,
            error_checks=0,
            missing_checks=0,
            assessed_at=None,
            assets=[],
            contributing_assets=[],
            unknown_assets=[],
        )

    monkeypatch.setattr(
        "app.data_quality.service.read_product_assessments",
        lambda _db, product_ids: {
            product_id: product_assessment(product_id) for product_id in product_ids
        },
    )
    highest = discover_data_products(
        db,
        search=prefix,
        domain_ids=[domain.id for domain in domains],
        owner_id=_actor.id,
        sort="quality-high",
        limit=1,
    )
    assert [item.id for item in highest.items] == [records[0].id]
    assert highest.total == 31
    assert highest.items[0].data_quality is not None
    assert highest.items[0].data_quality.score == Decimal("98.00")
    assert highest.quality_counts is not None
    assert highest.quality_counts.model_dump() == {
        "green": 1,
        "amber": 1,
        "red": 1,
        "unknown": 28,
    }

    filtered = discover_data_products(
        db,
        search=prefix,
        domain_ids=[domain.id for domain in domains],
        owner_id=_actor.id,
        sort="quality-low",
        quality_statuses=["red"],
        limit=1,
    )
    assert [item.id for item in filtered.items] == [records[2].id]
    assert filtered.total == 1
    assert filtered.quality_counts == highest.quality_counts

    second = discover_data_products(
        db,
        search=prefix,
        domain_ids=[domain.id for domain in domains],
        owner_id=_actor.id,
        sort="quality-high",
        offset=1,
        limit=1,
    )
    assert [item.id for item in second.items] == [records[1].id]
    lowest = discover_data_products(
        db,
        search=prefix,
        domain_ids=[domain.id for domain in domains],
        owner_id=_actor.id,
        sort="quality-low",
        limit=1,
    )
    assert [item.id for item in lowest.items] == [records[2].id]


def test_discovery_query_count_does_not_grow_with_visible_rows(catalogue) -> None:
    # Owner labels, filter counts and products use a fixed number of SQL round trips.
    db, _actor, _domains, _records, prefix = catalogue
    statements: list[str] = []
    # Real releases have outputs; warm their materialized quality before comparing read-only page sizes.
    discover_data_products(db, search=prefix, limit=1)

    def record(_conn, _cursor, statement, _parameters, _context, _many):
        # Observe this engine only; other tests/processes keep independent connections.
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        small = discover_data_products(db, search=prefix, limit=1)
        small_count = len(statements)
        statements.clear()
        large = discover_data_products(db, search=prefix, limit=20)
        assert len(statements) == small_count == 21
        assert len(small.items) == 1 and len(large.items) == 20
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_discovery_http_contract_and_validation(catalogue) -> None:
    # HTTP limits and typed filters protect the bounded query contract.
    db, actor, domains, _records, prefix = catalogue
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app)
        response = client.get(
            "/data-products/discovery",
            params={"search": prefix, "limit": 6, "offset": 24},
        )
        assert response.status_code == 200
        assert len(response.json()["items"]) == 6
        assert response.json()["total"] == 31
        for params in (
            {"limit": 101},
            {"offset": -1},
            {"sort": "invalid"},
            {"publication_methods": "api"},
            {"version_scope": "latest"},
            {"classifications": "private"},
            {"quality_statuses": "invalid"},
            {"statuses": "invalid"},
            {"types": "invalid"},
            {"domain_ids": -1},
        ):
            assert (
                client.get("/data-products/discovery", params=params).status_code == 422
            )
        batch = client.get(
            "/authorization/capabilities/domains",
            params=[
                ("resource_type", "data_product"),
                *[("domain_ids", str(d.id)) for d in domains],
            ],
        )
        assert batch.status_code == 200
        assert len(batch.json()["items"]) == 2
        assert (
            client.get(
                "/authorization/capabilities/domains",
                params={"resource_type": "data_product", "domain_ids": 0},
            ).status_code
            == 422
        )
    finally:
        app.dependency_overrides.clear()


def test_name_definition_only_search_excludes_metadata_matches_before_paging(
    catalogue,
) -> None:
    db, actor, domains, records, prefix = catalogue
    records[0].name = f"{prefix} Finance output"
    records[2].definition = "Reviewed finance records"
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app)
        path = "/data-products/discovery"
        params = {"search": " FINANCE ", "domain_ids": domains[0].id, "limit": 1}
        assert client.get(path, params=params).json()["total"] == 16
        params["name_definition_only"] = "true"
        pages = [
            client.get(path, params={**params, "offset": offset}) for offset in (0, 1)
        ]
        assert all(response.status_code == 200 for response in pages)
        assert all(response.json()["total"] == 2 for response in pages)
        assert {response.json()["items"][0]["id"] for response in pages} == {
            records[0].id,
            records[2].id,
        }
    finally:
        app.dependency_overrides.clear()


def test_family_pagination_metrics_and_creation_route_scope(catalogue) -> None:
    # Shared family membership changes presentation, never entry or creation-route totals.
    db, actor, _domains, records, prefix = catalogue
    successor = DataProduct(
        name=f"{prefix} 00 successor",
        definition="Working next major",
        family_id=records[1].family_id,
        major_version=2,
        predecessor_id=records[1].id,
        type=records[1].type,
        status="build",
        update_frequency="daily",
        data_product_owner_id=actor.id,
        domain_id=records[1].domain_id,
        certification_status=False,
        icon="database",
    )
    db.add(successor)
    db.flush()
    shared_asset = db.scalar(
        select(DataProductAsset.asset_id).where(
            DataProductAsset.data_product_id == records[1].id
        )
    )
    assert shared_asset is not None
    db.add(DataProductAsset(data_product_id=successor.id, asset_id=shared_asset))
    db.flush()
    flat = discover_data_products(db, search=prefix, limit=1)
    grouped = discover_data_products(db, search=prefix, grouped=True, limit=2)
    assert grouped.total == flat.total == 32
    assert grouped.family_count == flat.family_count == 31
    assert grouped.summary == flat.summary
    assert flat.summary.published == 15
    assert flat.summary.programmatic_created == 1
    assert flat.summary.steward_created == 31
    assert grouped.pagination_unit == "families"
    assert grouped.pagination_total == 31
    assert len(grouped.groups) == 2
    family_rows = [p for p in grouped.items if p.family_id == records[1].family_id]
    assert [p.major_version for p in family_rows] == [2, 1]
    assert family_rows[0].proposed_version == "2.0.0"
    assert family_rows[0].current_published_version is None
    assert family_rows[0].predecessor is not None
    assert family_rows[0].predecessor.id == records[1].id
    assert [p.asset_count for p in family_rows] == [1, 1]
    hidden = discover_data_products(
        db, search=prefix, visibility=DataProduct.id == successor.id
    )
    assert hidden.total == hidden.family_count == 1
    assert hidden.items[0].predecessor is None
    assert hidden.items[0].predecessor_id is None
    assert (
        discover_data_products(
            db, search=prefix, classifications=["UNCLASSIFIED"]
        ).total
        == 32
    )
    public_class = discover_data_products(db, search=prefix, classifications=["PUBLIC"])
    assert public_class.total == 0
    assert public_class.quality_counts is not None
    assert sum(public_class.quality_counts.model_dump().values()) == 0
    next_page = discover_data_products(
        db, search=prefix, grouped=True, offset=2, limit=2
    )
    assert records[1].family_id not in {g.family_id for g in next_page.groups}
    programmatic = discover_data_products(
        db, search=prefix, publication_methods=["programmatic"]
    )
    assert programmatic.total == 1
    assert programmatic.summary.published == 0
    assert programmatic.items[0].current_release_id is None
    assert programmatic.items[0].can_view_declaration is False


def test_latest_visible_published_major_is_numeric_before_row_filters(
    catalogue,
) -> None:
    # Selection ignores working successors and must not fall back when the latest major fails a filter.
    db, actor, _domains, records, prefix = catalogue
    family = records[1]
    previous = family
    for major in range(2, 12):
        product = DataProduct(
            name=f"{prefix} numeric major {major}",
            definition="Numeric scope fixture",
            family_id=family.family_id,
            major_version=major,
            predecessor_id=previous.id,
            type=family.type,
            status="build",
            update_frequency="daily",
            data_product_owner_id=actor.id,
            domain_id=family.domain_id,
            certification_status=major == 2,
            icon="database",
        )
        db.add(product)
        db.flush()
        if major != 11:
            publish_fixture(db, product)
        previous = product
    db.flush()
    scope = {
        "search": prefix,
        "version_scope": "latest_published",
        "visibility": DataProduct.family_id == family.family_id,
    }
    latest = discover_data_products(db, **scope)
    assert [p.major_version for p in latest.items] == [10]
    assert latest.items[0].current_published_version == "10.0.0"
    assert discover_data_products(db, **scope, certifications=[True]).total == 0
    visible = discover_data_products(
        db,
        search=prefix,
        version_scope="latest_published",
        visibility=(DataProduct.family_id == family.family_id)
        & (DataProduct.major_version < 3),
    )
    assert [p.major_version for p in visible.items] == [2]
    # Forward lifecycle keeps release access and cannot cause fallback to an older Published major.
    latest_model = db.get(DataProduct, latest.items[0].id)
    assert latest_model is not None
    latest_model.status = "retired"
    db.flush()
    retired = discover_data_products(db, **scope, actor=actor)
    assert retired.items[0].status == "retired"
    assert retired.items[0].can_view_declaration is True
    assert retired.items[0].declaration_available is True
    assert discover_data_products(db, **scope, statuses=["published"]).total == 0
    # Environment has a separate numeric series and never suppresses catalog's latest major.
    alternate = DataProduct(
        name=f"{prefix} alternate",
        definition="Environment fixture",
        family_id=family.family_id,
        major_version=1,
        environment="sandbox",
        type=family.type,
        status="build",
        update_frequency="daily",
        data_product_owner_id=actor.id,
        domain_id=family.domain_id,
        certification_status=False,
        icon="database",
    )
    db.add(alternate)
    db.flush()
    db.flush()
    both = discover_data_products(
        db,
        search=prefix,
        visibility=DataProduct.family_id == family.family_id,
        grouped=True,
    )
    assert {(g.family_id, g.environment) for g in both.groups} == {
        (family.family_id, "catalog"),
        (family.family_id, "sandbox"),
    }
    assert [p.major_version for p in discover_data_products(db, **scope).items] == [10]


def test_catalogue_release_authority_and_hidden_predecessor(catalogue) -> None:
    # Reader/administrator affordances follow server authority; missing evidence never becomes a draft.
    db, actor, domains, records, prefix = catalogue
    published = records[1]
    guest = discover_data_products(db, search=prefix, actor=actor, limit=31)
    by_id = {p.id: p for p in guest.items}
    assert by_id[published.id].current_release_id is not None
    assert by_id[published.id].declaration_available is True
    assert by_id[published.id].can_view_declaration is True
    assert by_id[published.id].can_delete is False
    assert by_id[published.id].can_create_major is False
    assert by_id[records[0].id].can_edit is True
    assert by_id[published.id].asset_count == 1
    actor.role = "admin"
    db.flush()
    admin = discover_data_products(db, search=prefix, actor=actor, limit=31)
    by_id = {p.id: p for p in admin.items}
    assert by_id[published.id].can_create_major is True
    assert by_id[published.id].can_delete is False
    assert by_id[records[0].id].can_delete is True
    assert by_id[records[0].id].can_view_declaration is False
    # Anonymous callers may browse the public catalog but declaration reads still require sign-in.
    public = discover_data_products(
        db, search=prefix, visibility=DataProduct.domain_id == domains[1].id
    )
    assert all(not p.can_view_declaration and not p.can_edit for p in public.items)
    assert public.summary.entries == 15


@pytest.mark.parametrize("prefix", ["/public", "/api/public"])
def test_public_profile_responsibilities_follow_catalogue_domain_visibility(
    catalogue, monkeypatch, prefix
):
    # The fixture publishes Products in one Domain and keeps the other's Products in Design.
    db, actor, domains, _records, _prefix = catalogue
    hidden, published = domains
    public_assignment = UserDomainResponsibility(
        user_id=actor.id, domain_id=published.id, role="data_domain_owner"
    )
    hidden_assignment = UserDomainResponsibility(
        user_id=actor.id, domain_id=hidden.id, role="lead_data_steward"
    )
    db.add_all([public_assignment, hidden_assignment])
    db.flush()
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)

    with TestClient(app) as client:
        assert client.get(f"{prefix}/domains/{hidden.id}").status_code == 404
        assert client.get(f"{prefix}/domains/{published.id}").status_code == 200
        response = client.get(f"{prefix}/users/{actor.id}")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        responsibilities = response.json()["roles_and_responsibilities"]
        assert responsibilities["total"] == 1
        assert [item["id"] for item in responsibilities["items"]] == [
            public_assignment.id
        ]
        assert responsibilities["items"][0]["domain"] == {
            "id": published.id,
            "name": published.name,
        }
        assert hidden.name not in response.text

        # The signed-in profile retains the existing responsibilities contract.
        monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: actor)
        authenticated = client.get(f"/api/users/{actor.id}")
        assert authenticated.status_code == 200
        signed_in = authenticated.json()["roles_and_responsibilities"]
        assert signed_in["total"] == 3
        assert {item["domain"]["id"] for item in signed_in["items"]} == {
            hidden.id,
            published.id,
        }
        assert hidden_assignment.id in {item["id"] for item in signed_in["items"]}
