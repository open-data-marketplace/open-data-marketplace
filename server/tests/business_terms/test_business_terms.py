from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.business_terms import detail_service
from app.business_terms import service as business_term_service
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import WorkingRevisionWrite
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.glossaries.model import Glossary
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

client = TestClient(app)

payload = {
    "kind": "business_term",
    "glossary_id": 20,
    "archived": False,
    "name": "Customer ID",
    "definition": "A unique identifier for a customer.",
    "status": "draft",
    "business_term_owner_id": 1,
}


revision_fields = {
    "current": True,
    "version": 1,
    "published_revision_id": None,
    "local_published_revision_id": None,
    "working_revision_id": None,
    "row_version": 1,
}

native_reference_fields = {
    "is_imported": False,
    "referenced_business_concept_id": None,
    "source_collection": None,
}


def timestamp_fields(term: BusinessTerm) -> dict[str, str]:
    return {
        "created_at": term.created_at.isoformat(),
        "updated_at": term.updated_at.isoformat(),
    }


@pytest.fixture
def business_term_context(
    monkeypatch,
) -> Generator[tuple[User, BusinessTerm, MagicMock], None, None]:
    # This fake session tests existing revision authority; PostgreSQL tests cover contribution restrictions.
    monkeypatch.setattr(
        business_term_service, "require_contribution", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        detail_service, "enrich_native", lambda _db, _term, response, _actor: response
    )
    monkeypatch.setattr(
        business_term_service,
        "require_resource_contribution",
        lambda *args, **kwargs: None,
    )
    user = User(id=1, role="guest")
    glossary = Glossary(
        id=20,
        name="Customer glossary",
        description="Customer vocabulary",
        domain_id=10,
        glossary_owner_id=1,
        status="public",
    )
    business_term = BusinessTerm(
        id=30, row_version=1, current=True, version=1, **payload
    )
    session = MagicMock()
    records = {
        (BusinessTerm, 30): business_term,
        (Glossary, 20): glossary,
        (Glossary, 21): Glossary(
            id=21,
            name="Other glossary",
            description="Other vocabulary",
            domain_id=10,
            glossary_owner_id=1,
            status="public",
        ),
        (User, 1): user,
        (User, 2): User(id=2, role="guest"),
    }
    session.term_records = {}
    session.get.side_effect = lambda model, identifier, **_kwargs: (
        session.term_records.get(identifier)
        if model is BusinessTerm and identifier in session.term_records
        else records.get((model, identifier))
    )

    def refresh(record: BusinessTerm) -> None:
        if record.id is None:
            record.id = 31

    session.refresh.side_effect = refresh
    session.scalars.return_value.all.return_value = [business_term]

    def scalar(statement):
        sql = str(statement)
        if "FOR UPDATE" in sql:
            identifier = statement.compile().params.get("id_1")
            if "business_term" in sql:
                return session.term_records.get(
                    identifier, records.get((BusinessTerm, identifier))
                )
            if "glossary" in sql:
                return records.get((Glossary, identifier))
        if "user_domain_responsibility" in sql:
            params = statement.compile().params
            return (
                1
                if params.get("user_id_1") == 1
                and params.get("domain_id_1") == 10
                and "lead_data_steward" in params.get("role_1", [])
                else None
            )
        if "max(" in sql:
            return 0
        if "business_term_revision" in sql:
            return None
        if 999 in statement.compile().params.values():
            return None
        return business_term

    session.scalar.side_effect = scalar
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, business_term, session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/business-terms"),
        ("GET", "/business-terms"),
        ("GET", "/business-terms/30"),
        ("PUT", "/business-terms/30/working"),
        ("POST", "/business-terms/30/archive"),
    ],
)
def test_business_term_routes_require_login(method: str, path: str) -> None:
    assert client.request(method, path, json=payload).status_code == 401


def test_create_business_term(business_term_context) -> None:
    _user, _business_term, session = business_term_context
    response = client.post("/business-terms", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert {field: data[field] for field in payload} == payload
    assert data["id"] == 31
    datetime.fromisoformat(data["created_at"])
    datetime.fromisoformat(data["updated_at"])
    assert session.add.call_count == 2  # term and its first revision
    session.commit.assert_called_once()


def test_unassigned_guest_cannot_create_term_in_readable_glossary(
    business_term_context,
) -> None:
    _user, _business_term, session = business_term_context
    session.scalar.side_effect = lambda statement: (
        None
        if "user_domain_responsibility" in str(statement)
        else None
        if "business_term_revision" in str(statement)
        else 0
    )

    response = client.post("/business-terms", json=payload)

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_create_business_term_uses_schema_defaults(business_term_context) -> None:
    _user, _business_term, _session = business_term_context
    response = client.post(
        "/business-terms",
        json={
            "glossary_id": 20,
            "name": "Customer ID",
            "definition": "A unique identifier for a customer.",
            "business_term_owner_id": 1,
        },
    )
    assert response.status_code == 201
    assert response.json()["current"] is True
    assert response.json()["version"] == 1
    assert response.json()["archived"] is False
    assert response.json()["status"] == "draft"


def test_list_business_terms_filters_by_glossary_and_paginates(
    business_term_context,
) -> None:
    _user, _business_term, session = business_term_context
    response = client.get("/business-terms?glossary_id=20&offset=2&limit=5")
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": 30,
            **payload,
            "parent_id": None,
            "parent": None,
            **revision_fields,
            **native_reference_fields,
            "origin": None,
            "virtual_reference_usage": None,
            "original_definition": None,
            "reference_definition": None,
            "authoritative_concept": None,
            "local_context": None,
            "overview": None,
            **timestamp_fields(_business_term),
        }
    ]
    statement = session.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "business_term.glossary_id = 20" in sql
    assert "ORDER BY business_term.id" in sql
    assert "LIMIT 5 OFFSET 2" in sql
    assert response.json()[0]["parent_id"] is None
    assert response.json()[0]["parent"] is None


def test_compact_term_search_supports_parent_selector_filters(
    business_term_context,
) -> None:
    _user, _business_term, session = business_term_context
    session.scalars.return_value.all.return_value = []

    response = client.get(
        "/business-terms",
        params={
            "glossary_id": 20,
            "q": "Customer",
            "compact": True,
            "exclude_id": 30,
            "archived": False,
            "offset": 5,
            "limit": 20,
        },
    )

    assert response.status_code == 200
    assert response.json() == []
    statement = session.scalars.call_args.args[0]
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "business_term.glossary_id = 20" in sql
    assert "business_term.id !=" in sql
    assert "authoritative_business_concept.name" in sql
    assert "'%Customer%'" in sql
    assert "LIMIT 20 OFFSET 5" in sql


def test_compact_term_search_returns_only_selector_fields(
    business_term_context,
) -> None:
    _user, business_term, _session = business_term_context

    response = client.get("/business-terms?glossary_id=20&compact=true&limit=20")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": 30,
            "glossary_id": 20,
            "name": "Customer ID",
            "definition_preview": "A unique identifier for a customer.",
            **native_reference_fields,
        }
    ]


def test_working_revision_parent_update_distinguishes_omitted_from_null() -> None:
    unchanged = WorkingRevisionWrite(name="Customer", definition="d")
    cleared = WorkingRevisionWrite(name="Customer", definition="d", parent_id=None)

    assert "parent_id" not in unchanged.model_fields_set
    assert "parent_id" in cleared.model_fields_set


def test_read_business_term(business_term_context) -> None:
    _user, business_term, _session = business_term_context
    response = client.get("/business-terms/30")
    assert response.status_code == 200
    assert response.json() == {
        "id": 30,
        **payload,
        "parent_id": None,
        "parent": None,
        **revision_fields,
        **native_reference_fields,
        "origin": None,
        "virtual_reference_usage": None,
        "original_definition": None,
        "reference_definition": None,
        "authoritative_concept": None,
        "local_context": None,
        "overview": None,
        **timestamp_fields(business_term),
    }
    assert response.headers["ETag"] == '"1"'


@pytest.mark.parametrize(
    ("revision_kind", "expected_detail"),
    [
        ("published", "Published revision not found"),
        ("working", "Working revision not found"),
    ],
)
def test_missing_pointed_revision_returns_not_found(
    business_term_context, revision_kind: str, expected_detail: str
) -> None:
    _user, term, session = business_term_context
    setattr(term, f"{revision_kind}_revision_id", 99)

    response = client.get(f"/business-terms/{term.id}/{revision_kind}")

    assert response.status_code == 404
    assert response.json() == {"detail": expected_detail}
    session.commit.assert_not_called()


def test_archived_business_term_rejects_working_revision(business_term_context) -> None:
    _user, _business_term, session = business_term_context
    _business_term.archived = True
    changes = {
        "name": "Customer number",
        "definition": "A renamed customer identifier.",
    }
    response = client.put(
        "/business-terms/30/working", json=changes, headers={"If-Match": '"1"'}
    )
    assert response.status_code == 409
    assert "restore" in response.json()["detail"]
    session.commit.assert_not_called()


def test_working_revision_rejects_glossary_move(business_term_context) -> None:
    _user, business_term, session = business_term_context
    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "glossary_id": 21},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 422
    assert business_term.glossary_id == 20
    session.commit.assert_not_called()


def test_update_business_term_rejects_stale_if_match(business_term_context) -> None:
    _user, _business_term, session = business_term_context
    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d"},
        headers={"If-Match": '"7"'},
    )
    assert response.status_code == 412
    session.commit.assert_not_called()


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_legacy_business_term_mutations_are_not_registered(
    business_term_context,
    method: str,
) -> None:
    _user, _business_term, session = business_term_context
    response = client.request(method, "/business-terms/30", json=payload)
    assert response.status_code == 405
    session.delete.assert_not_called()


@pytest.mark.parametrize("path", ["archive", "restore", "working/publish"])
def test_term_mutations_require_if_match(business_term_context, path: str) -> None:
    response = client.post(f"/business-terms/30/{path}", json={"revision_id": 1})
    assert response.status_code == 428


@pytest.mark.parametrize(
    "method,path", [("GET", ""), ("PUT", "/working"), ("POST", "/archive")]
)
def test_missing_business_term(business_term_context, method: str, path: str) -> None:
    response = client.request(
        method,
        f"/business-terms/999{path}",
        json={"name": "Customer", "definition": "d"},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 404


@pytest.mark.parametrize("method,path", [("PUT", "/working"), ("POST", "/archive")])
def test_non_owner_cannot_manage_business_term(
    business_term_context,
    method: str,
    path: str,
) -> None:
    user, _business_term, session = business_term_context
    user.id = 2
    response = client.request(
        method,
        f"/business-terms/30{path}",
        json={"name": "Customer", "definition": "d"},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 403
    session.commit.assert_not_called()


def test_term_owner_without_current_domain_responsibility_cannot_edit(
    business_term_context,
) -> None:
    user, term, session = business_term_context
    user.id = term.business_term_owner_id
    session.scalar.side_effect = lambda statement: (
        None
        if statement.column_descriptions[0]["entity"] is UserDomainResponsibility
        else term
    )

    response = client.put(
        "/business-terms/30/working",
        json={"name": "Changed", "definition": "d"},
        headers={"If-Match": '"1"'},
    )

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_guest_cannot_create_business_term_for_another_user(
    business_term_context,
) -> None:
    _user, _business_term, session = business_term_context
    response = client.post(
        "/business-terms", json={**payload, "business_term_owner_id": 2}
    )
    assert response.status_code == 403
    session.add.assert_not_called()


def test_non_admin_cannot_change_business_term_owner(
    business_term_context,
) -> None:
    _user, business_term, session = business_term_context
    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "business_term_owner_id": 2},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 403
    assert business_term.business_term_owner_id == 1
    session.commit.assert_not_called()


def test_admin_can_change_business_term_owner(business_term_context) -> None:
    user, business_term, session = business_term_context
    user.role = "admin"
    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "business_term_owner_id": 2},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 200
    assert response.json()["business_term_owner_id"] == 2
    assert business_term.business_term_owner_id == 2
    session.commit.assert_called_once()


def test_admin_cannot_assign_nonexistent_business_term_owner(
    business_term_context,
) -> None:
    user, business_term, session = business_term_context
    user.role = "admin"
    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "business_term_owner_id": 999},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 422
    assert business_term.business_term_owner_id == 1
    session.commit.assert_not_called()


def test_admin_can_assign_business_term_owner(
    business_term_context,
) -> None:
    user, _business_term, session = business_term_context
    user.role = "admin"
    response = client.request(
        "POST", "/business-terms", json={**payload, "business_term_owner_id": 2}
    )
    assert response.status_code in (200, 201)
    assert response.json()["business_term_owner_id"] == 2
    session.commit.assert_called_once()


@pytest.mark.parametrize("field", ["glossary_id", "business_term_owner_id"])
def test_rejects_nonexistent_business_term_references(
    business_term_context,
    field: str,
) -> None:
    user, _business_term, session = business_term_context
    user.role = "admin"
    response = client.post("/business-terms", json={**payload, field: 999})
    assert response.status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "x" * 256},
        {"glossary_id": 0},
        {"business_term_owner_id": -1},
        {"definition": None},
        {"status": "approved"},
        {"unexpected": "value"},
        {"current": False},
        {"version": 9},
    ],
)
def test_invalid_business_term_input(
    business_term_context, changes: dict[str, object]
) -> None:
    _user, _business_term, session = business_term_context
    response = client.post("/business-terms", json={**payload, **changes})
    assert response.status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=1001", "offset=-1", "glossary_id=0"]
)
def test_invalid_business_term_list_query(business_term_context, query: str) -> None:
    assert client.get(f"/business-terms?{query}").status_code == 422


def test_integrity_error_rolls_back_business_term(
    business_term_context,
) -> None:
    _user, _business_term, session = business_term_context
    session.commit.side_effect = IntegrityError(
        "write", {}, Exception("private details")
    )
    response = client.post("/business-terms", json=payload)
    assert response.status_code == 409
    assert "private details" not in response.text
    session.rollback.assert_called_once()


def _include_parent(session, parent: BusinessTerm) -> None:
    session.term_records[parent.id] = parent


def test_create_business_term_with_parent_in_same_glossary(
    business_term_context,
) -> None:
    _user, _business_term, session = business_term_context
    parent = BusinessTerm(
        id=40, glossary_id=20, name="Customer", definition="A person."
    )
    _include_parent(session, parent)

    response = client.post("/business-terms", json={**payload, "parent_id": 40})

    assert response.status_code == 201
    assert response.json()["parent_id"] == 40
    assert response.json()["parent"] == {
        "id": 40,
        "glossary_id": 20,
        "name": "Customer",
    }


@pytest.mark.parametrize(
    ("parent_id", "parent_glossary_id", "expected_detail"),
    [
        (40, 21, "Parent business term must belong to the same glossary"),
        (999, None, "Parent business term must be an existing term"),
    ],
)
def test_create_rejects_parent_outside_glossary_or_missing(
    business_term_context,
    parent_id: int,
    parent_glossary_id: int | None,
    expected_detail: str,
) -> None:
    _user, _business_term, session = business_term_context
    if parent_glossary_id is not None:
        _include_parent(
            session,
            BusinessTerm(
                id=parent_id,
                glossary_id=parent_glossary_id,
                name="Other glossary term",
                definition="",
            ),
        )

    response = client.post("/business-terms", json={**payload, "parent_id": parent_id})

    assert response.status_code == 422
    assert response.json()["detail"] == expected_detail
    session.commit.assert_not_called()


def test_update_assigns_and_clears_parent(business_term_context) -> None:
    _user, term, session = business_term_context
    parent = BusinessTerm(
        id=40, glossary_id=20, name="Customer", definition="A person."
    )
    alternate_parent = BusinessTerm(
        id=41, glossary_id=20, name="Organisation", definition="A business."
    )
    _include_parent(session, parent)
    _include_parent(session, alternate_parent)
    change = {"name": "Customer ID", "definition": "Identifier", "parent_id": 40}

    assigned = client.put(
        "/business-terms/30/working", json=change, headers={"If-Match": '"1"'}
    )
    assert assigned.status_code == 200
    assert assigned.json()["parent_id"] == 40
    assert assigned.json()["parent"]["name"] == "Customer"

    changed = client.put(
        "/business-terms/30/working",
        json={**change, "parent_id": 41},
        headers={"If-Match": '"2"'},
    )
    assert changed.status_code == 200
    assert changed.json()["parent_id"] == 41
    assert changed.json()["parent"]["name"] == "Organisation"

    cleared = client.put(
        "/business-terms/30/working",
        json={**change, "parent_id": None},
        headers={"If-Match": '"3"'},
    )
    assert cleared.status_code == 200
    assert cleared.json()["parent_id"] is None
    assert cleared.json()["parent"] is None
    assert term.parent is None


def test_update_with_unchanged_parent_still_locks_glossary(
    business_term_context,
) -> None:
    _user, term, session = business_term_context
    parent = BusinessTerm(
        id=40, glossary_id=20, name="Customer", definition="A person."
    )
    _include_parent(session, parent)
    term.parent_id = parent.id

    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer ID", "definition": "Identifier", "parent_id": 40},
        headers={"If-Match": '"1"'},
    )

    assert response.status_code == 200
    assert any(
        "FOR UPDATE" in str(call.args[0]) and "glossary" in str(call.args[0])
        for call in session.scalar.call_args_list
    )


def test_update_rejects_parent_from_another_glossary(business_term_context) -> None:
    _user, term, session = business_term_context
    _include_parent(
        session,
        BusinessTerm(id=40, glossary_id=21, name="Other term", definition=""),
    )

    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "parent_id": 40},
        headers={"If-Match": '"1"'},
    )

    assert response.status_code == 422
    assert (
        response.json()["detail"]
        == "Parent business term must belong to the same glossary"
    )
    assert term.parent_id is None


@pytest.mark.parametrize(
    ("parent_ids", "expected_status", "expected_detail"),
    [
        ([30], 422, "A business term cannot be placed beneath one of its descendants"),
        ([40], 422, "A business term cannot be placed beneath one of its descendants"),
        (
            [40, 41],
            422,
            "A business term cannot be placed beneath one of its descendants",
        ),
    ],
)
def test_update_rejects_self_and_descendant_parent_cycles(
    business_term_context,
    parent_ids: list[int],
    expected_status: int,
    expected_detail: str,
) -> None:
    _user, term, session = business_term_context
    chain = {
        identifier: BusinessTerm(
            id=identifier,
            glossary_id=20,
            parent_id=parent_ids[index + 1] if index + 1 < len(parent_ids) else 30,
            name=f"Term {identifier}",
            definition="",
        )
        for index, identifier in enumerate(parent_ids)
        if identifier != 30
    }
    session.term_records.update(chain)

    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "parent_id": parent_ids[0]},
        headers={"If-Match": '"1"'},
    )

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail
    assert term.parent_id is None


def test_update_rejects_preexisting_parent_chain_cycle(business_term_context) -> None:
    _user, _term, session = business_term_context
    parent = BusinessTerm(id=40, glossary_id=20, parent_id=41, name="A", definition="")
    child = BusinessTerm(id=41, glossary_id=20, parent_id=40, name="B", definition="")
    session.term_records.update({40: parent, 41: child})

    response = client.put(
        "/business-terms/30/working",
        json={"name": "Customer", "definition": "d", "parent_id": 40},
        headers={"If-Match": '"1"'},
    )

    assert response.status_code == 409
    assert (
        response.json()["detail"] == "Existing business term hierarchy contains a cycle"
    )
