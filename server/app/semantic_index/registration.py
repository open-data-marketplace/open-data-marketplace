"""Shared registration for explicit operator and administrator preparation."""

from sqlalchemy.orm import Session

from app.semantic_index import repository
from app.semantic_index.embedding.schemas import EmbeddingServiceInfo
from app.semantic_index.model import SemanticDistanceMetric
from app.semantic_index.model_runtime.exceptions import ModelError, ModelErrorCode
from app.semantic_index.model_runtime.settings import (
    REPOSITORY_ROOT,
    EmbeddingModelSettings,
)


def register_model(db: Session, settings: EmbeddingModelSettings) -> int:
    """Reuse a pinned local model without rewriting an approved configuration."""
    if settings.revision is None:
        raise ModelError(ModelErrorCode.CONFIGURATION)
    model = repository.get_model_configuration(db, settings.model_id, settings.revision)
    if model is None:
        model = repository.create_model_configuration(
            db,
            model_id=settings.model_id,
            model_revision=settings.revision,
            model_path=str(settings.path),
            embedding_dimensions=settings.expected_dimensions,
            distance_metric=SemanticDistanceMetric.COSINE,
            provider=settings.runtime,
        )
    elif (
        REPOSITORY_ROOT / model.model_path != settings.path
        or model.embedding_dimensions != settings.expected_dimensions
        or model.distance_metric != SemanticDistanceMetric.COSINE
        or model.provider != settings.runtime
    ):
        raise ModelError(ModelErrorCode.MISMATCH)
    repository.activate_model_configuration(db, model.id)
    return model.id


def register_hosted_model(db: Session, info: EmbeddingServiceInfo) -> int:
    """Hosted deployments use their pinned identity, never credentials or local paths."""
    model = repository.get_model_configuration(
        db, info.model_id, info.model_revision or ""
    )
    if model is None:
        model = repository.create_model_configuration(
            db,
            model_id=info.model_id,
            model_revision=info.model_revision or "",
            model_path=info.backend_id,
            embedding_dimensions=info.dimensions,
            distance_metric=SemanticDistanceMetric.COSINE,
            provider=info.backend_id,
        )
    elif (
        model.embedding_dimensions != info.dimensions
        or model.distance_metric != SemanticDistanceMetric.COSINE
        or model.provider != info.backend_id
    ):
        raise ModelError(ModelErrorCode.MISMATCH)
    repository.activate_model_configuration(db, model.id)
    return model.id
