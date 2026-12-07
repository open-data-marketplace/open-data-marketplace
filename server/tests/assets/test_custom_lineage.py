"""Canonical identifiers and strict external documents never depend on database connections."""

import json
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.assets.canonical_uri import parse_asset_uri
from app.assets.lineage_import_schemas import LineageDocument, LineageImportRequest
from app.assets.lineage_import_service import validate_import
from app.users.model import User


@pytest.mark.parametrize(
    "value",
    [
        "mysql://user:secret@host/database/table",
        "mysql://host:3306/db/table",
        "mysql://host/db/table/column",
        "mysql://host/db//table",
        "mysql://host//table",
        "mysql://host/db/table?x=1",
        "mysql://host/db/table#x",
        "mysql://host/db/table?",
        "mysql://host/db/%2F",
        "mysql://host/db/%ZZ",
        "mysql://host/../table",
        "s3://host/db/table",
        "https://host/db/table",
        "mysql://host/db/%00",
    ],
)
def test_invalid_uri_is_safe(value):
    # Credential-bearing identifiers must never reappear in validation diagnostics.
    with pytest.raises(ValueError) as error:
        parse_asset_uri(value)
    assert "secret" not in str(error.value)


def test_canonical_encoding_preserves_identifier_case():
    # Scheme normalization never changes database, source-key or table spelling.
    uri = parse_asset_uri("MYSQL://Policy-DB/Insurance/Policy%20Data")
    assert uri.canonical == "mysql://Policy-DB/Insurance/Policy%20Data"
    assert uri.schema == "Insurance"
    assert uri.table == "Policy Data"
    assert parse_asset_uri(uri.canonical) == uri


@pytest.mark.parametrize(
    "content,code",
    [
        ("{", "INVALID_JSON"),
        (json.dumps({"version": "2.0"}), "UNSUPPORTED_VERSION"),
        (json.dumps({"version": "1.0"}), "INVALID_STRUCTURE"),
        ("[]", "INVALID_STRUCTURE"),
    ],
)
def test_structure_issues_have_safe_field_locations(content, code):
    # Invalid documents stop before catalogue reads or writes.
    db = MagicMock()
    report = validate_import(
        LineageImportRequest(content=content), db, User(id=1, role="admin")
    )
    assert not report.valid
    assert report.issues[0].code == code
    assert report.issues[0].path
    db.execute.assert_not_called()
    db.scalars.assert_not_called()


def test_document_forbids_coercion_and_unknown_properties():
    # The external contract has no redundant Marketplace IDs or arbitrary extension fields.
    with pytest.raises(ValidationError):
        LineageDocument.model_validate(
            {"version": "1.0", "metadata": {"name": 12}, "assets": [], "relations": []}
        )
    with pytest.raises(ValidationError):
        LineageDocument.model_validate(
            {
                "version": "1.0",
                "metadata": {"name": "Example"},
                "assets": [{"uri": "mysql://source/db/table", "id": 1}],
                "relations": [],
            }
        )


def test_import_transport_hides_rejected_values(monkeypatch):
    # Reject oversized content without reflecting potentially credential-bearing values.
    from fastapi.testclient import TestClient

    from app.assets import lineage_http
    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    monkeypatch.setattr(lineage_http, "lineage_import_max_bytes", lambda: 1024)
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        client = TestClient(app)
        malformed = client.post(
            "/lineage/import/validate",
            json={"content": {"uri": "mysql://user:secret@host/db/table"}},
        )
        assert malformed.status_code == 422
        assert "secret" not in malformed.text
        too_large = client.post(
            "/lineage/import/validate", json={"content": " " * 110000}
        )
        assert too_large.status_code == 413
        invalid = client.post("/lineage/import/validate", json={"content": "{"})
        assert invalid.status_code == 200
        assert invalid.json()["issues"][0]["code"] == "INVALID_JSON"
    finally:
        app.dependency_overrides.clear()
