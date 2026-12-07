"""Persist assessments and exercise REST, MCP, audit and migration on isolated PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord
from app.business_values.model import BusinessValue
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.mcp import service as mcp_service
from app.mcp.schemas import SearchUseCasesInput
from app.use_cases.model import StrategicDriver, UseCase, UseCaseStrategicDriver
from app.use_cases.schemas import UseCaseResponse
from app.use_cases.strategic_definitions import DRIVERS
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@pytest.fixture
def world(mysql_catalogue):
    # Every request commits only a savepoint inside this fixture-owned transaction.
    owned, _ = mysql_catalogue
    with (
        owned.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        prefix = uuid4().hex
        editor = User(
            username=prefix,
            email=f"{prefix}@example.test",
            password="unused",
            role="guest",
        )
        reader = User(
            username=prefix + "reader",
            email=f"{prefix}reader@example.test",
            password="unused",
            role="guest",
        )
        db.add_all([editor, reader])
        db.flush()
        domain = Domain(
            name=prefix, description="Strategy test", functional_owner_id=editor.id
        )
        db.add(domain)
        db.flush()
        case = UseCase(
            name="Strategic reporting " + prefix,
            description="Regulated report",
            business_objective="Meet obligations",
            type="defensive",
            status="active",
            domain_id=domain.id,
            use_case_owner_id=editor.id,
        )
        db.add(case)
        db.flush()
        benefit = BusinessValue(
            use_case_id=case.id,
            name="Compliance",
            value_type="QUALITATIVE",
            category="OTHER",
            frequency="ONE_OFF",
            impact="HIGH",
            description="Lawful operations",
            source="MANUAL",
        )
        db.add(benefit)
        db.flush()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: editor
        try:
            yield db, editor, reader, domain, case, TestClient(app), benefit
        finally:
            app.dependency_overrides.clear()
            db.close()
            transaction.rollback()


def body(case):
    # Legacy callers still send only existing core fields.
    return {
        key: getattr(case, key)
        for key in (
            "name",
            "description",
            "business_objective",
            "type",
            "status",
            "domain_id",
            "use_case_owner_id",
        )
    }


def assessment():
    # Regulatory criticality does not depend on any quantitative benefit.
    return {
        "strategic_importance": "critical",
        "strategic_drivers": ["regulatory_compliance", "risk_management"],
        "strategic_justification": "  Essential for statutory reporting obligations.  ",
    }


def test_create_read_edit_and_business_value_independence(world):
    # Legacy writes and partial assessments preserve attribution and separately managed benefits.
    db, editor, _, _, case, client, benefit = world
    created = client.post("/use-cases", json=body(case) | assessment())
    assert created.status_code == 201, created.text
    data = created.json()
    path = f"/use-cases/{data['id']}"
    assert data["strategic_importance"] == "critical"
    assert data["strategic_assessed_by_user_id"] == editor.id
    assert data["strategic_assessed_by"]["id"] == editor.id
    assert data["strategic_assessed_at"].endswith("Z")
    assert (
        data["strategic_justification"]
        == assessment()["strategic_justification"].strip()
    )
    assert set(client.get(path).json()["strategic_drivers"]) == set(
        assessment()["strategic_drivers"]
    )
    assert (
        client.put(path, json=body(case)).json()["strategic_assessed_at"]
        == data["strategic_assessed_at"]
    )
    assert (
        client.patch(path, json={"name": "Renamed"}).json()["strategic_assessed_at"]
        == data["strategic_assessed_at"]
    )
    assert (
        client.patch(
            path,
            json={
                "strategic_drivers": list(reversed(assessment()["strategic_drivers"]))
            },
        ).json()["strategic_assessed_at"]
        == data["strategic_assessed_at"]
    )
    assert (
        client.patch(path, json={"strategic_justification": " \t "}).status_code == 422
    )
    assert (
        client.patch(
            path,
            json={
                "strategic_importance": "low",
                "strategic_justification": None,
                "strategic_drivers": [],
            },
        ).status_code
        == 200
    )
    assert client.get(path).json()["strategic_drivers"] == []
    assert db.get(BusinessValue, benefit.id).description == "Lawful operations"
    old = client.post("/use-cases", json=body(case))
    assert old.status_code == 201 and old.json()["strategic_importance"] is None
    assert old.json()["strategic_assessed_at"] is None


@pytest.mark.parametrize(
    "role", ["admin", "steward", "lead_data_steward", "data_domain_owner"]
)
def test_existing_governance_permissions_and_real_assessor(world, role):
    # Existing exact-domain authority determines who can assess, independently of the named Use Case Owner.
    db, editor, reader, domain, case, client, _ = world
    if role == "admin":
        reader.role = "admin"
    else:
        db.add(
            UserDomainResponsibility(user_id=reader.id, domain_id=domain.id, role=role)
        )
    db.flush()
    app.dependency_overrides[get_current_user] = lambda: reader
    response = client.patch(f"/use-cases/{case.id}", json=assessment())
    assert response.status_code == 200, response.text
    assert response.json()["strategic_assessed_by_user_id"] == reader.id
    assert response.json()["use_case_owner_id"] == editor.id


def test_unauthorized_and_forged_assessor(world):
    # A reader cannot change strategy or supply an assessor identity through the write contract.
    _, _, reader, _, case, client, _ = world
    path = f"/use-cases/{case.id}"
    app.dependency_overrides[get_current_user] = lambda: reader
    assert client.patch(path, json=assessment()).status_code == 403
    assert (
        client.patch(
            path, json={"strategic_assessed_by_user_id": reader.id}
        ).status_code
        == 422
    )
    assert case.strategic_assessed_at is None


def test_combined_filters_search_mcp_and_audit(world):
    # Discovery and MCP expose the same manual assessment without multiplying matches or copying audit content.
    db, editor, _, domain, case, client, _ = world
    assert client.patch(f"/use-cases/{case.id}", json=assessment()).status_code == 200
    params = [
        ("domain_ids", domain.id),
        ("statuses", "active"),
        ("types", "defensive"),
        ("strategic_importances", "low"),
        ("strategic_importances", "critical"),
        ("strategic_drivers", "regulatory_compliance"),
        ("strategic_drivers", "risk_management"),
    ]
    page = client.get("/use-cases", params=params).json()
    assert page["total"] == 1 and page["items"][0]["id"] == case.id
    assert (
        client.get("/use-cases", params=params + [("search", "statutory")]).json()[
            "total"
        ]
        == 1
    )
    assert (
        client.get("/use-cases", params={"search": "Regulatory & Compliance"}).json()[
            "total"
        ]
        == 1
    )
    assert (
        client.get(
            "/use-cases", params=params + [("strategic_importances", "unclassified")]
        ).json()["total"]
        == 1
    )
    assert (
        client.get(
            "/use-cases", params={"strategic_importances": "unclassified"}
        ).json()["total"]
        == 0
    )
    assert (
        client.get("/use-cases", params={"strategic_importances": "bogus"}).status_code
        == 422
    )
    assert (
        client.get("/use-cases", params={"strategic_drivers": "bogus"}).status_code
        == 422
    )
    assert len(client.get("/use-cases/strategic-drivers").json()) == len(DRIVERS)
    detail = mcp_service.get_use_case(case.id, db)
    assert detail.strategic_importance == "critical" and detail.business_values
    found = mcp_service.search_use_cases(
        SearchUseCasesInput.model_validate(
            {
                "query": "statutory",
                "strategic_importances": ["critical"],
                "strategic_drivers": ["regulatory_compliance"],
            }
        ),
        db,
        editor,
    )
    assert (
        len(found.items) == 1
        and found.items[0].strategic_assessed_by_user_id == editor.id
    )
    records = list(
        db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "use_case",
                AuditRecord.object_id == str(case.id),
            )
        )
    )
    assert records
    assert all("statutory" not in record.description for record in records)


def test_database_constraints_and_nullable_serialization(world):
    # MySQL enforces unique assignments and justified High/Critical importance while allowing unassessed records.
    db, _, _, _, case, _, _ = world
    driver = db.scalar(
        select(StrategicDriver).where(StrategicDriver.code == "risk_management")
    )
    db.add(UseCaseStrategicDriver(use_case_id=case.id, strategic_driver_id=driver.id))
    db.flush()
    with pytest.raises(DatabaseError), db.begin_nested():
        db.add(
            UseCaseStrategicDriver(use_case_id=case.id, strategic_driver_id=driver.id)
        )
        db.flush()
    for values in (
        "strategic_importance='urgent'",
        "strategic_importance='high', strategic_justification='  '",
    ):
        with pytest.raises(DatabaseError), db.begin_nested():
            db.connection().execute(
                text(f"UPDATE use_case SET {values} WHERE id=:id"), {"id": case.id}
            )
    assert UseCaseResponse.model_validate(case).strategic_importance is None


def test_driver_discovery_uses_bounded_queries(world):
    # Repeated drivers must not multiply counts or turn catalogue loading into one query per Use Case.
    from app.use_cases.service import list_use_cases
    from app.use_cases.strategy import strategy_filters

    db, editor, _, domain, _, _, _ = world
    drivers = list(
        db.scalars(
            select(StrategicDriver).where(
                StrategicDriver.code.in_(["risk_management", "regulatory_compliance"])
            )
        )
    )
    for number in range(30):
        case = UseCase(
            name=f"Bounded strategy {number}",
            description="Governed reporting",
            business_objective="Meet obligations",
            type="defensive",
            status="active",
            domain_id=domain.id,
            use_case_owner_id=editor.id,
            strategic_importance="high",
            strategic_justification="Enterprise reporting",
            strategic_assessed_by_user_id=editor.id,
        )
        case.strategy_links = [
            UseCaseStrategicDriver(driver=driver, strategic_driver_id=driver.id)
            for driver in drivers
        ]
        db.add(case)
    db.flush()
    queries: list[str] = []

    def record_query(_connection, _cursor, statement, _parameters, _context, _many):
        # Count executed reads, including any relationship loaders used by serialization.
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    connection = db.connection()
    event.listen(connection, "before_cursor_execute", record_query)
    try:
        counts = []
        for size in (2, 30):
            db.expire_all()
            queries.clear()
            page = list_use_cases(
                db,
                editor,
                limit=size,
                strategic_importances=["high"],
                strategic_drivers=["risk_management", "regulatory_compliance"],
            )
            assert page.total == 30 and len(page.items) == size
            counts.append(len(queries))
            assert (
                sum(
                    "FROM use_case_strategic_driver LEFT OUTER JOIN" in query
                    for query in queries
                )
                == 1
            )
        assert counts[1] <= counts[0] <= 12
    finally:
        event.remove(connection, "before_cursor_execute", record_query)
    # Inspect PostgreSQL's real correlated predicate plan instead of assuming an index is used.
    query = select(UseCase.id).where(*strategy_filters(["high"], ["risk_management"]))
    sql = str(
        query.compile(
            dialect=db.get_bind().dialect, compile_kwargs={"literal_binds": True}
        )
    )
    plan = db.scalar(text("EXPLAIN (FORMAT JSON) " + sql))
    assert plan and "use_case_strategic_driver" in str(plan)
