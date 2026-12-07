"""Database records for derived semantic representations and their queue."""

import re
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import JsonValue
from sqlalchemy import (
    CheckConstraint,
    Computed,
    Enum,
    Index,
    Integer,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text


class SemanticEntityType(StrEnum):
    DATA_PRODUCT = "data_product"
    BUSINESS_TERM = "business_term"
    USE_CASE = "use_case"
    DATA_ISSUE = "data_issue"


# Data Issues are participant-protected; only these types may appear in shared catalogue discovery.
PUBLIC_ENTITY_TYPES = (
    SemanticEntityType.DATA_PRODUCT,
    SemanticEntityType.BUSINESS_TERM,
    SemanticEntityType.USE_CASE,
)


class SemanticEmbeddingType(StrEnum):
    CORE = "core"
    CONTEXT = "context"


class SemanticIndexRecordStatus(StrEnum):
    PENDING = "pending"
    INDEXED = "indexed"
    FAILED = "failed"
    STALE = "stale"
    DELETED = "deleted"


class SemanticIndexJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SUPERSEDED = "superseded"
    CANCELLED = "cancelled"


class SemanticIndexJobReason(StrEnum):
    ENTITY_CREATED = "entity_created"
    ENTITY_UPDATED = "entity_updated"
    RELATIONSHIP_CHANGED = "relationship_changed"
    MANUAL_REINDEX = "manual_reindex"
    MODEL_CHANGED = "model_changed"
    DELETE_ENTITY = "delete_entity"


class SemanticDistanceMetric(StrEnum):
    COSINE = "cosine"


def _enum_values[EnumType: StrEnum](enum_class: type[EnumType]) -> list[str]:
    return [member.value for member in enum_class]


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


_SHA256_HEX = re.compile(r"[0-9a-f]{64}\Z")


def validate_content_hash(value: object) -> str:
    if not isinstance(value, str) or not _SHA256_HEX.fullmatch(value):
        raise ValueError("content_hash must be a lowercase SHA-256 hexadecimal digest")
    return value


_SENSITIVE_CONFIGURATION_KEY = re.compile(
    r"(?i)(?:^|[_-])(?:password|secret|credentials?|authorization|bearer|token|"
    r"access[_-]?key|api[_-]?key)(?:$|[_-])"
)


def _validate_configuration_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, list):
        return [_validate_configuration_value(item) for item in value]
    if isinstance(value, dict):
        configuration: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("Model configuration keys must be strings")
            normalized_key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
            if _SENSITIVE_CONFIGURATION_KEY.search(normalized_key):
                raise ValueError("Model configuration cannot contain secret fields")
            configuration[key] = _validate_configuration_value(item)
        return configuration
    raise ValueError("Model configuration must contain JSON-compatible values")


class EmbeddingTypesJSON(TypeDecorator[list[SemanticEmbeddingType]]):
    """Store only validated embedding-type identifiers in the job payload."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: object, dialect: Dialect) -> list[str]:
        del dialect
        if not isinstance(value, list) or not value:
            raise ValueError("At least one requested embedding type is required")

        normalized: list[str] = []
        for item in value:
            raw_value = item.value if isinstance(item, SemanticEmbeddingType) else item
            if not isinstance(raw_value, str):
                raise ValueError("Requested embedding types must be strings")
            try:
                normalized.append(SemanticEmbeddingType(raw_value).value)
            except ValueError:
                raise ValueError("Unsupported requested embedding type") from None
        if len(normalized) != len(set(normalized)):
            raise ValueError("Requested embedding types must be unique")
        return normalized

    def process_result_value(
        self, value: object, dialect: Dialect
    ) -> list[SemanticEmbeddingType]:
        del dialect
        if not isinstance(value, list):
            raise ValueError("Stored requested embedding types must be a JSON array")
        try:
            return [SemanticEmbeddingType(item) for item in value]
        except (TypeError, ValueError):
            raise ValueError(
                "Stored job contains an unsupported embedding type"
            ) from None


class SHA256Hash(TypeDecorator[str]):
    """Enforce the stable lowercase digest format on every ORM write."""

    impl = String(64)
    cache_ok = True

    def process_bind_param(self, value: object, dialect: Dialect) -> str:
        del dialect
        return validate_content_hash(value)

    def process_result_value(self, value: object, dialect: Dialect) -> str:
        del dialect
        return validate_content_hash(value)


class NonSecretConfigurationJSON(TypeDecorator[dict[str, JsonValue]]):
    """Reject credential-shaped keys before model configuration reaches PostgreSQL."""

    impl = JSON
    cache_ok = True

    def process_bind_param(
        self, value: object, dialect: Dialect
    ) -> dict[str, JsonValue]:
        del dialect
        validated = _validate_configuration_value(value)
        if not isinstance(validated, dict):
            raise ValueError("Model configuration must be a JSON object")
        return validated

    def process_result_value(
        self, value: object, dialect: Dialect
    ) -> dict[str, JsonValue]:
        del dialect
        validated = _validate_configuration_value(value)
        if not isinstance(validated, dict):
            raise ValueError("Stored model configuration must be a JSON object")
        return validated


class SemanticIndexRecord(Base):
    """One versioned semantic representation for a Marketplace entity."""

    __tablename__ = "semantic_index_record"
    __table_args__ = (
        UniqueConstraint(
            "entity_type",
            "entity_id",
            "embedding_type",
            "model_id",
            "model_revision",
            name="uq_semantic_index_record_representation",
        ),
        CheckConstraint(
            "embedding_dimensions > 0",
            name="ck_semantic_index_record_dimensions_positive",
        ),
        CheckConstraint(
            "CHAR_LENGTH(content_hash) = 64",
            name="ck_semantic_index_record_hash_length",
        ),
        CheckConstraint(
            "status <> 'indexed' OR "
            "(indexed_at IS NOT NULL AND vector_store IS NOT NULL "
            "AND vector_point_id IS NOT NULL)",
            name="ck_semantic_index_record_indexed_has_vector",
        ),
        Index("ix_semantic_index_record_status", "status"),
        Index("ix_semantic_index_record_model_revision", "model_id", "model_revision"),
        Index("ix_semantic_index_record_content_hash", "content_hash"),
        Index("ix_semantic_index_record_vector_point_id", "vector_point_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    entity_type: Mapped[SemanticEntityType] = mapped_column(
        Enum(
            SemanticEntityType,
            name="semantic_entity_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding_type: Mapped[SemanticEmbeddingType] = mapped_column(
        Enum(
            SemanticEmbeddingType,
            name="semantic_embedding_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    model_revision: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(SHA256Hash(), nullable=False)
    embedded_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_updated_at: Mapped[datetime] = mapped_column(
        PRECISE_DATETIME, nullable=False
    )
    indexed_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME, nullable=True)
    vector_store: Mapped[str | None] = mapped_column(String(100), nullable=True)
    vector_point_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vector_collection: Mapped[str | None] = mapped_column(String(128), nullable=True)
    preprocessing_version: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    status: Mapped[SemanticIndexRecordStatus] = mapped_column(
        Enum(
            SemanticIndexRecordStatus,
            name="semantic_index_record_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        default=SemanticIndexRecordStatus.PENDING,
        server_default=SemanticIndexRecordStatus.PENDING.value,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    def mark_pending(self) -> None:
        if self.status == SemanticIndexRecordStatus.DELETED:
            raise ValueError("A deleted semantic record cannot be made pending")
        self.status = SemanticIndexRecordStatus.PENDING
        self.error_message = None

    def mark_indexed(
        self,
        *,
        vector_store: str,
        vector_point_id: str,
        indexed_at: datetime | None = None,
    ) -> None:
        if self.status == SemanticIndexRecordStatus.DELETED:
            raise ValueError("A deleted semantic record cannot be indexed")
        if not vector_store.strip() or not vector_point_id.strip():
            raise ValueError("Indexed records require vector-store identifiers")
        self.status = SemanticIndexRecordStatus.INDEXED
        self.vector_store = vector_store
        self.vector_point_id = vector_point_id
        self.indexed_at = _utc_naive(indexed_at or _utcnow())
        self.error_message = None

    def mark_failed(self, sanitized_error: str) -> None:
        if self.status == SemanticIndexRecordStatus.DELETED:
            raise ValueError("A deleted semantic record cannot fail indexing")
        self.status = SemanticIndexRecordStatus.FAILED
        self.error_message = sanitized_error

    def mark_stale(self) -> None:
        if self.status == SemanticIndexRecordStatus.DELETED:
            raise ValueError("A deleted semantic record cannot become stale")
        self.status = SemanticIndexRecordStatus.STALE
        self.error_message = None

    def mark_deleted(self) -> None:
        self.status = SemanticIndexRecordStatus.DELETED
        self.error_message = None


class SemanticIndexJob(Base):
    """A durable request to refresh semantic representations for one entity."""

    __tablename__ = "semantic_index_job"
    __table_args__ = (
        CheckConstraint(
            "attempt_count >= 0", name="ck_semantic_index_job_attempt_nonnegative"
        ),
        CheckConstraint(
            "max_attempts > 0", name="ck_semantic_index_job_max_attempts_positive"
        ),
        Index(
            "ix_semantic_index_job_claiming",
            "status",
            "available_at",
            "priority",
            "created_at",
        ),
        Index("ix_semantic_index_job_entity", "entity_type", "entity_id"),
        Index("ix_semantic_index_job_correlation_id", "correlation_id"),
        Index("ix_semantic_index_job_claimed_by", "claimed_by"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    entity_type: Mapped[SemanticEntityType] = mapped_column(
        Enum(
            SemanticEntityType,
            name="semantic_entity_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_embedding_types: Mapped[list[SemanticEmbeddingType]] = mapped_column(
        EmbeddingTypesJSON(), nullable=False
    )
    reason: Mapped[SemanticIndexJobReason] = mapped_column(
        Enum(
            SemanticIndexJobReason,
            name="semantic_index_job_reason",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    status: Mapped[SemanticIndexJobStatus] = mapped_column(
        Enum(
            SemanticIndexJobStatus,
            name="semantic_index_job_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        default=SemanticIndexJobStatus.PENDING,
        server_default=SemanticIndexJobStatus.PENDING.value,
    )
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    available_at: Mapped[datetime] = mapped_column(
        PRECISE_DATETIME,
        nullable=False,
        default=_utcnow,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
    )
    claimed_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME, nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    def claim(self, *, worker_id: str, claimed_at: datetime) -> None:
        if self.status != SemanticIndexJobStatus.PENDING:
            raise ValueError("Only pending semantic-index jobs can be claimed")
        if not worker_id.strip():
            raise ValueError("A worker identifier is required to claim a job")
        when = _utc_naive(claimed_at)
        self.status = SemanticIndexJobStatus.PROCESSING
        self.claimed_at = when
        self.claimed_by = worker_id
        self.started_at = when
        self.attempt_count += 1

    def complete(self, *, completed_at: datetime) -> None:
        if self.status != SemanticIndexJobStatus.PROCESSING:
            raise ValueError("Only processing semantic-index jobs can complete")
        self.status = SemanticIndexJobStatus.COMPLETED
        self.completed_at = _utc_naive(completed_at)
        self.last_error = None

    def reschedule(
        self,
        *,
        available_at: datetime,
        sanitized_error: str,
    ) -> bool:
        if self.status != SemanticIndexJobStatus.PROCESSING:
            raise ValueError("Only processing semantic-index jobs can be retried")
        if self.attempt_count >= self.max_attempts:
            self.status = SemanticIndexJobStatus.FAILED
            self.last_error = sanitized_error
            return False
        self.status = SemanticIndexJobStatus.PENDING
        self.available_at = _utc_naive(available_at)
        self.claimed_at = None
        self.claimed_by = None
        self.started_at = None
        self.last_error = sanitized_error
        return True

    def fail(self, sanitized_error: str) -> None:
        if self.status != SemanticIndexJobStatus.PROCESSING:
            raise ValueError("Only processing semantic-index jobs can fail")
        self.status = SemanticIndexJobStatus.FAILED
        self.last_error = sanitized_error

    def supersede(self) -> None:
        if self.status != SemanticIndexJobStatus.PENDING:
            raise ValueError("Only pending semantic-index jobs can be superseded")
        self.status = SemanticIndexJobStatus.SUPERSEDED

    def cancel(self, *, worker_id: str | None = None) -> None:
        if self.status == SemanticIndexJobStatus.PENDING:
            self.status = SemanticIndexJobStatus.CANCELLED
            return
        if (
            self.status == SemanticIndexJobStatus.PROCESSING
            and worker_id is not None
            and worker_id == self.claimed_by
        ):
            self.status = SemanticIndexJobStatus.CANCELLED
            return
        raise ValueError("Only pending jobs or the claiming worker may cancel a job")


class SemanticModelRegistry(Base):
    """A pinned embedding-model configuration; it stores no model artifacts."""

    __tablename__ = "semantic_model_registry"
    __table_args__ = (
        UniqueConstraint(
            "model_id", "model_revision", name="uq_semantic_model_registry_revision"
        ),
        UniqueConstraint("active_slot", name="uq_semantic_model_registry_active_slot"),
        CheckConstraint(
            "embedding_dimensions > 0",
            name="ck_semantic_model_registry_dimensions_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    model_revision: Mapped[str] = mapped_column(String(128), nullable=False)
    model_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    embedding_dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_metric: Mapped[SemanticDistanceMetric] = mapped_column(
        Enum(
            SemanticDistanceMetric,
            name="semantic_distance_metric",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    configuration_json: Mapped[dict[str, JsonValue]] = mapped_column(
        NonSecretConfigurationJSON(), nullable=False, default=dict
    )
    is_active: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="0"
    )
    active_slot: Mapped[int | None] = mapped_column(
        Integer,
        Computed("CASE WHEN is_active IS TRUE THEN 1 ELSE NULL END", persisted=True),
        nullable=True,
    )
