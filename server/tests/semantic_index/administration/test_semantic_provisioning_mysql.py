"""Model provisioning preserves registry identity on an isolated PostgreSQL database."""

from uuid import uuid4

import pytest

from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.semantic_index import repository
from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.model_runtime.settings import EmbeddingModelSettings
from scripts.provision_semantic_index import register_model

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


def test_model_registration_is_repeatable() -> None:
    """Repeated setup selects one compatible row rather than duplicating the model."""
    settings = EmbeddingModelSettings(revision=uuid4().hex + "12345678")
    with SessionLocal() as db:
        try:
            identifier = register_model(db, settings)
            assert register_model(db, settings) == identifier
            active = repository.get_active_model_configuration(db)
            assert active is not None and active.id == identifier
            assert active.model_revision == settings.revision
            assert active.model_path == str(settings.path)
        finally:
            db.rollback()


@pytest.mark.parametrize(
    ("field", "value"),
    [("model_path", "models/other"), ("provider", "fake"), ("embedding_dimensions", 8)],
)
def test_conflicting_model_is_preserved(field: str, value: str | int) -> None:
    """An operator must resolve incompatible registry metadata before retrying setup."""
    settings = EmbeddingModelSettings(revision=uuid4().hex + "12345678")
    with SessionLocal() as db:
        try:
            identifier = register_model(db, settings)
            model = repository.get_active_model_configuration(db)
            assert model is not None
            setattr(model, field, value)
            db.flush()
            with pytest.raises(ModelError, match="identities differ"):
                register_model(db, settings)
            assert model.id == identifier and getattr(model, field) == value
        finally:
            db.rollback()


def test_registration_requires_a_pinned_revision() -> None:
    """Setup cannot select a floating model identity for future indexing work."""
    with SessionLocal() as db, pytest.raises(ModelError, match="configuration"):
        register_model(db, EmbeddingModelSettings())
