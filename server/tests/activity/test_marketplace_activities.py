from collections.abc import Generator
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.activity import service
from app.activity.model import MarketplaceActivity
from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User

client = TestClient(app)
timestamp = datetime(2026, 10, 13, 12, tzinfo=UTC).replace(tzinfo=None)
payload = {
    "user_id": 1,
    "entity_type": "data_product",
    "entity_id": 30,
    "event_type": "view",
}


@pytest.fixture
def activity_context() -> Generator[
    tuple[User, MarketplaceActivity, MagicMock], None, None
]:
    user = User(id=1, role="guest")
    activity = MarketplaceActivity(id=10, **payload, timestamp=timestamp)
    session = MagicMock()
    records = {
        (MarketplaceActivity, 10): activity,
        (User, 1): user,
        (User, 2): User(id=2, role="guest"),
    }
    session.get.side_effect = lambda model, identifier: records.get((model, identifier))

    def refresh(record: MarketplaceActivity) -> None:
        if record.id is None:
            record.id = 11
            record.timestamp = timestamp

    session.refresh.side_effect = refresh
    session.scalars.return_value.all.return_value = [activity]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, activity, session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/marketplace-activities"),
        ("GET", "/marketplace-activities"),
        ("GET", "/marketplace-activities/10"),
        ("PUT", "/marketplace-activities/10"),
        ("DELETE", "/marketplace-activities/10"),
    ],
)
def test_activity_routes_require_login(method: str, path: str) -> None:
    assert client.request(method, path, json=payload).status_code == 401


@pytest.mark.parametrize(
    "entity_type", ["data_product", "business_term", "domain", "glossary", "use_case"]
)
def test_create_activity_defaults_to_view(activity_context, entity_type: str) -> None:
    _user, _activity, session = activity_context
    data = {"user_id": 1, "entity_type": entity_type, "entity_id": 30}
    response = client.post("/marketplace-activities", json=data)
    assert response.status_code == 201
    assert response.json() == {
        "id": 11,
        **data,
        "event_type": "view",
        "timestamp": timestamp.isoformat(),
    }
    session.commit.assert_called_once()


def test_read_activity(activity_context) -> None:
    response = client.get("/marketplace-activities/10")
    assert response.status_code == 200
    assert response.json() == {"id": 10, **payload, "timestamp": timestamp.isoformat()}


def test_recent_activity_requires_login() -> None:
    assert client.get("/marketplace-activities/recent").status_code == 401


def test_activity_feed_requires_login() -> None:
    assert client.get("/marketplace-activities/feed").status_code == 401


def test_activity_feed_returns_filtered_page_and_date_range_summary(
    activity_context,
) -> None:
    _user, activity, session = activity_context
    session.execute.side_effect = [
        SimpleNamespace(all=lambda: [("view", 4), ("favorite", 2)]),
        SimpleNamespace(
            mappings=lambda: [
                {
                    "id": activity.id,
                    **payload,
                    "timestamp": timestamp,
                    "entity_name": "Customer data",
                    "glossary_id": None,
                }
            ],
        ),
    ]
    session.scalar.return_value = 3

    response = client.get(
        "/marketplace-activities/feed",
        params={"days": 30, "event_type": "view", "search": "Customer"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": 10,
                **payload,
                "timestamp": timestamp.isoformat(),
                "entity_name": "Customer data",
                "glossary_id": None,
            }
        ],
        "total": 3,
        "summary": {
            "views": 4,
            "opens": 0,
            "favorites": 2,
            "search_clicks": 0,
        },
    }
    summary_statement = session.execute.call_args_list[0].args[0]
    sql = str(
        summary_statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "marketplace_activity.user_id = 1" in sql
    assert "marketplace_activity.timestamp >=" in sql
    item_statement = session.execute.call_args_list[1].args[0]
    item_sql = str(
        item_statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "marketplace_activity.event_type = 'view'" in item_sql
    assert "Customer" in item_sql
    assert "LIMIT 20 OFFSET 0" in item_sql


def test_activity_feed_supports_all_time_and_use_case_names(activity_context) -> None:
    _user, activity, session = activity_context
    activity.entity_type = "use_case"
    session.execute.side_effect = [
        SimpleNamespace(all=lambda: [("open", 1)]),
        SimpleNamespace(
            mappings=lambda: [
                {
                    "id": activity.id,
                    **payload,
                    "entity_type": "use_case",
                    "event_type": "open",
                    "timestamp": timestamp,
                    "entity_name": "Claims triage",
                    "glossary_id": None,
                }
            ]
        ),
    ]

    response = client.get("/marketplace-activities/feed", params={"days": 0})

    assert response.status_code == 200
    assert response.json()["items"][0]["entity_name"] == "Claims triage"
    summary_statement = session.execute.call_args_list[0].args[0]
    sql = str(
        summary_statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "marketplace_activity.timestamp >=" not in sql


@pytest.mark.parametrize("role", ["guest", "steward", "data_domain_owner", "admin"])
def test_recent_activity_is_current_user_only_newest_first_and_limited(
    activity_context, role: str
) -> None:
    user, activity, session = activity_context
    user.role = role
    session.execute.return_value.all.return_value = [(activity, "Customer data", None)]
    response = client.get("/marketplace-activities/recent")
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": 10,
            **payload,
            "timestamp": timestamp.isoformat(),
            "entity_name": "Customer data",
            "glossary_id": None,
        }
    ]
    statement = session.execute.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "WHERE marketplace_activity.user_id = 1" in sql
    assert (
        "ORDER BY marketplace_activity.timestamp DESC, marketplace_activity.id DESC"
        in sql
    )
    assert "LIMIT 6" in sql
    assert sql.count("LEFT OUTER JOIN") == 5
    session.add.assert_not_called()
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "entity_type", ["data_product", "business_term", "domain", "glossary"]
)
def test_recent_activity_includes_entity_name_and_term_glossary(
    activity_context, entity_type: str
) -> None:
    _user, activity, session = activity_context
    activity.entity_type = entity_type
    glossary_id = 20 if entity_type == "business_term" else None
    session.execute.return_value.all.return_value = [
        (activity, "Visited entity", glossary_id)
    ]
    response = client.get("/marketplace-activities/recent")
    assert response.status_code == 200
    assert response.json()[0]["entity_name"] == "Visited entity"
    assert response.json()[0]["glossary_id"] == glossary_id


def test_recent_activity_handles_empty_history_and_deleted_entities(
    activity_context,
) -> None:
    _user, activity, session = activity_context
    session.execute.return_value.all.return_value = []
    assert client.get("/marketplace-activities/recent").json() == []
    session.execute.return_value.all.return_value = [(activity, None, None)]
    response = client.get("/marketplace-activities/recent")
    assert response.status_code == 200
    assert response.json()[0]["entity_name"] is None


@pytest.mark.parametrize(
    "entity_type,path,record",
    [
        (
            "data_product",
            "/data-products/2",
            DataProduct(
                ownership_acknowledged=False,
                id=2,
                family_id=2,
                name="Customer data",
                definition="Customer definition",
                type="subject-oriented",
                update_frequency="daily",
                domain_id=1,
                data_product_owner_id=1,
                certification_status=True,
                status="published",
                icon="database",
                last_updated=timestamp,
            ),
        ),
        (
            "business_term",
            "/business-terms/2",
            BusinessTerm(
                kind="business_term",
                row_version=1,
                id=2,
                name="Customer",
                definition="Customer definition",
                glossary_id=1,
                business_term_owner_id=1,
                current=True,
                version=1,
                archived=False,
                status="published",
            ),
        ),
        (
            "domain",
            "/domains/2",
            Domain(
                id=2,
                name="Customer",
                description="Customer domain",
                functional_owner_id=1,
            ),
        ),
        (
            "glossary",
            "/glossaries/2",
            Glossary(
                is_collection=False,
                id=2,
                name="Customer",
                description="Customer glossary",
                domain_id=1,
                glossary_owner_id=1,
                status="public",
                glossary_parent_id=None,
                allow_incoming_cross_glossary_relationships=False,
                allow_outgoing_cross_glossary_relationships=False,
            ),
        ),
    ],
)
def test_entity_reads_record_each_view_for_authenticated_user(
    activity_context, entity_type: str, path: str, record
) -> None:
    user, _activity, session = activity_context
    user.id = 7
    public_glossary = Glossary(
        id=getattr(record, "glossary_id", 0),
        status="public",
        glossary_owner_id=1,
        allow_incoming_cross_glossary_relationships=False,
        allow_outgoing_cross_glossary_relationships=False,
    )

    def get_record(model, identifier, **_kwargs):
        if model is type(record) and identifier == 2:
            return record
        if model is Glossary and identifier == public_glossary.id:
            return public_glossary
        return None

    session.get.side_effect = get_record
    # A Product without a review has no score; Business Term reads still need their glossary.
    session.scalar.return_value = (
        None if entity_type == "data_product" else public_glossary
    )
    # A term read includes governance context even when the fixture has no related records.
    session.execute.return_value.one.return_value = SimpleNamespace(
        collection_id=public_glossary.id,
        collection_name="Customer glossary",
        domain_id=1,
        domain_name="Customer domain",
        owner_id=1,
        firstname="",
        lastname="",
        username="owner",
        related=0,
        objects=0,
        attributes=0,
        products=0,
        use_cases=0,
    )
    session.refresh.side_effect = None

    for visit in range(1, 3):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json()["id"] == 2
        activity = session.add.call_args.args[0]
        assert isinstance(activity, MarketplaceActivity)
        assert activity.user_id == 7
        assert activity.entity_type == entity_type
        assert activity.entity_id == 2
        assert activity.event_type == "view"
        assert session.commit.call_count == visit
        assert session.add.call_count == visit

    session.reset_mock()
    session.get.side_effect = lambda model, identifier, **_kwargs: None
    assert client.get(path).status_code == 404
    session.add.assert_not_called()
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "path", ["/data-products/2", "/business-terms/2", "/domains/2", "/glossaries/2"]
)
def test_unauthenticated_entity_reads_do_not_record_views(
    activity_context, path: str
) -> None:
    _user, _activity, session = activity_context
    del app.dependency_overrides[get_current_user]
    assert client.get(path).status_code == 401
    session.add.assert_not_called()
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "path", ["/data-products", "/business-terms", "/domains", "/glossaries"]
)
def test_entity_lists_do_not_record_views(activity_context, path: str) -> None:
    _user, _activity, session = activity_context
    session.scalars.return_value.all.return_value = []
    assert client.get(path).status_code == 200
    session.add.assert_not_called()
    session.commit.assert_not_called()


@pytest.mark.parametrize("role", ["guest", "steward", "data_domain_owner", "admin"])
def test_list_activity_paginates_and_scopes_to_user(
    activity_context, role: str
) -> None:
    user, _activity, session = activity_context
    user.role = role
    response = client.get("/marketplace-activities?offset=2&limit=5")
    assert response.status_code == 200
    assert response.json() == [
        {"id": 10, **payload, "timestamp": timestamp.isoformat()}
    ]
    statement = session.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "ORDER BY marketplace_activity.id" in sql
    assert "LIMIT 5 OFFSET 2" in sql
    assert ("marketplace_activity.user_id = 1" in sql) == (role != "admin")


def test_list_activity_empty(activity_context) -> None:
    _user, _activity, session = activity_context
    session.scalars.return_value.all.return_value = []
    assert client.get("/marketplace-activities").json() == []


def test_update_activity_preserves_timestamp(activity_context) -> None:
    _user, activity, session = activity_context
    changes = {**payload, "entity_type": "domain", "entity_id": 20}
    response = client.put("/marketplace-activities/10", json=changes)
    assert response.status_code == 200
    assert response.json() == {"id": 10, **changes, "timestamp": timestamp.isoformat()}
    assert activity.timestamp == timestamp
    session.commit.assert_called_once()


def test_delete_activity(activity_context) -> None:
    _user, activity, session = activity_context
    response = client.delete("/marketplace-activities/10")
    assert response.status_code == 204
    assert response.content == b""
    session.delete.assert_called_once_with(activity)
    session.commit.assert_called_once()


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
@pytest.mark.parametrize("role", ["guest", "steward", "data_domain_owner"])
def test_other_users_cannot_access_activity(
    activity_context, method: str, role: str
) -> None:
    user, _activity, session = activity_context
    user.id = 2
    user.role = role
    response = client.request(method, "/marketplace-activities/10", json=payload)
    assert response.status_code == 403
    session.commit.assert_not_called()
    session.delete.assert_not_called()


@pytest.mark.parametrize(
    "method,path",
    [("POST", "/marketplace-activities"), ("PUT", "/marketplace-activities/10")],
)
def test_cannot_assign_activity_to_other_user(
    activity_context, method: str, path: str
) -> None:
    _user, _activity, session = activity_context
    assert (
        client.request(method, path, json={**payload, "user_id": 2}).status_code == 403
    )
    session.commit.assert_not_called()


@pytest.mark.parametrize("method", ["POST", "GET", "PUT", "DELETE"])
def test_admin_can_manage_other_users_activity(activity_context, method: str) -> None:
    user, _activity, _session = activity_context
    user.id = 2
    user.role = "admin"
    path = (
        "/marketplace-activities" if method == "POST" else "/marketplace-activities/10"
    )
    response = client.request(method, path, json=payload)
    assert (
        response.status_code
        == {"POST": 201, "GET": 200, "PUT": 200, "DELETE": 204}[method]
    )


def test_admin_can_transfer_activity(activity_context) -> None:
    user, activity, _session = activity_context
    user.role = "admin"
    response = client.put("/marketplace-activities/10", json={**payload, "user_id": 2})
    assert response.status_code == 200
    assert activity.user_id == 2


@pytest.mark.parametrize(
    "method,path",
    [("POST", "/marketplace-activities"), ("PUT", "/marketplace-activities/10")],
)
def test_missing_activity_user_is_rejected(
    activity_context, method: str, path: str
) -> None:
    user, _activity, session = activity_context
    user.role = "admin"
    assert (
        client.request(method, path, json={**payload, "user_id": 999}).status_code
        == 422
    )
    session.commit.assert_not_called()


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_missing_activity_returns_not_found(activity_context, method: str) -> None:
    _user, _activity, session = activity_context
    assert (
        client.request(method, "/marketplace-activities/999", json=payload).status_code
        == 404
    )
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"user_id": 0},
        {"entity_id": -1},
        {"entity_type": "unknown"},
        {"event_type": "open"},
        {"event_type": "favorite"},
        {"event_type": "search_click"},
        {"timestamp": timestamp.isoformat()},
        {"created_at": timestamp.isoformat()},
        {"updated_at": timestamp.isoformat()},
        {"id": 12},
    ],
)
@pytest.mark.parametrize(
    "method,path",
    [("POST", "/marketplace-activities"), ("PUT", "/marketplace-activities/10")],
)
def test_invalid_activity_input(
    activity_context, changes: dict[str, object], method: str, path: str
) -> None:
    _user, _activity, session = activity_context
    assert client.request(method, path, json={**payload, **changes}).status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize("query", ["offset=-1", "limit=0", "limit=1001"])
def test_invalid_activity_pagination(activity_context, query: str) -> None:
    assert client.get(f"/marketplace-activities?{query}").status_code == 422


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/marketplace-activities"),
        ("PUT", "/marketplace-activities/10"),
        ("DELETE", "/marketplace-activities/10"),
    ],
)
def test_activity_conflicts_are_rolled_back(
    activity_context, method: str, path: str
) -> None:
    _user, _activity, session = activity_context
    session.commit.side_effect = IntegrityError(
        "write", {}, Exception("private details")
    )
    response = client.request(method, path, json=payload)
    assert response.status_code == 409
    assert "private details" not in response.text
    session.rollback.assert_called_once()


def test_feed_projects_only_own_catalogue_changes_and_respects_current_visibility(
    mysql_catalogue,
) -> None:
    # Write real audit receipts and query them alongside personal activity in PostgreSQL.
    with SessionLocal() as db:

        def make_user(role: str) -> User:
            identifier = uuid4().hex
            return User(
                username=identifier,
                email=f"{identifier}@example.test",
                password="test",
                role=role,
                firstname="Activity",
                lastname="Tester",
            )

        actor, other = make_user("guest"), make_user("admin")
        db.add_all([actor, other])
        db.flush()
        set_audit_actor(db, actor)
        visible = Domain(
            name="Customer domain", description="Original", functional_owner_id=other.id
        )
        removed = Domain(
            name="Removed confidential label",
            description="Original",
            functional_owner_id=other.id,
        )
        db.add_all([visible, removed])
        db.flush()
        private = Glossary(
            name="Private label",
            description="Original",
            domain_id=visible.id,
            glossary_owner_id=other.id,
            status="private",
        )
        db.add(private)
        db.flush()
        visible.description = "Changed details"
        private.description = "Changed details"
        removed_id = removed.id
        db.delete(removed)
        db.flush()

        # Legacy receipts may lack structured fields; unrelated or malformed receipts stay out.
        db.add_all(
            [
                MarketplaceActivity(
                    user_id=actor.id,
                    entity_type="domain",
                    entity_id=visible.id,
                    event_type="view",
                    timestamp=timestamp,
                ),
                AuditRecord(
                    timestamp=timestamp,
                    actor_kind="user",
                    user_id=other.id,
                    operation="delete",
                    object_type="domain",
                    object_id=str(visible.id),
                    description="Another actor",
                ),
                AuditRecord(
                    timestamp=timestamp,
                    actor_kind="user",
                    user_id=actor.id,
                    operation="update",
                    object_type="domain",
                    object_id="invalid-1",
                    description="Non-numeric identity",
                ),
                AuditRecord(
                    timestamp=timestamp,
                    actor_kind="user",
                    user_id=actor.id,
                    operation="update",
                    object_type="domain",
                    object_id=str(visible.id),
                    description="Legacy edit details",
                ),
            ]
        )
        db.flush()

        # Pagination, search and filter operate on the merged and permission-checked rows.
        page = service.list_marketplace_activity_feed(
            db, actor, offset=0, limit=20, days=0, event_type=None, search=""
        )
        assert page.total == 4
        assert page.summary.views == 1
        assert {item.event_type for item in page.items} == {"view", "update", "delete"}
        assert [
            item.entity_name for item in page.items if item.event_type == "update"
        ] == [
            visible.name,
            visible.name,
        ]
        assert all(item.user_id == actor.id for item in page.items)
        assert len({item.id for item in page.items}) == len(page.items)
        assert "Changed details" not in page.model_dump_json()
        assert "Private label" not in page.model_dump_json()

        deleted = service.list_marketplace_activity_feed(
            db,
            actor,
            offset=0,
            limit=1,
            days=0,
            event_type="delete",
            search=f"domain #{removed_id}",
        )
        assert deleted.total == 1
        assert deleted.items[0].entity_id == removed_id
        assert deleted.items[0].entity_name is None
        assert deleted.items[0].glossary_id is None
        assert "Removed confidential label" not in deleted.model_dump_json()

        next_page = service.list_marketplace_activity_feed(
            db, actor, offset=1, limit=1, days=0, event_type="update", search="Edited"
        )
        assert next_page.total == 2
        assert next_page.items[0].timestamp == timestamp
