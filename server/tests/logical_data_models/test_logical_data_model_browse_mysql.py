"""Published Logical Data Model browsing over the isolated PostgreSQL catalogue."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
)
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


def test_model_wide_attributes_filters_scope_order_and_query_bound(
    browse_client: tuple[Session, TestClient],
) -> None:
    db, client = browse_client
    suffix = uuid4().hex
    model = LogicalDataModel(
        name="Attributes", code=f"ATTR_{suffix}", status="published"
    )
    other_model = LogicalDataModel(
        name="Other", code=f"OTHER_{suffix}", status="published"
    )
    hidden_model = LogicalDataModel(
        name="Hidden", code=f"HIDDEN_{suffix}", status="draft"
    )
    first = LogicalEntity(
        logical_data_model=model,
        name="Policy",
        code=f"POLICY_{suffix}",
        ordinal=0,
        status="published",
    )
    last = LogicalEntity(
        logical_data_model=model,
        name="Coverage",
        code=f"COVER_{suffix}",
        ordinal=None,
        status="published",
    )
    other = LogicalEntity(
        logical_data_model=other_model,
        name="Policy",
        code=f"OTHER_POLICY_{suffix}",
        status="published",
    )
    hidden = LogicalEntity(
        logical_data_model=model, name="Draft", code=f"DRAFT_{suffix}", status="draft"
    )
    rows = [
        LogicalAttribute(
            logical_entity=entity,
            name=name,
            code=f"A{index}_{suffix}",
            ordinal=ordinal,
            status=status,
            data_type=data_type,
            precision=precision,
            scale=scale,
            is_primary_identifier=primary,
            is_foreign_identifier=foreign,
        )
        for index, (
            entity,
            name,
            ordinal,
            primary,
            foreign,
            status,
            data_type,
            precision,
            scale,
        ) in enumerate(
            [
                (first, "Zulu", 0, True, True, "published", "DECIMAL", 18, 2),
                (first, "Alpha", 0, True, False, "published", None, None, None),
                (
                    first,
                    "Missing ordinal",
                    None,
                    False,
                    True,
                    "published",
                    "DATE",
                    None,
                    None,
                ),
                (last, "Zulu", 0, False, False, "published", "UUID", None, None),
                (first, "Hidden Attribute", 0, True, True, "draft", None, None, None),
                (hidden, "Hidden Entity", 0, True, True, "published", None, None, None),
                (other, "Other model", 0, True, True, "published", None, None, None),
            ]
        )
    ]
    db.add_all([model, other_model, hidden_model, first, last, other, hidden, *rows])
    db.flush()
    path = f"/logical-data-models/{model.id}/attributes"
    selects: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    connection = db.connection()
    event.listen(connection, "before_cursor_execute", capture)
    try:
        page = client.get(path).json()
        assert len(selects) == 4
        assert page["total"] == 4 and len(page["items"]) == 4
        assert [item["id"] for item in page["items"]] == [row.id for row in rows[:4]]
        assert (
            page["model"]["entity_count"] == 2 and page["model"]["attribute_count"] == 4
        )
        assert page["selected_entity"] is None
        assert page["items"][0]["display_type"] == "DECIMAL(18,2)"
        assert page["items"][1]["display_type"] is None
        assert page["items"][3]["entity"]["id"] == last.id
        assert page["items"][0]["name"] == page["items"][3]["name"]
        expected = {
            "all": rows[:4],
            "primary": rows[:2],
            "foreign": [rows[0], rows[2]],
            "both": [rows[0]],
            "none": [rows[3]],
        }
        for designation, matches in expected.items():
            result = client.get(path, params={"identifier": designation}).json()
            assert result["total"] == len(matches)
            assert [item["id"] for item in result["items"]] == [
                row.id for row in matches
            ]
            assert result["model"] == page["model"]
        selects.clear()
        scoped = client.get(
            path,
            params={"entity_id": first.id, "identifier": "primary", "search": "Zulu"},
        ).json()
        assert len(selects) == 5
        assert scoped["total"] == 1 and scoped["items"][0]["id"] == rows[0].id
        assert scoped["selected_entity"]["id"] == first.id
        assert scoped["model"] == page["model"]
        paged = client.get(path, params={"offset": 1, "limit": 1}).json()
        assert paged["total"] == 4 and paged["items"][0]["id"] == rows[1].id
        assert client.get(path, params={"entity_id": other.id}).status_code == 404
        assert client.get(path, params={"entity_id": hidden.id}).status_code == 404
        assert (
            client.get(f"/logical-data-models/{hidden_model.id}/attributes").status_code
            == 404
        )
        existing = client.get(f"/logical-entities/{first.id}/attributes").json()
        assert existing["total"] == 3 and existing["entity"]["id"] == first.id
        assert (
            next(item for item in existing["items"] if item["id"] == rows[0].id)[
                "display_type"
            ]
            == "DECIMAL(18,2)"
        )
    finally:
        event.remove(connection, "before_cursor_execute", capture)


@pytest.fixture
def browse_client(
    mysql_catalogue: tuple[Engine, Config],
) -> Generator[tuple[Session, TestClient], None, None]:
    catalogue, _config = mysql_catalogue
    with (
        catalogue.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        app.dependency_overrides[get_db] = lambda: db
        # Browse routes only require a signed-in identity; this reader has no write privileges here.
        app.dependency_overrides[get_current_user] = lambda: object()
        try:
            yield db, TestClient(app)
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def test_published_model_entity_and_attribute_browse_contracts(
    browse_client: tuple[Session, TestClient],
) -> None:
    db, client = browse_client
    suffix = uuid4().hex
    model = LogicalDataModel(
        name=f"Alpha {suffix}",
        code=f"ALPHA_{suffix}",
        status="published",
    )
    second_model = LogicalDataModel(
        name=f"Beta {suffix}",
        code=f"BETA_{suffix}",
        status="published",
    )
    hidden_model = LogicalDataModel(
        name=f"Hidden {suffix}",
        code=f"HIDDEN_{suffix}",
        status="draft",
    )
    first_entity = LogicalEntity(
        logical_data_model=model,
        name="First entity",
        code=f"FIRST_{suffix}",
        status="published",
        ordinal=0,
    )
    second_entity = LogicalEntity(
        logical_data_model=model,
        name="Second entity",
        code=f"SECOND_{suffix}",
        status="published",
        ordinal=None,
    )
    hidden_entity = LogicalEntity(
        logical_data_model=model,
        name="Draft entity",
        code=f"DRAFT_{suffix}",
        status="draft",
    )
    published_type = LogicalDataType(
        logical_data_model=model,
        name="Text",
        code=f"TEXT_{suffix}",
        status="published",
    )
    draft_type = LogicalDataType(
        logical_data_model=model,
        name="Private type",
        code=f"PRIVATE_{suffix}",
        status="draft",
    )
    first_attribute = LogicalAttribute(
        logical_entity=first_entity,
        logical_data_type=published_type,
        name="Identifier",
        code=f"ID_{suffix}",
        status="published",
        ordinal=0,
        is_primary_identifier=True,
        is_foreign_identifier=True,
    )
    second_attribute = LogicalAttribute(
        logical_entity=first_entity,
        logical_data_type=draft_type,
        name="Unclassified",
        code=f"VALUE_{suffix}",
        status="published",
        ordinal=None,
        is_foreign_identifier=True,
    )
    hidden_attribute = LogicalAttribute(
        logical_entity=first_entity,
        name="Draft attribute",
        code=f"DRAFT_ATTRIBUTE_{suffix}",
        status="draft",
        is_primary_identifier=True,
        is_foreign_identifier=True,
    )
    db.add_all(
        [
            model,
            second_model,
            hidden_model,
            first_entity,
            second_entity,
            hidden_entity,
            published_type,
            draft_type,
            first_attribute,
            second_attribute,
            hidden_attribute,
        ]
    )
    db.flush()

    models_response = client.get(
        "/logical-data-models",
        params={"search": suffix, "offset": 0, "limit": 1},
    )
    assert models_response.status_code == 200, models_response.text
    models_page = models_response.json()
    assert models_page["total"] == 2
    assert models_page["offset"] == 0 and models_page["limit"] == 1
    assert models_page["items"][0]["name"] == f"Alpha {suffix}"
    assert models_page["items"][0]["entity_count"] == 2
    assert models_page["items"][0]["attribute_count"] == 2
    assert models_page["items"][0]["data_domain"] is None
    assert models_page["summary"] == {
        "model_count": 2,
        "entity_count": 2,
        "attribute_count": 2,
    }
    assert models_page["filters"]["domains"] == [
        {"value": "unassigned", "label": "Unassigned", "count": 2}
    ]
    assert models_page["filters"]["statuses"] == ["published"]

    filtered_models = client.get(
        "/logical-data-models",
        params={
            "search": suffix,
            "domain": "unassigned",
            "status": "published",
            "limit": 1,
        },
    )
    assert filtered_models.status_code == 200
    assert filtered_models.json()["summary"] == models_page["summary"]
    assert filtered_models.json()["total"] == models_page["total"]
    assert (
        client.get("/logical-data-models", params={"domain": "customer"}).status_code
        == 422
    )
    assert (
        client.get("/logical-data-models", params={"status": "draft"}).status_code
        == 422
    )

    no_matches = client.get(
        "/logical-data-models", params={"search": f"missing-{suffix}"}
    )
    assert no_matches.status_code == 200
    assert no_matches.json()["summary"] == {
        "model_count": 0,
        "entity_count": 0,
        "attribute_count": 0,
    }

    entities_response = client.get(
        f"/logical-data-models/{model.id}/entities",
        params={"limit": 10},
    )
    assert entities_response.status_code == 200, entities_response.text
    entities_page = entities_response.json()
    assert entities_page["model"] == {
        "id": model.id,
        "name": model.name,
        "code": model.code,
        "status": "published",
        "entity_count": 2,
        "attribute_count": 2,
    }
    assert entities_page["total"] == 2
    assert [item["name"] for item in entities_page["items"]] == [
        "First entity",
        "Second entity",
    ]
    assert entities_page["items"][0]["attribute_count"] == 2
    assert entities_page["items"][1]["attribute_count"] == 0
    assert entities_page["items"][0]["primary_identifier_attribute_count"] == 1
    assert entities_page["items"][0]["foreign_identifier_attribute_count"] == 2
    assert entities_page["items"][1]["primary_identifier_attribute_count"] == 0
    assert entities_page["items"][1]["foreign_identifier_attribute_count"] == 0

    queries: list[str] = []

    def record_query(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    # Search and pagination must not change model-wide counts or grow queries per Entity.
    connection = db.connection()
    event.listen(connection, "before_cursor_execute", record_query)
    try:
        filtered = client.get(
            f"/logical-data-models/{model.id}/entities",
            params={"search": "second", "limit": 1},
        ).json()
        assert filtered["total"] == 1
        assert filtered["model"] == entities_page["model"]
        assert filtered["items"][0]["id"] == second_entity.id
        assert len(queries) == 4
        queries.clear()
        paginated = client.get(
            f"/logical-data-models/{model.id}/entities",
            params={"offset": 1, "limit": 1},
        ).json()
        assert paginated["items"][0]["id"] == second_entity.id
        assert paginated["total"] == 2
        assert len(queries) == 4
    finally:
        event.remove(connection, "before_cursor_execute", record_query)

    attributes_response = client.get(
        f"/logical-entities/{first_entity.id}/attributes",
        params={"limit": 10},
    )
    assert attributes_response.status_code == 200, attributes_response.text
    attributes_page = attributes_response.json()
    assert attributes_page["total"] == 2
    assert attributes_page["model"] == entities_page["model"]
    assert attributes_page["entity"]["id"] == first_entity.id
    assert attributes_page["entity"]["logical_data_model_id"] == model.id
    assert [item["name"] for item in attributes_page["items"]] == [
        "Identifier",
        "Unclassified",
    ]
    assert attributes_page["items"][0]["logical_data_type"] == {
        "id": published_type.id,
        "name": "Text",
        "code": f"TEXT_{suffix}",
    }
    assert attributes_page["items"][0]["is_primary_identifier"] is True
    assert attributes_page["items"][1]["logical_data_type"] is None


def test_nested_browse_hides_missing_or_unpublished_parents(
    browse_client: tuple[Session, TestClient],
) -> None:
    db, client = browse_client
    suffix = uuid4().hex
    draft_model = LogicalDataModel(
        name="Draft model",
        code=f"DRAFT_MODEL_{suffix}",
        status="draft",
    )
    published_model = LogicalDataModel(
        name="Published model",
        code=f"VISIBLE_MODEL_{suffix}",
        status="published",
    )
    draft_entity = LogicalEntity(
        logical_data_model=published_model,
        name="Draft entity",
        code=f"DRAFT_ENTITY_{suffix}",
        status="draft",
    )
    db.add_all([draft_model, published_model, draft_entity])
    db.flush()

    assert (
        client.get(f"/logical-data-models/{draft_model.id}/entities").status_code == 404
    )
    assert client.get(f"/logical-data-models/{published_model.id}/entities").json() == {
        "model": {
            "id": published_model.id,
            "name": "Published model",
            "code": f"VISIBLE_MODEL_{suffix}",
            "status": "published",
            "entity_count": 0,
            "attribute_count": 0,
        },
        "items": [],
        "total": 0,
        "offset": 0,
        "limit": 25,
    }
    assert (
        client.get(f"/logical-entities/{draft_entity.id}/attributes").status_code == 404
    )
    assert client.get("/logical-data-models/2147483647/entities").status_code == 404
    assert client.get("/logical-entities/2147483647/attributes").status_code == 404


def test_multiple_exact_domains_include_unassigned_without_exposing_drafts(
    browse_client: tuple[Session, TestClient],
) -> None:
    # Exact governed scope and Unassigned remain independent checkbox choices.
    db, client = browse_client
    suffix = uuid4().hex
    owner = User(
        username=f"domain-reader-{suffix}",
        password="test-only",
        email=f"{suffix}@example.test",
    )
    db.add(owner)
    db.flush()
    parent = Domain(
        name=f"Parent {suffix}", description="Scope", functional_owner_id=owner.id
    )
    db.add(parent)
    db.flush()
    child = Domain(
        name=f"Child {suffix}",
        description="Scope",
        functional_owner_id=owner.id,
        parent_domain_id=parent.id,
    )
    db.add_all([parent, child])
    db.flush()
    models = [
        LogicalDataModel(
            name=f"Domain model {index} {suffix}",
            code=f"M{index}_{suffix}",
            status=status,
            data_domain_id=domain_id,
        )
        for index, (domain_id, status) in enumerate(
            (
                (parent.id, "published"),
                (child.id, "published"),
                (None, "published"),
                (parent.id, "draft"),
            )
        )
    ]
    db.add_all(models)
    db.flush()
    result = client.get(
        "/logical-data-models",
        params={
            "search": suffix,
            "domains": [str(parent.id), "unassigned"],
            "limit": 1,
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["total"] == 2
    assert len(result.json()["items"]) == 1
    exact = client.get(
        "/logical-data-models", params={"search": suffix, "domains": [str(parent.id)]}
    )
    assert [row["id"] for row in exact.json()["items"]] == [models[0].id]
    assert (
        client.get("/logical-data-models", params={"domains": ["invalid"]}).status_code
        == 422
    )
