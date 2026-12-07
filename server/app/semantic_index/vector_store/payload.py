import math
from datetime import UTC
from uuid import UUID

from pydantic import ValidationError

from app.semantic_index.embedding.vectors import NORM_TOLERANCE

from .errors import VectorErrorCode, VectorStoreError
from .identity import point_id
from .schemas import VectorCollectionSpecification, VectorPayload, VectorRecord

METADATA_FIELDS = {"domain_id", "status", "classification"}


def validate_uuid(value: str) -> str:
    try:
        parsed = UUID(value)
    except (ValueError, TypeError, AttributeError) as error:
        raise VectorStoreError(VectorErrorCode.POINT_ID) from error
    if str(parsed) != value or parsed.version != 5:
        raise VectorStoreError(VectorErrorCode.POINT_ID)
    return value


def validate_vector(
    vector: tuple[float, ...], spec: VectorCollectionSpecification
) -> None:
    if len(vector) != spec.dimensions:
        raise VectorStoreError(VectorErrorCode.DIMENSION)
    if any(type(value) not in {int, float} for value in vector):
        raise VectorStoreError(VectorErrorCode.INPUT)
    norm = math.hypot(*vector)
    if (
        not all(math.isfinite(value) for value in vector)
        or norm == 0
        or not math.isclose(norm, 1, abs_tol=NORM_TOLERANCE, rel_tol=NORM_TOLERANCE)
    ):
        raise VectorStoreError(VectorErrorCode.INPUT)


def validate_payload(
    record: VectorPayload, spec: VectorCollectionSpecification
) -> None:
    """Only scalar filter metadata is approved; nested/list/PII payloads are rejected."""
    if (
        record.model_id != spec.model_id
        or record.model_revision != spec.model_revision
        or record.preprocessing_version != spec.preprocessing_version
        or record.dimensions != spec.dimensions
        or record.normalized != spec.normalized
    ):
        raise VectorStoreError(VectorErrorCode.INCOMPATIBLE)
    validate_uuid(record.point_id)
    if record.point_id != point_id(
        record.entity_type,
        record.entity_id,
        record.embedding_type,
        record.model_id,
        record.model_revision,
        record.preprocessing_version,
    ):
        raise VectorStoreError(VectorErrorCode.POINT_ID)
    if set(record.metadata) - METADATA_FIELDS:
        raise VectorStoreError(VectorErrorCode.PAYLOAD)
    for key, value in record.metadata.items():
        if key == "domain_id":
            valid = type(value) is int and 0 < value <= 2**63 - 1
        else:
            valid = (
                isinstance(value, str)
                and 0 < len(value) <= 128
                and value.strip() == value
            )
        if not valid:
            raise VectorStoreError(VectorErrorCode.PAYLOAD)


def make_payload(
    record: VectorRecord, spec: VectorCollectionSpecification
) -> dict[str, object]:
    try:
        if not isinstance(record, VectorRecord):
            raise ValueError("record")
        record = VectorRecord.model_validate(record.model_dump())
    except (ValueError, ValidationError) as error:
        raise VectorStoreError(VectorErrorCode.PAYLOAD) from error
    validate_payload(record, spec)
    validate_vector(record.vector, spec)
    payload = record.model_dump(mode="json", exclude={"point_id", "vector", "metadata"})
    payload.update(record.metadata)
    payload.update(
        {
            "payload_schema_version": spec.collection_schema_version,
            "is_deleted": False,
            "source_updated_at": record.source_updated_at.astimezone(UTC).isoformat(),
            "indexed_at": record.indexed_at.astimezone(UTC).isoformat(),
        }
    )
    return payload
