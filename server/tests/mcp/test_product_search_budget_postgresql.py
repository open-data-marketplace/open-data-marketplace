"""Product discovery must hydrate only its bounded page, without per-item reads."""

import hashlib
import json
from dataclasses import dataclass
from statistics import median
from time import perf_counter

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event, inspect, select, text
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker, with_loader_criteria

from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.core.database.session import engine
from app.core.security import create_session_token
from app.data_products import service as products
from app.data_products.model import DataProduct, DataProductFamily
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation
from app.mcp import audit, service
from app.mcp.schemas import SearchDataProductsInput
from app.users.model import User
from tests.conftest import isolated_catalogue
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)


@dataclass
class ProductSearchWorld:
    sessions: sessionmaker[Session]
    reader_id: int
    product_ids: list[int]
    domain_ids: list[int]
    owner_ids: list[int]
    items: list[dict[str, object]]


@pytest.fixture(scope="module")
def product_world():
    # Distinct owners and domains expose costs hidden by a populated identity map.
    with isolated_catalogue("_product_search_budget") as (isolated, _):
        sessions = sessionmaker(isolated)
        with sessions.begin() as db:
            reader = User(
                username="f04-reader",
                email="reader@example.test",
                password="fixture",
                role="guest",
            )
            db.add(reader)
            db.flush()
            products: list[DataProduct] = []
            items: list[dict[str, object]] = []
            domain_ids: list[int] = []
            owner_ids: list[int] = []
            for index in range(50):
                owner = User(
                    username=f"owner-{index:02d}",
                    firstname=" " if index == 1 else "" if index == 2 else "Ada",
                    lastname="" if index in (1, 2) else f"Owner {index:02d}",
                    email=f"owner-{index}@example.test",
                    password="fixture",
                    is_disabled=index == 2,
                )
                db.add(owner)
                db.flush()
                domain = Domain(
                    name=f"Domain {index:02d}",
                    description="Query-budget fixture",
                    functional_owner_id=reader.id,
                )
                db.add(domain)
                db.flush()
                family = (
                    products[0].family
                    if index == 1
                    else DataProductFamily(
                        public_id=f"00000000-0000-0000-0000-{index + 1:012d}"
                    )
                )
                product = DataProduct(
                    name=f"F04 product {0 if index == 1 else index:02d}",
                    definition=f"Definition {index:02d}",
                    type="subject-oriented",
                    update_frequency="daily",
                    certification_status=False,
                    status="build" if index % 2 else "ideation",
                    domain_id=domain.id,
                    data_product_owner_id=owner.id,
                    family=family,
                    major_version=2 if index == 1 else 1,
                    predecessor_id=products[0].id if index == 1 else None,
                )
                db.add(product)
                db.flush()
                products.append(product)
                domain_ids.append(domain.id)
                owner_ids.append(owner.id)
                items.append(
                    {
                        "id": product.id,
                        "entity_type": "data_product",
                        "name": product.name,
                        "description": product.definition,
                        "domain_id": domain.id,
                        "domain_name": domain.name,
                        "url": f"https://marketplace.example.test/#products/{product.id}",
                        "status": product.status,
                        "product_type": product.type,
                        "owner": {
                            "user_id": owner.id,
                            "display_name": owner.username
                            if index in (1, 2)
                            else f"Ada Owner {index:02d}",
                            "ownership_type": None,
                        },
                        "matching_fields": None,
                        "family_id": product.family_id,
                        "family_public_id": family.public_id,
                        "major_version": product.major_version,
                        "predecessor_id": product.predecessor_id,
                        "publication_method": "steward_ui",
                        "current_published_version": None,
                    }
                )
            reader_id = reader.id
            product_ids = [product.id for product in products]
        yield ProductSearchWorld(
            sessions, reader_id, product_ids, domain_ids, owner_ids, items
        )


@pytest.fixture(autouse=True)
def configured_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        service,
        "settings",
        service.settings.model_copy(
            update={"marketplace_base_url": "https://marketplace.example.test/"}
        ),
    )


@pytest.mark.parametrize("limit", [1, 10, 20, 50])
def test_product_search_budget_and_complete_payload(product_world, limit: int) -> None:
    # Authentication, transaction setup and receipts are outside the audit's boundary.
    counts: list[int] = []
    timings: list[float] = []
    digest = ""
    for sample in range(6):
        with product_world.sessions() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            db.execute(text("SET LOCAL statement_timeout = '5s'"))
            actor = db.get(User, product_world.reader_id)
            assert actor is not None
            statements: list[str] = []

            def count_select(
                _conn, _cursor, statement, _params, _ctx, _many, *, captured=statements
            ):
                if statement.lstrip().upper().startswith("SELECT"):
                    captured.append(statement)

            connection = db.connection()
            event.listen(connection, "before_cursor_execute", count_select)
            started = perf_counter()
            try:
                result = service.search_data_products(
                    SearchDataProductsInput(query="F04", limit=limit), db, actor
                )
                elapsed = (perf_counter() - started) * 1000
            finally:
                event.remove(connection, "before_cursor_execute", count_select)
            assert result.model_dump(mode="json") == {
                "query": "F04",
                "items": product_world.items[:limit],
                "pagination": {
                    "offset": 0,
                    "limit": limit,
                    "returned": limit,
                    "total": 50,
                    "has_more": limit < 50,
                },
                "filters_applied": {},
            }
            digest = hashlib.sha256(result.model_dump_json().encode()).hexdigest()
            # Warm each workload once; measured calls retain fresh ORM identity maps.
            if sample:
                counts.append(len(statements))
                timings.append(round(elapsed, 3))
    print(
        "F04_MEASUREMENT "
        + json.dumps(
            {
                "limit": limit,
                "select_counts": counts,
                "latency_ms": timings,
                "median_ms": median(timings),
                "payload_sha256": digest,
            },
            sort_keys=True,
        )
    )
    assert max(counts) <= 10


def test_product_search_query_growth(product_world) -> None:
    counts = []
    for limit in (1, 50):
        with product_world.sessions() as db:
            actor = db.get(User, product_world.reader_id)
            statements = []

            def count_select(
                _conn, _cursor, statement, _params, _ctx, _many, *, captured=statements
            ):
                if statement.lstrip().upper().startswith("SELECT"):
                    captured.append(statement)

            connection = db.connection()
            event.listen(connection, "before_cursor_execute", count_select)
            try:
                service.search_data_products(
                    SearchDataProductsInput(query="F04", limit=limit), db, actor
                )
            finally:
                event.remove(connection, "before_cursor_execute", count_select)
            counts.append(len(statements))
    assert counts[1] == counts[0]


@pytest.mark.parametrize(
    (
        "domain_indexes",
        "owner_indexes",
        "statuses",
        "offset",
        "limit",
        "indexes",
        "total",
    ),
    [
        ([0, 1], [0, 1], ["build"], 0, 20, [1], 1),
        (None, [2], None, 0, 20, [2], 1),
        (None, None, ["ideation"], 2, 3, [4, 6, 8], 25),
        (None, None, None, 1, 2, [1, 2], 50),
        (None, None, None, 50, 20, [], 50),
    ],
)
def test_filters_totals_and_order(
    product_world,
    domain_indexes,
    owner_indexes,
    statuses,
    offset,
    limit,
    indexes,
    total,
) -> None:
    data = SearchDataProductsInput(
        query="F04",
        domain_ids=[product_world.domain_ids[i] for i in domain_indexes]
        if domain_indexes is not None
        else None,
        owner_ids=[product_world.owner_ids[i] for i in owner_indexes]
        if owner_indexes is not None
        else None,
        statuses=statuses,
        offset=offset,
        limit=limit,
    )
    with product_world.sessions() as db:
        actor = db.get(User, product_world.reader_id)
        result = service.search_data_products(data, db, actor)
    assert [item.model_dump(mode="json") for item in result.items] == [
        product_world.items[i] for i in indexes
    ]
    assert result.pagination.model_dump() == {
        "offset": offset,
        "limit": limit,
        "returned": len(indexes),
        "total": total,
        "has_more": offset + len(indexes) < total,
    }
    assert result.filters_applied == {
        key: value
        for key, value in {
            "domain_ids": data.domain_ids,
            "owner_ids": data.owner_ids,
            "statuses": data.statuses,
        }.items()
        if value is not None
    }


def test_empty_page_does_not_hydrate_products(product_world, monkeypatch) -> None:
    original = products.read_data_product_summaries

    def hydrate_empty(ids, db):
        assert ids == []
        return original(ids, db)

    monkeypatch.setattr(products, "read_data_product_summaries", hydrate_empty)
    with product_world.sessions() as db:
        actor = db.get(User, product_world.reader_id)
        result = service.search_data_products(
            SearchDataProductsInput(query="NoSuchProduct", limit=20), db, actor
        )
    assert result.items == []
    assert result.pagination.total == 0
    assert result.pagination.has_more is False


@pytest.mark.parametrize("limit", [1, 20, 50])
def test_projection_is_bounded_and_does_not_load_relationship_graphs(
    product_world, limit: int
) -> None:
    product_id = product_world.product_ids[0]
    with product_world.sessions() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        captured = []

        def capture(_conn, _cursor, statement, params, _ctx, _many):
            captured.append((statement, params))

        connection = db.connection()
        event.listen(connection, "before_cursor_execute", capture)
        try:
            # A small page must not materialize the rest of the matching Products.
            page = products.read_data_product_summaries(
                product_world.product_ids[:limit], db
            )
        finally:
            event.remove(connection, "before_cursor_execute", capture)
        assert set(page) == set(product_world.product_ids[:limit])
        assert len(captured) == 1
        product, owner, domain = page[product_id]
        assert "asset_associations" in inspect(product).unloaded
        assert "password" in inspect(owner).unloaded
        assert "domain_responsibilities" in inspect(owner).unloaded
        assert domain is not None and "description" in inspect(domain).unloaded
        statement, params = captured[0]
        plan = connection.exec_driver_sql(
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement, params
        ).scalar_one()[0]
        assert plan["Plan"]["Actual Rows"] == limit
        print("F04_HYDRATION_PLAN " + json.dumps({"limit": limit, "plan": plan}))


def test_agent_scope_applies_to_search_and_batched_projection(product_world) -> None:
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Scoped reader",
        domain_id=product_world.domain_ids[0],
        domain_role="reader",
        permissions=frozenset({"data_product_search"}),
    )
    with product_world.sessions() as db, scoped_agent_session(db, actor):
        result = service.search_data_products(
            SearchDataProductsInput(query="F04", limit=20), db, actor
        )
        assert [item.model_dump(mode="json") for item in result.items] == [
            product_world.items[0]
        ]
        assert result.pagination.total == 1
        with pytest.raises(HTTPException) as unavailable:
            products.read_data_product_summaries(product_world.product_ids[:2], db)
        assert unavailable.value.status_code == 404
        assert unavailable.value.detail == "Data product not found"


@pytest.mark.parametrize("missing", ["owner", "domain"])
def test_unavailable_related_metadata_retains_deliberate_behavior(
    product_world, missing: str
) -> None:
    # FKs prevent physical orphans; scoped ORM reads reproduce an unavailable related record.
    with product_world.sessions() as db:

        def restrict(state: ORMExecuteState) -> None:
            if state.is_select:
                state.statement = state.statement.options(
                    with_loader_criteria(
                        User,
                        User.id != product_world.owner_ids[0],
                        include_aliases=True,
                    )
                    if missing == "owner"
                    else with_loader_criteria(
                        Domain,
                        Domain.id != product_world.domain_ids[0],
                        include_aliases=True,
                    )
                )

        event.listen(db, "do_orm_execute", restrict)
        try:
            if missing == "owner":
                with pytest.raises(HTTPException) as unavailable:
                    products.read_data_product_summaries(
                        product_world.product_ids[:1], db
                    )
                assert unavailable.value.status_code == 404
            else:
                page = products.read_data_product_summaries(
                    product_world.product_ids[:1], db
                )
                summary = service._product_summary(*page[product_world.product_ids[0]])
                assert summary.model_dump(mode="json") == (
                    product_world.items[0] | {"domain_name": None}
                )
        finally:
            event.remove(db, "do_orm_execute", restrict)


def test_disabled_reader_cannot_reach_projection(product_world, monkeypatch) -> None:
    def unexpected(*_args):
        pytest.fail("Disabled readers must be rejected before Product hydration")

    monkeypatch.setattr(products, "read_data_product_summaries", unexpected)
    with product_world.sessions() as db:
        actor = db.get(User, product_world.reader_id)
        actor.is_disabled = True
        with pytest.raises(HTTPException) as denied:
            service.search_data_products(
                SearchDataProductsInput(query="F04", limit=20), db, actor
            )
        assert denied.value.status_code == 403


def test_search_receipts_survive_concurrent_product_disappearance(
    product_world, monkeypatch
) -> None:
    monkeypatch.setattr(service, "SessionLocal", product_world.sessions)
    monkeypatch.setattr(audit, "SessionLocal", product_world.sessions)
    cookie = create_session_token(product_world.reader_id)
    result = service.run_authenticated(
        cookie,
        lambda db, actor: service.search_data_products(
            SearchDataProductsInput(query="F04", limit=2), db, actor
        ),
        tool_name="data_product_search",
        correlation_id="f04-success",
    )
    assert [
        item.model_dump(mode="json") for item in result.items
    ] == product_world.items[:2]
    with product_world.sessions.begin() as db:
        transient = DataProduct(
            name="Transient Product",
            definition="Removed after page selection",
            type="subject-oriented",
            update_frequency="daily",
            certification_status=False,
            data_product_owner_id=product_world.owner_ids[0],
            domain_id=product_world.domain_ids[0],
        )
        db.add(transient)
        db.flush()
        transient_id = transient.id
    original = service.search_service.search_marketplace

    def select_then_remove(*args, **kwargs):
        selected = original(*args, **kwargs)
        assert [item.id for item in selected.results] == [transient_id]
        # A separate transaction removes only this test-owned, unpublished Product.
        with product_world.sessions.begin() as deleting:
            deleting.connection().execute(
                delete(DataProduct).where(DataProduct.id == transient_id)
            )
        return selected

    monkeypatch.setattr(
        service.search_service, "search_marketplace", select_then_remove
    )
    with pytest.raises(HTTPException) as unavailable:
        service.run_authenticated(
            cookie,
            lambda db, actor: service.search_data_products(
                SearchDataProductsInput(query="Transient", limit=1), db, actor
            ),
            tool_name="data_product_search",
            correlation_id="f04-unavailable",
        )
    assert unavailable.value.status_code == 404
    assert unavailable.value.detail == "Data product not found"
    with product_world.sessions() as db:
        receipts = list(
            db.scalars(
                select(AgentInvocation)
                .where(
                    AgentInvocation.correlation_id.in_(
                        ["f04-success", "f04-unavailable"]
                    )
                )
                .order_by(AgentInvocation.id)
            )
        )
    assert [(row.status_code, row.outcome) for row in receipts] == [
        (200, "succeeded"),
        (404, "denied"),
    ]
    assert all(
        row.tool_name == "data_product_search"
        and row.caller_kind == "user"
        and row.username == "f04-reader"
        and row.email == "reader@example.test"
        for row in receipts
    )


def test_shared_owner_domain_and_complete_agent_operation_budget(product_world) -> None:
    # The agent's existing scope initialization is business work, not authentication or a receipt.
    with product_world.sessions.begin() as db:
        created = [
            DataProduct(
                name=f"Scoped Product {index:02d}",
                definition="Shared owner and Data Domain",
                type="subject-oriented",
                update_frequency="daily",
                certification_status=False,
                data_product_owner_id=product_world.owner_ids[0],
                domain_id=product_world.domain_ids[0],
            )
            for index in range(50)
        ]
        db.add_all(created)
        db.flush()
        ids = [product.id for product in created]
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Scoped reader",
        domain_id=product_world.domain_ids[0],
        domain_role="reader",
        permissions=frozenset({"data_product_search"}),
    )
    totals = []
    try:
        for limit in (1, 10, 20, 50):
            with product_world.sessions() as db:
                db.execute(text("SET TRANSACTION READ ONLY"))
                statements = []

                def count_select(
                    _conn,
                    _cursor,
                    statement,
                    _params,
                    _ctx,
                    _many,
                    *,
                    captured=statements,
                ):
                    if statement.lstrip().upper().startswith("SELECT"):
                        captured.append(statement)

                connection = db.connection()
                event.listen(connection, "before_cursor_execute", count_select)
                try:
                    with scoped_agent_session(db, actor):
                        initialization = len(statements)
                        result = service.search_data_products(
                            SearchDataProductsInput(query="Scoped", limit=limit),
                            db,
                            actor,
                        )
                finally:
                    event.remove(connection, "before_cursor_execute", count_select)
                assert [item.id for item in result.items] == ids[:limit]
                assert result.pagination.total == 50
                assert all(
                    item.owner.model_dump() == product_world.items[0]["owner"]
                    and item.domain_id == product_world.domain_ids[0]
                    and item.domain_name == "Domain 00"
                    for item in result.items
                )
                search_selects = len(statements) - initialization
                assert search_selects <= 10
                # Six unchanged scope queries require a fourteen-query whole-operation budget.
                assert len(statements) <= 14
                totals.append(len(statements))
                print(
                    "F04_AGENT_MEASUREMENT "
                    + json.dumps(
                        {
                            "limit": limit,
                            "scope_selects": initialization,
                            "search_selects": search_selects,
                            "total_selects": len(statements),
                        }
                    )
                )
        assert totals[-1] - totals[0] <= 2
    finally:
        with product_world.sessions.begin() as db:
            db.connection().execute(delete(DataProduct).where(DataProduct.id.in_(ids)))


def test_published_release_metadata_survives_fresh_session_projection() -> None:
    # A real immutable publication proves non-null release fields survive the narrow read.
    with isolated_catalogue("_published_product_search") as (isolated, _):
        sessions = sessionmaker(isolated)
        with sessions() as db:
            owner = User(
                username="published-owner",
                email="owner@example.test",
                password="fixture",
                role="admin",
            )
            db.add(owner)
            db.flush()
            domain = Domain(
                name="Published domain", description="", functional_owner_id=owner.id
            )
            db.add(domain)
            db.flush()
            product = DataProduct(
                name="Published beacon",
                definition="Immutable release metadata",
                type="subject-oriented",
                update_frequency="daily",
                certification_status=False,
                domain_id=domain.id,
                data_product_owner_id=owner.id,
            )
            db.add(product)
            db.flush()
            release = publish_fixture(db, product, actor=owner)
            db.commit()
            product_id, family_id = product.id, product.family_id
            public_id, owner_id = product.family_public_id, owner.id
        with sessions() as db:
            actor = db.get(User, owner_id)
            assert actor is not None
            result = service.search_data_products(
                SearchDataProductsInput(
                    query="Published beacon", statuses=["published"]
                ),
                db,
                actor,
            )
        assert len(result.items) == result.pagination.total == 1
        item = result.items[0]
        assert item.id == product_id
        assert item.status == "published"
        assert item.current_published_version == release.version
        assert item.family_id == family_id
        assert item.family_public_id == public_id
        assert item.major_version == 1 and item.predecessor_id is None
        assert item.publication_method == "steward_ui"
