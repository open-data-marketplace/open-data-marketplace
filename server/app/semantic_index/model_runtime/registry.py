from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.semantic_index.model import SemanticDistanceMetric
from app.semantic_index.repository import get_active_model_configuration

from .exceptions import ModelError, ModelErrorCode
from .settings import REPOSITORY_ROOT, EmbeddingModelSettings


def settings_for_active_model(
    db: Session,
    deployment: EmbeddingModelSettings,
) -> EmbeddingModelSettings:
    """Resolve desired identity without granting database rows deployment privileges."""
    row = get_active_model_configuration(db)
    if row is None:
        return deployment
    # Only the deployment's explicitly approved destination may be selected.
    path = Path(row.model_path)
    path = path if path.is_absolute() else REPOSITORY_ROOT / path
    if (
        path != deployment.path
        or row.provider != deployment.runtime
        or row.distance_metric != SemanticDistanceMetric.COSINE
    ):
        raise ModelError(ModelErrorCode.MISMATCH)
    try:
        return EmbeddingModelSettings.model_validate(
            {
                **deployment.model_dump(),
                "model_id": row.model_id,
                "revision": row.model_revision,
                "expected_dimensions": row.embedding_dimensions,
            }
        )
    except ValidationError:
        raise ModelError(ModelErrorCode.MISMATCH) from None
