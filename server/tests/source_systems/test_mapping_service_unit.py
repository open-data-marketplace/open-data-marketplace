from types import SimpleNamespace
from typing import cast

from sqlalchemy.orm import Session

from app.source_systems import filter_group_service as service
from app.users.model import User


class FakeDB:
    def __init__(self):
        # Capture the lookup so the regression can inspect its locking intent.
        self.statement = None

    def scalar(self, statement):
        # Return a source identity without requiring a database for this query-shape check.
        self.statement = statement
        return SimpleNamespace(id=42)


def test_source_for_does_not_take_row_lock_for_mapping_mutation():
    # A typed test double records source lookups while a real user supplies account state.
    db = FakeDB()
    user = User(
        username="mapping-editor",
        email="",
        password="unused",
        role="admin",
        is_disabled=False,
    )

    source = service.source_for(cast(Session, db), user, 42, lock=True)

    assert source.id == 42
    assert "FOR UPDATE" not in str(db.statement).upper()


def test_filter_group_openapi_uses_glossary_names():
    # API clients receive one canonical path and provenance contract rather than a second handwritten model.
    from app.main import app

    schema = app.openapi()
    paths = schema["paths"]
    assert "/source-systems/{system_id}/filter-groups" in paths
    assert not any("/mapping-groups" in path for path in paths)
    for name in ("AssetRead", "AssetDetailRead", "Decision"):
        fields = schema["components"]["schemas"][name]["properties"]
        assert "filter_group_id" in fields
        assert "mapping_group_id" not in fields
    assert "FilterGroupPolicyRead" in schema["components"]["schemas"]
