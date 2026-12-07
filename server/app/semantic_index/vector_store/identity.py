import hashlib
import json
import re
from uuid import UUID, uuid5

from .schemas import VectorCollectionSpecification

NAMESPACE = UUID("8de962ea-3cc5-5d6f-b7b5-66fddca89088")


def point_id(
    entity_type: str,
    entity_id: int,
    embedding_type: str,
    model_id: str,
    model_revision: str,
    preprocessing_version: str,
) -> str:
    """Versioned JSON identity avoids delimiter ambiguity; content never affects IDs."""
    canonical = json.dumps(
        [
            "marketplace-semantic-point-v1",
            entity_type,
            entity_id,
            embedding_type,
            model_id,
            model_revision,
            preprocessing_version,
        ],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return str(uuid5(NAMESPACE, canonical))


def collection_name(
    prefix: str,
    model_id: str,
    model_revision: str,
    dimensions: int,
    preprocessing_version: str,
    *,
    distance_metric: str = "cosine",
    normalized: bool = True,
    schema_version: str = "v1",
) -> str:
    """Full compatibility identity is hashed, not shortened revision prefixes alone."""
    identity = json.dumps(
        [
            prefix,
            model_id,
            model_revision,
            dimensions,
            distance_metric,
            normalized,
            preprocessing_version,
            schema_version,
        ],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(identity.encode()).hexdigest()[:32]
    slug = re.sub(r"[^a-z0-9]+", "_", model_id.lower()).strip("_")[:28] or "model"
    return f"{prefix}_{slug}_{dimensions}_{distance_metric}_{digest}"


def expected_name(prefix: str, spec: VectorCollectionSpecification) -> str:
    return collection_name(
        prefix,
        spec.model_id,
        spec.model_revision,
        spec.dimensions,
        spec.preprocessing_version,
        distance_metric=spec.distance_metric,
        normalized=spec.normalized,
        schema_version=spec.collection_schema_version,
    )
