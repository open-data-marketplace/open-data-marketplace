from qdrant_client import models

from app.semantic_index.model import SemanticEmbeddingType, SemanticEntityType

from .errors import VectorErrorCode, VectorStoreError
from .schemas import FilterValue, VectorFilters

INDEXES = {
    "entity_type": models.PayloadSchemaType.KEYWORD,
    "entity_id": models.PayloadSchemaType.INTEGER,
    "embedding_type": models.PayloadSchemaType.KEYWORD,
    "domain_id": models.PayloadSchemaType.INTEGER,
    "status": models.PayloadSchemaType.KEYWORD,
    "classification": models.PayloadSchemaType.KEYWORD,
    "model_id": models.PayloadSchemaType.KEYWORD,
    "model_revision": models.PayloadSchemaType.KEYWORD,
    "preprocessing_version": models.PayloadSchemaType.KEYWORD,
    "builder_version": models.PayloadSchemaType.KEYWORD,
    "content_hash": models.PayloadSchemaType.KEYWORD,
    "is_deleted": models.PayloadSchemaType.BOOL,
}


def _values(field: str, values: tuple[FilterValue, ...]) -> None:
    if not values or len(values) > 100 or field not in INDEXES:
        raise VectorStoreError(VectorErrorCode.FILTER)
    for value in values:
        if field in {"entity_id", "domain_id"}:
            valid = type(value) is int and 0 < value <= 2**63 - 1
        elif field == "is_deleted":
            valid = type(value) is bool
        elif field in {"entity_type", "embedding_type"}:
            valid = isinstance(value, str) and value in (
                set(SemanticEntityType)
                if field == "entity_type"
                else set(SemanticEmbeddingType)
            )
        else:
            valid = isinstance(value, str) and 0 < len(value) <= 255
        if not valid:
            raise VectorStoreError(VectorErrorCode.FILTER)


def _match(field: str, value: FilterValue) -> models.FieldCondition:
    return models.FieldCondition(key=field, match=models.MatchValue(value=value))


def translate_filters(request: VectorFilters) -> models.Filter:
    """Explicit must semantics; exclusion groups keep entity type and ID paired."""
    must: list[models.Condition] = []
    must_not: list[models.Condition] = [
        _match("is_deleted", True),
    ]
    for field, values in (
        ("entity_type", request.entity_types),
        ("embedding_type", request.embedding_types),
        ("entity_id", request.entity_ids),
        ("domain_id", request.domain_ids),
        ("status", request.statuses),
        ("classification", request.classifications),
    ):
        if values is None:
            continue
        _values(field, values)
        must.append(models.Filter(should=[_match(field, value) for value in values]))
    for item in request.metadata_filters:
        if item.operation == "exists":
            if item.values:
                raise VectorStoreError(VectorErrorCode.FILTER)
            must_not.append(
                models.IsEmptyCondition(is_empty=models.PayloadField(key=item.field))
            )
            continue
        _values(item.field, item.values)
        if item.operation in {"equals", "not_equals"} and len(item.values) != 1:
            raise VectorStoreError(VectorErrorCode.FILTER)
        condition = models.Filter(
            should=[_match(item.field, value) for value in item.values]
        )
        (must_not if item.operation in {"not_equals", "not_in"} else must).append(
            condition
        )
    for entity in request.exclude_entity_ids:
        must_not.append(
            models.Filter(
                must=[
                    _match("entity_type", entity.entity_type),
                    _match("entity_id", entity.entity_id),
                ]
            )
        )
    return models.Filter(must=must or None, must_not=must_not)
