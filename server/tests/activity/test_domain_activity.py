from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User


def test_domain_activity_projects_authorized_receipts_before_pagination(
    mysql_catalogue,
):
    # Real catalogue writes produce receipts while unrelated and private metadata stays out.
    with SessionLocal() as db:

        def person(firstname: str) -> User:
            name = uuid4().hex
            return User(
                username=name,
                email=f"{name}@example.test",
                password="test",
                role="guest",
                firstname=firstname,
                lastname="Example",
            )

        owner, editor, reader = person("Owner"), person("Editor"), person("Reader")
        db.add_all([owner, editor, reader])
        db.flush()
        set_audit_actor(db, editor)
        domain = Domain(
            name="Customer", description="Original", functional_owner_id=owner.id
        )
        other = Domain(
            name="Other domain", description="Original", functional_owner_id=editor.id
        )
        db.add_all([domain, other])
        db.flush()
        private = Glossary(
            name="Private vocabulary",
            description="Original",
            domain_id=domain.id,
            glossary_owner_id=editor.id,
            status="private",
        )
        db.add(private)
        db.flush()
        domain.description = "Private audit payload"
        other.description = "Unrelated change"
        private.description = "Private change"
        db.flush()
        stamp = datetime.now(UTC).replace(tzinfo=None)
        db.add_all(
            [
                AuditRecord(
                    timestamp=stamp,
                    actor_kind="user",
                    user_id=editor.id,
                    operation="delete",
                    object_type="data_product",
                    object_id="42",
                    description="Deleted confidential title",
                    data_domain_id=domain.id,
                ),
                AuditRecord(
                    timestamp=stamp,
                    actor_kind="user",
                    user_id=editor.id,
                    operation="delete",
                    object_type="data_product",
                    object_id="43",
                    description="Deleted elsewhere",
                    data_domain_id=other.id,
                ),
            ]
        )
        db.flush()

        client = TestClient(app)
        url = f"/domains/{domain.id}/activity"
        assert client.get(url).status_code == 401
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: owner
        try:
            response = client.get(url, params={"limit": 1})
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["total"] == 3
            deletion = response.json()["items"][0]
            assert deletion["entity_id"] == 42
            assert deletion["entity_name"] is None
            assert deletion["actor_user_id"] == editor.id
            assert deletion["actor_name"] == "Editor Example"
            assert "confidential" not in response.text
            assert (
                client.get(url, params={"search": "Data product #42"}).json()["total"]
                == 1
            )
            edits = client.get(url, params={"operation": "update"}).json()
            assert edits["total"] == 1
            assert edits["items"][0]["entity_name"] == domain.name
            assert "Private" not in str(edits)

            # Readers can see their own receipts, while another person's activity needs governance.
            app.dependency_overrides[get_current_user] = lambda: reader
            assert client.get(url).json() == {"items": [], "total": 0}
            app.dependency_overrides[get_current_user] = lambda: editor
            assert client.get(url, params={"operation": "delete"}).json()["total"] == 1
        finally:
            app.dependency_overrides.clear()
