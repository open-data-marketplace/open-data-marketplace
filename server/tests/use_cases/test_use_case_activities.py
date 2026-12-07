from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase
from app.users.model import User


def test_activity_api(migration_catalogue: tuple[Engine, Config]) -> None:
    engine, _ = migration_catalogue
    client = TestClient(app)
    with Session(engine, expire_on_commit=False) as db:
        # A domain editor and unrelated reader exercise the real Use Case permission policy.
        editor = User(username="editor", email="editor@example.test", password="unused")
        reader = User(username="reader", email="reader@example.test", password="unused")
        disabled = User(
            username="disabled",
            email="disabled@example.test",
            password="unused",
            is_disabled=True,
        )
        db.add_all([editor, reader, disabled])
        db.flush()
        domain = Domain(
            name="Finance", description="Finance", functional_owner_id=editor.id
        )
        db.add(domain)
        db.flush()
        parent = UseCase(
            name="Reporting",
            description="Regulated reporting",
            business_objective="Meet obligations",
            type="defensive",
            use_case_owner_id=editor.id,
            domain_id=domain.id,
        )
        other = UseCase(
            name="Other reporting",
            description="Separate work",
            business_objective="Meet obligations",
            type="defensive",
            use_case_owner_id=editor.id,
            domain_id=domain.id,
        )
        db.add_all([parent, other])
        db.commit()
        path = f"/use-cases/{parent.id}/activities"
        payload = {"name": " Verify balances ", "description": " Compare statements "}

        assert client.get(path).status_code == 401
        assert client.post(path, json=payload).status_code == 401
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: reader
        try:
            assert client.get(path).json() == []
            assert client.post(path, json=payload).status_code == 403
            app.dependency_overrides[get_current_user] = lambda: editor
            assert client.get("/use-cases/99999/activities").status_code == 404
            assert (
                client.post("/use-cases/99999/activities", json=payload).status_code
                == 404
            )
            # Reject blank fields, unsupported types, and invalid or disabled override Owners.
            for invalid in (
                {"name": " "},
                {"description": "\t"},
                {"activity_type": "other"},
                {"owner_override_id": disabled.id},
                {"owner_override_id": 99999},
                {"use_case_id": 1},
            ):
                assert client.post(path, json=payload | invalid).status_code == 422
            response = client.post(path, json=payload)
            assert response.status_code == 201, response.text
            inherited = response.json()
            assert inherited["name"] == "Verify balances"
            assert inherited["description"] == "Compare statements"
            assert inherited["activity_type"] is None
            assert inherited["inherits_owner"] is True
            assert inherited["owner"]["id"] == editor.id
            duplicate = client.post(path, json=payload | {"name": " verify BALANCES "})
            assert duplicate.status_code == 409
            assert duplicate.json()["detail"] == (
                "An Activity with this name already exists in this Use Case."
            )
            assert (
                client.post(
                    f"/use-cases/{other.id}/activities", json=payload
                ).status_code
                == 201
            )
            response = client.post(
                path,
                json=payload
                | {
                    "name": "Check reports",
                    "owner_override_id": editor.id,
                    "activity_type": "hybrid",
                },
            )
            assert response.status_code == 201, response.text
            assert response.json()["activity_type"] == "hybrid"
            # An ownership handover updates inherited records while retaining explicit assignments.
            parent.use_case_owner_id = reader.id
            db.commit()
            app.dependency_overrides[get_current_user] = lambda: reader
            items = client.get(path).json()
            assert [item["owner"]["id"] for item in items] == [reader.id, editor.id]
            assert [item["inherits_owner"] for item in items] == [True, False]
            # A reader cannot change an Activity, even if they now own the Use Case.
            record = f"{path}/{items[1]['id']}"
            assert client.put(record, json=payload).status_code == 403
            assert client.delete(record).status_code == 403
            app.dependency_overrides[get_current_user] = lambda: editor
            wrong = f"/use-cases/{other.id}/activities/{items[1]['id']}"
            assert client.put(wrong, json=payload).status_code == 404
            assert client.delete(wrong).status_code == 404
            assert client.put(record, json=payload).json() == duplicate.json()
            assert (
                client.put(f"{path}/{inherited['id']}", json=payload).status_code == 200
            )
            assert client.get(path).json()[1]["name"] == "Check reports"

            # Editing all fields can restore inheritance, and deletion preserves the sibling.
            response = client.put(
                record,
                json={
                    "name": "Check totals",
                    "description": "Review exceptions",
                    "activity_type": "manual",
                },
            )
            assert response.status_code == 200, response.text
            assert response.json() == {
                "id": items[1]["id"],
                "name": "Check totals",
                "description": "Review exceptions",
                "activity_type": "manual",
                "owner": items[0]["owner"],
                "inherits_owner": True,
            }
            assert client.delete(record).status_code == 204
            assert client.delete(record).status_code == 404
            assert client.get(path).json() == [items[0]]
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_current_user, None)
