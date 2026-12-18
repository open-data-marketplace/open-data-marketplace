"""Exercise real API handlers and visibility SQL against isolated PostgreSQL, not mock responses."""

from collections.abc import Iterator
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.main import app
from app.search.schemas import SearchResultItem
from app.users.model import User
from tests.access_modes_fixture import PASSWORD, build_access_records

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture
def catalogue(
    committed_catalogue,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, dict[str, int | str]]]:
    # Rollback includes login/session commits, without resetting other tests' data.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    from app.markdown import router as markdown_router
    from app.markdown.renderer import URLs

    monkeypatch.setattr(
        markdown_router, "public_urls", lambda: URLs("https://catalog.example")
    )
    with committed_catalogue.connect() as connection, connection.begin():
        # MySQL SAVEPOINT alone need not begin a physical transaction before the first write.
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            records = build_access_records(db)
            previous = app.dependency_overrides.copy()
            app.dependency_overrides[get_db] = lambda: db
            try:
                yield TestClient(app, headers={"X-Marketplace-CSRF": "1"}), records
            finally:
                app.dependency_overrides.clear()
                app.dependency_overrides.update(previous)


def test_anonymous_asset_catalogue_matches_guest_and_admin_across_all_pages(catalogue):
    # Discovery must include all 1,037 records, not only active PUBLIC-classified Assets.
    from app.assets.model import Asset

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    public_asset = db.get(Asset, ids["asset"])
    internal_asset = db.get(Asset, ids["hidden_asset"])
    assert public_asset is not None and internal_asset is not None
    prefix = f"all-assets-{ids['user']}"
    public_asset.name = internal_asset.name = prefix
    records = [
        Asset(
            name=prefix,
            asset_type_id=public_asset.asset_type_id,
            status=state,
            origin="manual",
            external_qualified_name="HIDDEN_CONNECTOR_PATH",
            metadata_json={"secret": "HIDDEN_METADATA"},
        )
        for state in ("active", "deprecated", "archived", "missing")
        for _ in range(259 if state != "missing" else 258)
    ]
    db.add_all(records)
    db.flush()
    expected_ids = sorted(
        [public_asset.id, internal_asset.id, *[r.id for r in records]]
    )
    assert len(expected_ids) == 1037
    params = {"search": prefix, "limit": 100}
    seen = []
    for offset in range(0, 1037, 100):
        response = client.get("/api/public/assets", params={**params, "offset": offset})
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1037
        assert "HIDDEN_" not in response.text
        seen.extend(row["id"] for row in response.json()["items"])
    assert seen == expected_ids

    # Every lifecycle state is selectable and readable without exposing connector internals.
    for state in ("active", "deprecated", "archived", "missing"):
        response = client.get(
            "/api/public/assets", params={**params, "statuses": state}
        )
        assert response.status_code == 200, response.text
        expected = [
            r for r in [public_asset, internal_asset, *records] if r.status == state
        ]
        assert response.json()["total"] == len(expected)
        assert all(row["status"] == state for row in response.json()["items"])
        detail = client.get(f"/api/public/assets/{expected[-1].id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["metadata_json"] is None
        assert (
            detail.json()["external_qualified_name"]
            == expected[-1].external_qualified_name
        )
    types = client.get("/api/public/asset-types")
    assert types.status_code == 200, types.text
    asset_type = next(
        row for row in types.json()["items"] if row["id"] == public_asset.asset_type_id
    )
    assert asset_type["asset_count"] >= 1037

    # The same corpus serves signed-in Guests and administrators; anonymous writes stay gated.
    assert (
        client.patch(
            f"/api/assets/{public_asset.id}", json={"name": "Denied"}
        ).status_code
        == 401
    )
    login = client.post(
        "/api/auth/login", json={"username": ids["username"], "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    for role in ("guest", "admin"):
        actor = db.get(User, ids["user"])
        assert actor is not None
        actor.role = role
        db.flush()
        response = client.get("/api/assets", params=params)
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1037
        assert [row["id"] for row in response.json()["items"]] == expected_ids[:100]
        if role == "guest":
            assert (
                client.patch(
                    f"/api/assets/{public_asset.id}", json={"name": "Denied"}
                ).status_code
                == 403
            )


def test_public_quality_landing_details_and_product_filters(catalogue):
    # Real quality history is readable publicly without disclosing connector data or drafts.
    from datetime import UTC, datetime

    from app.data_quality.model import DataQualityCheck
    from app.data_quality.schemas import (
        DataQualityExecutionCreate,
        DataQualityResultInput,
    )
    from app.data_quality.service import create_seed_execution

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    checks = [
        DataQualityCheck(
            asset_id=int(ids[key]),
            name=f"Public quality {key}",
            severity="critical",
            description="Asset-scoped evidence for customers",
        )
        for key in ("asset", "hidden_asset")
    ]
    db.add_all(checks)
    db.flush()
    # A monitored Asset can have no execution yet; it must not be excluded as unassessed.
    from app.assets.model import Asset

    original_asset = db.get(Asset, ids["asset"])
    assert original_asset is not None
    pending = Asset(
        name=f"Pending monitored quality {ids['user']}",
        asset_type_id=original_asset.asset_type_id,
        status="active",
        origin="manual",
    )
    db.add(pending)
    db.flush()
    db.add(DataQualityCheck(asset_id=pending.id, name="Pending quality check"))
    db.flush()
    now = datetime.now(UTC)
    execution = create_seed_execution(
        db,
        DataQualityExecutionCreate(
            started_at=now,
            completed_at=now,
            results=[
                DataQualityResultInput(check_id=checks[0].id, outcome="pass"),
                DataQualityResultInput(check_id=checks[1].id, outcome="fail"),
            ],
        ),
    )
    for prefix in ("/api", "/api/public"):
        monitored = client.get(
            f"{prefix}/data-quality/overview",
            params={"monitored_only": "true", "search": pending.name},
        )
        assert monitored.status_code == 200, monitored.text
        assert monitored.json()["total"] == 1
        assert monitored.json()["items"][0]["asset"]["id"] == pending.id
        assert monitored.json()["items"][0]["rag_status"] == "unknown"
        assert monitored.json()["items"][0]["active_checks"] == 1
    for prefix in ("/api/public", "/api"):
        overview = client.get(
            f"{prefix}/data-quality/overview",
            params={"search": "Public customer table"},
        )
        assert overview.status_code == 200, overview.text
        assert overview.headers["cache-control"] == "no-store"
        item = next(
            row
            for row in overview.json()["items"]
            if row["asset"]["id"] == ids["asset"]
        )
        assert item["score"] == "100.00"
        assert item["asset_record"]["external_qualified_name"] is None
        assert item["asset_record"]["metadata_json"] is None
        for path in (
            "/data-quality/summary",
            "/data-quality/trend",
            "/data-quality/domains/overview",
            f"/data-quality/assets/{ids['asset']}/assessment",
            f"/data-quality/assets/{ids['asset']}/history",
            f"/assets/{ids['asset']}/data-quality",
            f"/data-quality/checks?asset_id={ids['asset']}",
            f"/data-quality/checks/{checks[0].id}",
            f"/data-quality/checks/{checks[0].id}/results",
            f"/data-quality/results/{execution.results[0].id}",
            f"/data-quality/executions?asset_id={ids['asset']}",
            f"/data-quality/executions/{execution.id}",
        ):
            response = client.get(f"{prefix}{path}")
            assert response.status_code == 200, (path, response.text)
            assert response.headers["cache-control"] == "no-store"
            assert "HIDDEN_CONNECTOR_PATH" not in response.text
            assert "HIDDEN_METADATA" not in response.text

        # A run shared by two Assets stays unique and never mixes their outcomes.
        scoped = client.get(
            f"{prefix}/data-quality/executions", params={"asset_id": ids["asset"]}
        )
        assert scoped.status_code == 200, scoped.text
        assert scoped.json()["total"] == 1
        assert [row["check_id"] for row in scoped.json()["items"][0]["results"]] == [
            checks[0].id
        ]
        complete_run = client.get(f"{prefix}/data-quality/executions/{execution.id}")
        assert complete_run.status_code == 200, complete_run.text
        assert len(complete_run.json()["results"]) == 2
        # Anonymous discovery matches public check names without indexing private descriptions.
        filtered = client.get(
            f"{prefix}/data-quality/checks",
            params={"asset_id": ids["asset"], "search": checks[0].name},
        )
        assert filtered.status_code == 200, filtered.text
        assert filtered.json()["total"] == 1
        private_match = client.get(
            f"{prefix}/data-quality/checks",
            params={"asset_id": ids["asset"], "search": checks[0].description},
        )
        assert private_match.status_code == 200, private_match.text
        assert private_match.json()["total"] == 0
        missing = client.get(
            f"{prefix}/data-quality/checks",
            params={"asset_id": pending.id, "latest_outcome": "not_evaluated"},
        )
        assert missing.status_code == 200, missing.text
        assert missing.json()["total"] == 1
        assert missing.json()["items"][0]["latest_result"] is None
        history_trend = client.get(
            f"{prefix}/data-quality/trend",
            params={"asset_id": ids["asset"], "days": 90},
        )
        assert history_trend.status_code == 200, history_trend.text
        assert len(history_trend.json()["points"]) == 90
        assert history_trend.json()["points"][-1]["rag_status"] == "green"
        assert history_trend.json()["points"][-1]["average_score"] == "100.00"
        assert history_trend.json()["points"][-1]["coverage"] == "100.00"
        assert history_trend.json()["points"][-1]["assessed_at"] is not None
        assert (
            client.get(
                f"{prefix}/data-quality/trend",
                params={"asset_id": ids["asset"], "days": 91},
            ).status_code
            == 422
        )

    product = client.get(
        f"/api/public/data-quality/products/{ids['product']}/assessment"
    )
    assert product.status_code == 200, product.text
    assert product.json()["rag_status"] == "red"
    assert product.json()["total_assets"] == 2
    assert (
        client.get(
            f"/api/public/data-quality/products/{ids['draft_product']}/assessment"
        ).status_code
        == 404
    )
    params = {
        "search": "Public customer data product",
        "quality_statuses": "red",
        "domain_ids": str(ids["domain"]),
    }
    page = client.get("/api/public/data-products/discovery", params=params)
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 1
    assert page.json()["items"][0]["id"] == ids["product"]
    assert page.json()["items"][0]["data_quality"]["rag_status"] == "red"
    assert page.json()["quality_counts"]["red"] == 1
    params["quality_statuses"] = "green"
    empty = client.get("/api/public/data-products/discovery", params=params)
    assert empty.status_code == 200, empty.text
    assert empty.json()["total"] == 0
    sorted_page = client.get(
        "/api/public/data-products/discovery",
        params={
            "search": "Public customer data product",
            "sort": "quality-low",
            "domain_ids": str(ids["domain"]),
        },
    )
    assert sorted_page.status_code == 200, sorted_page.text
    assert (
        sorted_page.json()["items"][0]["data_quality"]
        == page.json()["items"][0]["data_quality"]
    )


@pytest.mark.parametrize("microsecond", [100_000, 900_000])
def test_current_quality_assessment_is_immediately_visible_in_trend(
    catalogue, monkeypatch, microsecond
):
    # Persisted snapshots must not move into the future when MySQL rounds fractional seconds.
    from datetime import UTC, datetime

    from sqlalchemy import select

    from app.data_quality import scoring, service
    from app.data_quality.model import DataQualityAssessment, DataQualityCheck
    from app.data_quality.schemas import (
        DataQualityExecutionCreate,
        DataQualityResultInput,
    )

    now = datetime(2026, 10, 28, 8, microsecond=microsecond)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.replace(tzinfo=tz)

    monkeypatch.setattr(service, "datetime", FixedDateTime)
    monkeypatch.setattr(scoring, "datetime", FixedDateTime)
    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    check = DataQualityCheck(asset_id=int(ids["asset"]), name="Immediate quality")
    db.add(check)
    db.flush()
    service.create_seed_execution(
        db,
        DataQualityExecutionCreate(
            started_at=now.replace(tzinfo=UTC),
            completed_at=now.replace(tzinfo=UTC),
            results=[DataQualityResultInput(check_id=check.id, outcome="pass")],
        ),
    )
    assessment = client.get(f"/api/data-quality/assets/{ids['asset']}/assessment")
    assert assessment.status_code == 200, assessment.text
    assert assessment.json()["rag_status"] == "green"
    stored = db.scalar(
        select(DataQualityAssessment.assessed_at).where(
            DataQualityAssessment.asset_id == ids["asset"],
            DataQualityAssessment.record_status == "current",
        )
    )
    assert stored == now.replace(microsecond=0)
    for prefix in ("/api", "/api/public"):
        response = client.get(
            f"{prefix}/data-quality/trend",
            params={"asset_id": ids["asset"], "days": 1},
        )
        assert response.status_code == 200, response.text
        assert response.json()["points"][-1]["rag_status"] == "green"
        assert response.json()["points"][-1]["average_score"] == "100.00"


def test_public_lists_traverse_visible_ids_once(catalogue):
    # Populate every nested list and leave private and draft siblings outside the page.
    from app.data_products.model import DataProductBusinessTerm
    from app.domains.model import Domain
    from app.glossaries.model import Glossary
    from app.tags.models import TagAssignment

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    domain = Domain(
        name="Second domain", description="Context", functional_owner_id=ids["user"]
    )
    db.add(domain)
    db.flush()
    children = [
        Glossary(
            name=f"Child {number}",
            description="Child vocabulary",
            domain_id=ids["domain"],
            glossary_parent_id=ids["glossary"],
            glossary_owner_id=ids["user"],
            status="public",
        )
        for number in (2, 1)
    ]
    other = Glossary(
        name="Second vocabulary",
        description="Visible domain",
        domain_id=domain.id,
        glossary_owner_id=ids["user"],
        status="public",
    )
    db.add_all([*children, other])
    db.get_one(Glossary, ids["private_glossary"]).glossary_parent_id = ids["glossary"]
    # CDE Assets follow the published Product link. Both active Tags remain discoverable.
    db.add(
        DataProductBusinessTerm(
            business_term_id=ids["term"],
            data_product_id=ids["product"],
            state="published",
            created_by_user_id=ids["user"],
            updated_by_user_id=ids["user"],
        )
    )
    db.add(
        TagAssignment(
            tag_id=ids["hidden_tag"],
            entity_type="data_product",
            entity_id=ids["product"],
            assigned_by=ids["user"],
        )
    )
    db.flush()
    assets = [ids["asset"], ids["hidden_asset"]]
    expected = {
        "domains": [ids["domain"], domain.id],
        "data-products": [
            ids["product"],
            ids["internal_product"],
            ids["unclassified_product"],
        ],
        f"data-products/{ids['product']}/assets": assets,
        "glossaries": [ids["glossary"], other.id, *(child.id for child in children)],
        f"glossaries/{ids['glossary']}/children": [child.id for child in children],
        f"tags/entities/data_product/{ids['product']}": [ids["tag"], ids["hidden_tag"]],
        f"critical-data-elements/{ids['cde']}/assets": assets,
    }
    # The module catalogue can already contain other published records. Compare global
    # singleton pages to the whole visible list while checking our own membership explicitly.
    for path, identities in expected.items():
        if path in {"domains", "data-products", "glossaries"}:
            response = client.get(f"/api/public/{path}", params={"limit": 1000})
            assert response.status_code == 200, response.text
            visible = [row["id"] for row in response.json()]
            assert set(identities) <= set(visible)
            assert visible == sorted(set(visible))
            if path == "data-products":
                assert ids["draft_product"] not in visible
            if path == "glossaries":
                assert ids["private_glossary"] not in visible
            identities = visible
        for offset, identity in enumerate([*sorted(identities), None]):
            response = client.get(
                f"/api/public/{path}", params={"limit": 1, "offset": offset}
            )
            assert response.status_code == 200, (path, response.text)
            page = response.json()
            if isinstance(page, dict):
                assert page["total"] == len(identities)
                page = page["items"]
            assert [item.get("asset", item)["id"] for item in page] == (
                [] if identity is None else [identity]
            ), (path, offset)


def _classified_assets(ids: dict[str, int | str]) -> list[int]:
    # Give one hundred Assets direct, Tag-inherited, or overlapping PUBLIC origins.
    from sqlalchemy import select

    from app.assets.model import Asset
    from app.classifications.model import Classification, ClassificationAssignment
    from app.tags.models import TagAssignment

    db: Session = app.dependency_overrides[get_db]()
    asset_type = db.get_one(Asset, ids["asset"]).asset_type_id
    level = db.scalar(select(Classification.id).where(Classification.code == "PUBLIC"))
    assets = [
        Asset(name=f"Origin budget {i:03}", asset_type_id=asset_type)
        for i in range(100)
    ]
    db.add_all(assets)
    db.flush()
    for i, asset in enumerate(assets):
        if i % 3 != 1:
            db.add(
                ClassificationAssignment(
                    target_type="DATA_ASSET",
                    target_id=asset.id,
                    classification_id=level,
                    created_by=ids["user"],
                )
            )
        if i % 3 != 0:
            db.add(
                TagAssignment(
                    tag_id=ids["tag"],
                    entity_type="data_asset",
                    entity_id=asset.id,
                    assigned_by=ids["user"],
                )
            )
    db.flush()
    return [asset.id for asset in assets]


def test_public_classification_page_budget(catalogue):
    # The same five reads cover groups, results, two facets and the filtered total.
    from sqlalchemy import event

    client, ids = catalogue
    expected = _classified_assets(ids)
    db: Session = app.dependency_overrides[get_db]()
    connection = db.connection()
    path = "/api/public/classifications/PUBLIC/entities"
    params = {
        "search": "Origin budget",
        "sort": "name-asc",
        "entity_type": "data_asset",
    }
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        # Count only reads on the request's isolated connection.
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            statements.append(statement)

    for size in (1, 20, 100):
        statements.clear()
        event.listen(connection, "before_cursor_execute", record)
        try:
            response = client.get(path, params={**params, "limit": size})
        finally:
            event.remove(connection, "before_cursor_execute", record)
        assert response.status_code == 200, response.text
        page = response.json()
        assert len(statements) == 5
        assert page["total"] == page["counts"]["data_assets"] == 100
        assert page["facets"]["asset_types"][0]["count"] == 100
        assert [row["id"] for row in page["results"]] == expected[:size]
        for i, row in enumerate(page["results"]):
            assert row["effective_classification"] == "PUBLIC"
            assert row["direct_classification"] == ("PUBLIC" if i % 3 != 1 else None)
            assert row["is_inherited"] is (i % 3 != 0)

    # Direct and inherited populations overlap when the Tag and Asset agree.
    for origin, excluded in (("direct", 1), ("inherited", 0)):
        filtered = client.get(
            path, params={**params, "classification_origin": origin, "limit": 100}
        ).json()
        matches = [identity for i, identity in enumerate(expected) if i % 3 != excluded]
        assert [row["id"] for row in filtered["results"]] == matches
        assert filtered["total"] == filtered["counts"]["data_assets"] == len(matches)
        assert filtered["facets"]["asset_types"][0]["count"] == len(matches)

    # Paging past the end preserves counts. Restricted levels never return public results.
    empty = client.get(path, params={**params, "offset": 100}).json()
    assert empty["total"] == 100 and empty["results"] == []
    restricted = client.get("/api/public/classifications/INTERNAL/entities").json()
    assert restricted["total"] == 0 and not any(restricted["counts"].values())
    assert restricted["results"] == [] and restricted["facets"]["asset_types"] == []


def test_public_search_breaks_cross_type_ties_on_every_page(catalogue):
    # A Product and Asset can share a numeric ID, title and update time across separate tables.
    from sqlalchemy import select

    from app.assets.model import Asset
    from app.classifications.model import Classification, ClassificationAssignment
    from app.data_products.model import DataProduct
    from app.tags.models import TagAssignment
    from tests.publication_fixture import publish_fixture

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    identity = 1_000_000_000
    title = "Shared pagination identity"
    product = DataProduct(
        id=identity,
        name=title,
        definition="Page boundary",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=ids["user"],
        domain_id=ids["domain"],
        certification_status=False,
        status="design",
    )
    db.add(product)
    publish_fixture(db, product)
    db.refresh(product)
    asset = Asset(
        id=identity,
        name=title,
        asset_type_id=db.get_one(Asset, ids["asset"]).asset_type_id,
        updated_at=product.updated_at,
    )
    db.add(asset)
    db.flush()
    # Classify and tag both targets so the same tie reaches all three public searches.
    level = db.scalar(select(Classification.id).where(Classification.code == "PUBLIC"))
    for kind in ("data_product", "data_asset"):
        db.add(
            ClassificationAssignment(
                target_type=kind.upper(),
                target_id=identity,
                classification_id=level,
                created_by=ids["user"],
            )
        )
        db.add(
            TagAssignment(
                tag_id=ids["tag"],
                entity_type=kind,
                entity_id=identity,
                assigned_by=ids["user"],
            )
        )
    db.flush()
    db.refresh(asset)
    assert asset.updated_at == product.updated_at
    for path, filters in [
        ("search", {"q": title}),
        (f"tags/{ids['tag']}/results", {"q": title}),
        *(
            ("classifications/PUBLIC/entities", {"search": title, "sort": order})
            for order in ("updated", "name-asc", "name-desc")
        ),
    ]:
        for offset, kind in enumerate(("data_asset", "data_product")):
            response = client.get(
                f"/api/public/{path}", params={**filters, "limit": 1, "offset": offset}
            )
            assert response.status_code == 200, response.text
            page = response.json()
            assert page["total"] == 2, (path, page)
            assert [(row["entity_type"], row["id"]) for row in page["results"]] == [
                (kind, identity)
            ]


def test_public_visibility_lists_details_and_facets(catalogue):
    # Publication controls Product discovery; confidentiality labels do not hide published metadata.
    client, ids = catalogue
    page = client.get(
        "/api/public/data-products/discovery",
        params={"search": "customer", "domain_ids": ids["domain"]},
    )
    assert page.status_code == 200, page.text
    assert ids["product"] in [row["id"] for row in page.json()["items"]]
    for key in ["internal_product", "unclassified_product"]:
        assert client.get(f"/api/public/data-products/{ids[key]}").status_code == 200
    assert (
        client.get(f"/api/public/data-products/{ids['draft_product']}").status_code
        == 404
    )
    product = client.get(f"/api/public/data-products/{ids['product']}")
    assert product.status_code == 200
    assets = client.get(f"/api/public/data-products/{ids['product']}/assets")
    assert assets.status_code == 200, assets.text
    assert {row["asset"]["id"] for row in assets.json()["items"]} == {
        ids["asset"],
        ids["hidden_asset"],
    }
    assert "HIDDEN_DRAFT_PRODUCT" not in page.text
    assert "example.test" not in page.text


def test_published_terms_and_graph_do_not_leak_private_or_working_content(catalogue):
    # Published snapshots win over the mutable working fields, including graph counts and summaries.
    client, ids = catalogue
    for key in ["private_glossary", "private_term", "draft_term"]:
        category = "glossaries" if key == "private_glossary" else "business-terms"
        assert client.get(f"/api/public/{category}/{ids[key]}").status_code == 404
    response = client.get(f"/api/public/business-terms/{ids['term']}")
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Customer profile"
    assert response.json()["working_revision_id"] is None
    page = client.get(f"/api/public/glossaries/{ids['glossary']}/terms")
    assert page.status_code == 200, page.text
    assert {row["id"] for row in page.json()["items"]} == {ids["term"], ids["neighbor"]}
    for path in [
        f"/api/public/glossaries/{ids['glossary']}/graph",
        f"/api/public/business-terms/{ids['term']}/graph",
    ]:
        graph = client.get(path)
        assert graph.status_code == 200, graph.text
        assert ids["private_term"] not in [node["id"] for node in graph.json()["nodes"]]
        assert "HIDDEN_" not in graph.text


def test_public_linked_term_assets_preserve_catalogue_visibility(catalogue):
    # A relationship must not disclose a hidden Term or an Asset outside public discovery.
    from app.assets.history_service import finalize_history_unit, stage_existing_many
    from app.assets.model import Asset
    from app.business_terms.asset_mapping import BusinessTermAssetMapping

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    visible = db.get(Asset, ids["asset"])
    assert visible is not None
    visible.external_qualified_name = "catalog.schema.customer_profile"
    hidden = Asset(
        name="Excluded Asset",
        asset_type_id=visible.asset_type_id,
    )
    db.add(hidden)
    db.flush()
    # Exclusion is applied after discovery assigns the newly created record.
    stage_existing_many(db, [hidden])
    hidden.scan_eligible = False
    finalize_history_unit(db)
    db.add_all(
        [
            BusinessTermAssetMapping(business_term_id=ids["term"], asset_id=visible.id),
            BusinessTermAssetMapping(business_term_id=ids["term"], asset_id=hidden.id),
            BusinessTermAssetMapping(
                business_term_id=ids["private_term"], asset_id=visible.id
            ),
        ]
    )
    db.flush()
    url = f"/api/public/business-terms/{ids['term']}/linked-assets"
    response = client.get(url, params={"limit": 1})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == visible.id
    assert data["items"][0]["qualified_name"] == "catalog.schema.customer_profile"
    assert data["items"][0]["asset_type"]
    assert client.get(url, params={"offset": 1}).json() == {"items": [], "total": 1}
    for key in ("private_term", "draft_term"):
        assert (
            client.get(
                f"/api/public/business-terms/{ids[key]}/linked-assets"
            ).status_code
            == 404
        )


def test_guest_domain_descriptions_preserve_public_visibility(catalogue):
    # Approved Domain prose is shared across guest views without disclosing private parent context.
    from app.domains.model import Domain

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    domain = db.get(Domain, ids["domain"])
    assert domain is not None
    description = "Customer portfolios with literal 100%_scope coverage."
    domain.description = description
    parent = Domain(
        name="HIDDEN_PARENT_DOMAIN",
        description="HIDDEN_PARENT_DESCRIPTION",
        functional_owner_id=int(ids["user"]),
    )
    db.add(parent)
    db.flush()
    domain.parent_domain_id = parent.id
    db.flush()

    detail = client.get(f"/api/public/domains/{domain.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["description"] == description
    assert detail.json()["parent_domain_id"] is None
    listing = client.get("/api/public/domains")
    assert listing.status_code == 200, listing.text
    assert (
        next(row for row in listing.json() if row["id"] == domain.id)["description"]
        == description
    )
    for prefix in ("/api", "/api/public"):
        overview = client.get(
            f"{prefix}/data-quality/domains/overview",
            params={"search": "100%_scope"},
        )
        assert overview.status_code == 200, overview.text
        assert overview.json()["total"] == 1
        assert overview.json()["items"][0]["description"] == description

    search = client.get("/api/public/search", params={"q": "100%_scope"})
    assert search.status_code == 200, search.text
    assert search.json()["total"] == 1
    assert search.json()["results"][0]["description"] == description
    document = client.get(f"/markdown/domains/{domain.id}.md")
    assert document.status_code == 200, document.text
    assert description in unescape(document.text)
    assert client.get(f"/api/public/domains/{parent.id}").status_code == 404
    assert client.get(f"/markdown/domains/{parent.id}.md").status_code == 404
    hidden = client.get("/api/public/search", params={"q": "HIDDEN_PARENT"})
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["total"] == 0


def test_search_counts_and_asset_projection(catalogue):
    # Public search, detail, lineage and domain context never serialize connector or private metadata.
    client, ids = catalogue
    search = client.get(f"/api/public/search?q=HIDDEN_&domain_ids={ids['domain']}")
    assert search.status_code == 200, search.text
    assert search.json()["total"] == 2, search.text
    assert {row["id"] for row in search.json()["results"]} == {
        ids["internal_product"],
        ids["unclassified_product"],
    }
    detail = client.get(f"/api/public/assets/{ids['asset']}")
    assert detail.status_code == 200, detail.text
    assert "HIDDEN_METADATA" not in detail.text
    assert detail.json()["metadata_json"] is None
    assert detail.json()["external_qualified_name"].startswith("HIDDEN_CONNECTOR_PATH_")
    assert detail.json()["source_system"]["name"].startswith("Access catalogue source")
    assert detail.json()["data_product"]["id"] == ids["product"]
    graph = client.get(f"/api/public/assets/{ids['asset']}/lineage")
    assert graph.status_code == 200, graph.text
    assert ids["hidden_asset"] in [node["id"] for node in graph.json()["nodes"]]
    assert len(graph.json()["edges"]) == 1
    assert "HIDDEN_" not in client.get(f"/api/public/domains/{ids['domain']}").text


def test_asset_classification_does_not_restrict_catalogue_discovery(catalogue):
    # Classification describes confidentiality without hiding Asset catalogue records.
    from app.assets.model import Asset

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    internal_asset = db.get(Asset, ids["hidden_asset"])
    assert internal_asset is not None
    internal_asset.name = f"Internal catalogue asset {ids['user']}"
    db.flush()
    assert client.get(f"/api/public/assets/{ids['hidden_asset']}").status_code == 200
    search = client.get(
        "/api/public/search",
        params={"q": internal_asset.name, "entity_type": "data_asset"},
    )
    assert search.status_code == 200, search.text
    assert ids["hidden_asset"] in [row["id"] for row in search.json()["results"]]
    suggestions = client.get(
        "/api/public/search/suggestions",
        params={"q": internal_asset.name, "entity_type": "data_asset"},
    )
    assert suggestions.status_code == 200, suggestions.text
    assert ids["hidden_asset"] in [row["id"] for row in suggestions.json()]
    lineage = client.get(f"/api/public/assets/{ids['asset']}/lineage")
    assert lineage.status_code == 200, lineage.text
    assert ids["hidden_asset"] in [row["id"] for row in lineage.json()["nodes"]]
    assert all(row["metadata"] is None for row in lineage.json()["edges"])
    assets = client.get(f"/api/public/data-products/{ids['product']}/assets")
    assert assets.status_code == 200, assets.text
    assert {ids["asset"], ids["hidden_asset"]} <= {
        row["asset"]["id"] for row in assets.json()["items"]
    }
    batch = client.post(
        "/api/public/classifications/effective/batch",
        json={
            "targets": [{"target_type": "DATA_ASSET", "target_id": ids["hidden_asset"]}]
        },
    )
    assert batch.status_code == 200, batch.text


def test_real_login_write_authorization_private_gate_and_logout(catalogue, monkeypatch):
    # A valid session restores normal catalogue reads but still cannot grant a Guest administrator authority.
    client, ids = catalogue
    response = client.post(
        "/api/auth/login", json={"username": ids["username"], "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    assert client.get("/api/auth/session").json()["id"] == ids["user"]
    assert (
        client.get(f"/api/data-products/{ids['internal_product']}").status_code == 200
    )
    assert (
        client.post(
            "/api/domains",
            json={
                "name": "Denied",
                "description": "",
                "functional_owner_id": ids["user"],
            },
        ).status_code
        == 403
    )
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    assert client.get("/api/public/data-products").status_code == 200
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/public/data-products").status_code == 401
    assert client.get("/markdown/index.md").status_code == 401


def test_public_tag_overview_includes_color_and_excludes_inactive_definitions(
    catalogue,
):
    # Anonymous discovery exposes the color of active Tags and keeps inactive Tags out of counts.
    from app.tags.models import Tag

    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    active = db.get(Tag, ids["tag"])
    assert active is not None
    active.color = "#aabbcc"
    inactive = Tag(
        name=f"{active.name}-inactive",
        slug=f"{active.slug}-inactive",
        color="#886644",
        is_active=False,
    )
    db.add(inactive)
    db.commit()

    response = client.get("/api/public/tags/overview", params={"search": active.name})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == 1
    assert [(row["id"], row["color"], row["is_active"]) for row in data["items"]] == [
        (active.id, "#aabbcc", True)
    ]


def test_governance_scoped_results_and_markdown_share_approval(catalogue):
    # Active Tags and published Products remain public; proposed CDEs and private vocabulary stay hidden.
    client, ids = catalogue
    cde = client.get(f"/api/public/critical-data-elements/{ids['cde']}")
    assert cde.status_code == 200, cde.text
    assert cde.json()["business_term"]["name"] == "Customer profile"
    assert (
        client.get(
            f"/api/public/critical-data-elements/{ids['hidden_cde']}"
        ).status_code
        == 404
    )
    tag = client.get(f"/api/public/tags/{ids['tag']}")
    assert tag.status_code == 200, tag.text
    assert client.get(f"/api/public/tags/{ids['hidden_tag']}").status_code == 200
    overview = client.get(
        "/api/public/tags/overview", params={"search": tag.json()["name"]}
    )
    assert overview.status_code == 200, overview.text
    assert overview.json()["total"] == 1
    assert overview.json()["items"][0]["id"] == ids["tag"]
    assert overview.json()["items"][0]["asset_count"] == 0
    tags = client.get(f"/api/public/tags/entities/data_product/{ids['product']}")
    assert tags.status_code == 200, tags.text
    assert [row["id"] for row in tags.json()["items"]] == [ids["tag"]]
    for path in [
        "/api/public/classifications/PUBLIC/entities",
        f"/api/public/tags/{ids['tag']}/results",
        "/api/public/critical-data-elements?sort=name-asc",
        "/api/public/search?q=customer",
        "/markdown/index.md",
        f"/markdown/data-products/{ids['product']}.md",
        f"/markdown/business-terms/{ids['term']}.md",
    ]:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        for hidden in (
            "HIDDEN_PRIVATE_GLOSSARY",
            "HIDDEN_PRIVATE_TERM",
            "HIDDEN_DRAFT_TERM",
            "HIDDEN_DRAFT_PRODUCT",
            "HIDDEN_WORKING_NAME",
            "HIDDEN_WORKING_DEFINITION",
            "HIDDEN_PROPOSED_DESIGNATION",
            "HIDDEN_CONNECTOR_PATH",
            "HIDDEN_METADATA",
        ):
            assert hidden not in response.text, path
            assert hidden.replace("_", "&#95;") not in response.text, path
        assert "example.test" not in response.text, path
    assert (
        client.get(f"/markdown/data-products/{ids['internal_product']}.md").status_code
        == 200
    )
    search = client.get("/api/public/search?q=customer").json()
    assert any(row["id"] == ids["domain"] for row in search["facets"]["domains"])
    scoped = client.get(
        "/api/public/classifications/PUBLIC/entities?domain_ids=999999999"
    ).json()
    assert scoped["total"] == 0
    assert not any(scoped["counts"].values())


def test_public_relationship_lists_use_published_names(catalogue):
    # Lists and filter matches must never consult the working identity or reveal private endpoints.
    client, ids = catalogue
    response = client.get(
        f"/api/public/glossaries/{ids['glossary']}/relationships?subject=Customer"
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 1
    assert "HIDDEN_" not in response.text
    assert response.json()["items"][0]["subject_name"] == "Customer profile"
    assert response.json()["items"][0]["pending_retirement"] is False
    response = client.get(f"/api/public/business-terms/{ids['term']}/relationships")
    assert response.status_code == 200, response.text
    assert len(response.json()) == 1


def test_revoked_browser_session_cannot_fall_back_to_anonymous(catalogue):
    # Replaying an otherwise correctly signed cookie after logout must fail on public reads too.
    client, ids = catalogue
    assert (
        client.post(
            "/api/auth/login", json={"username": ids["username"], "password": PASSWORD}
        ).status_code
        == 200
    )
    cookie = client.cookies.get("marketplace_session")
    assert cookie
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set("marketplace_session", cookie)
    assert client.get("/api/auth/session").status_code == 401
    assert client.get("/api/public/data-products").status_code == 401


def test_lineage_includes_paths_through_internal_assets(catalogue):
    # A table reached through INTERNAL metadata is discoverable in both lineage directions.
    from sqlalchemy import select

    from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
    from app.classifications.model import Classification, ClassificationAssignment

    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    root = db.get(Asset, ids["asset"])
    neighbor = Asset(
        name="Public upstream table",
        asset_type_id=root.asset_type_id,
        status="active",
        origin="manual",
    )
    db.add(neighbor)
    db.flush()
    level = db.scalar(select(Classification).where(Classification.code == "PUBLIC"))
    flow = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    )
    db.add(
        ClassificationAssignment(
            target_type="DATA_ASSET",
            target_id=neighbor.id,
            classification_id=level.id,
            created_by=ids["user"],
        )
    )
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=flow.id,
                source_asset_id=neighbor.id,
                target_asset_id=ids["asset"],
            ),
            AssetRelationship(
                relationship_type_id=flow.id,
                source_asset_id=ids["hidden_asset"],
                target_asset_id=neighbor.id,
            ),
        ]
    )
    db.flush()
    response = client.get(f"/api/public/assets/{ids['asset']}/lineage")
    assert response.status_code == 200, response.text
    node = next(row for row in response.json()["nodes"] if row["id"] == neighbor.id)
    assert node["direction"] == "both"
    assert node["distance"] == 1
    downstream = client.get(
        f"/api/public/assets/{ids['asset']}/lineage?direction=downstream"
    ).json()
    assert neighbor.id in [row["id"] for row in downstream["nodes"]]


def test_markdown_includes_archived_asset_classification_origins(catalogue):
    # Archived Assets remain discoverable, including their role as classification origins.
    from sqlalchemy import select

    from app.assets.model import (
        Asset,
        AssetRelationship,
        AssetRelationshipType,
        AssetType,
    )
    from app.classifications.model import Classification, ClassificationAssignment

    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    database_type = db.scalar(select(AssetType).where(AssetType.code == "database"))
    parent = Asset(
        name="HIDDEN_ARCHIVED_DATABASE",
        asset_type_id=database_type.id,
        status="archived",
        origin="manual",
    )
    db.add(parent)
    db.flush()
    level = db.scalar(select(Classification).where(Classification.code == "PUBLIC"))
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    db.add_all(
        [
            ClassificationAssignment(
                target_type="DATA_ASSET",
                target_id=parent.id,
                classification_id=level.id,
                created_by=ids["user"],
            ),
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=parent.id,
                target_asset_id=ids["asset"],
            ),
        ]
    )
    db.flush()
    response = client.get(f"/markdown/data-assets/{ids['asset']}.md")
    assert response.status_code == 200, response.text
    assert "HIDDEN&#95;ARCHIVED&#95;DATABASE" in response.text
    assert "Restricted source" not in response.text
    assert "Public customer data product" in response.text
    archived = client.get(f"/markdown/data-assets/{parent.id}.md")
    assert archived.status_code == 200, archived.text
    assert "HIDDEN&#95;ARCHIVED&#95;DATABASE" in archived.text


def test_typeahead_visibility_and_scope_share_public_and_authenticated_policies(
    catalogue,
):
    # The compact endpoint must not disclose names that ordinary discovery excludes.
    client, ids = catalogue
    # Isolate this four-result budget from other tests' equally named customer records.
    from sqlalchemy import select

    from app.data_products import service
    from app.data_products.model import DataProduct, DataProductRelease
    from app.data_products.schemas import DataProductUpdate

    db: Session = app.dependency_overrides[get_db]()
    actor_id = db.scalar(
        select(DataProductRelease.actor_user_id)
        .where(DataProductRelease.data_product_id == ids["product"])
        .limit(1)
    )
    assert actor_id is not None
    actor = db.get_one(User, actor_id)
    query = f"typeahead customer {ids['user']}"
    for key in ("product", "internal_product", "draft_product", "unclassified_product"):
        product = db.get(DataProduct, ids[key])
        assert product is not None
        service.update_data_product(
            product.id,
            DataProductUpdate(name=f"{query} {key}"),
            db,
            actor,
            commit=False,
        )
    db.flush()
    params = {"q": query, "entity_type": "data_product", "limit": 4}
    public = client.get("/api/public/search/suggestions", params=params)
    assert public.status_code == 200, public.text
    assert len(public.json()) <= 4
    assert all(
        set(item) <= {"entity_type", "id", "title", "description"}
        for item in public.json()
    )
    for item in public.json():
        # Typeahead retains safe navigation context while excluding provider credentials and private metadata.
        SearchResultItem.model_validate(item)
    assert ids["product"] in [item["id"] for item in public.json()]
    assert {
        ids["product"],
        ids["internal_product"],
        ids["unclassified_product"],
    } == {item["id"] for item in public.json()}
    assert client.get("/api/search/suggestions", params=params).status_code == 401
    assert (
        client.post(
            "/api/auth/login", json={"username": ids["username"], "password": PASSWORD}
        ).status_code
        == 200
    )
    authenticated = client.get("/api/search/suggestions", params=params)
    assert authenticated.status_code == 200, authenticated.text
    assert len(authenticated.json()) <= 4
    assert all(item["entity_type"] == "data_product" for item in authenticated.json())

    # All-type suggestions use one global PostgreSQL union and never the overview's per-type preview budget.
    combined = client.get(
        "/api/search/suggestions", params={"q": "customer", "limit": 4}
    )
    assert combined.status_code == 200, combined.text
    assert len(combined.json()) <= 4
    suggestion_fields = {
        "entity_type",
        "id",
        "title",
        "description",
        "subtitle",
        "logical_model_id",
        "domain_id",
        "domain_name",
    }
    assert all(set(item) <= suggestion_fields for item in combined.json())
    for item in combined.json():
        SearchResultItem.model_validate(item)
    # Smaller budgets and special characters retain the same bounded, parameterized search path.
    assert (
        len(
            client.get(
                "/api/search/suggestions", params={"q": "customer", "limit": 1}
            ).json()
        )
        <= 1
    )
    assert (
        client.get("/api/search/suggestions", params={"q": "cu & 客户"}).status_code
        == 200
    )
