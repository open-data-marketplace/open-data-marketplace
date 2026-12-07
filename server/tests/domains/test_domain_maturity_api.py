"""Domain maturity is a signed-in catalogue read with bounded evidence parameters."""

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains import maturity
from app.main import app
from app.users.model import User


def test_domain_maturity_requires_authentication_and_validates_record_filters(
    monkeypatch,
):
    """Anonymous reads cannot expose domain governance counts or numerator records."""
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        client = TestClient(app)
        assert client.get("/api/domains/17/maturity-summary").status_code == 401
        assert (
            client.get("/api/domains/17/maturity/product_reuse/records").status_code
            == 401
        )
        actor = User(id=7, role="guest", is_disabled=False)
        app.dependency_overrides[get_current_user] = lambda: actor
        read = MagicMock(
            return_value=maturity.DomainMaturityRecords(
                items=[], total=0, offset=0, limit=25
            )
        )
        monkeypatch.setattr(maturity, "records", read)
        response = client.get("/api/domains/17/maturity/product_reuse/records")
        assert response.status_code == 200
        assert read.call_args.args[1:4] == (actor, 17, "product_reuse")
        for query in ("?offset=-1", "?limit=101", "?limit=0"):
            assert (
                client.get(
                    "/api/domains/17/maturity/product_reuse/records" + query
                ).status_code
                == 422
            )
        assert client.get("/api/domains/17/maturity/unknown/records").status_code == 422
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
