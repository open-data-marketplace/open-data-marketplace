from enum import StrEnum


class IndexingCode(StrEnum):
    CONFIGURATION = "semantic_configuration"
    NOT_CONFIGURED = "semantic_not_configured"
    CLAIM_LOST = "semantic_claim_lost"
    BUSY = "semantic_entity_busy"
    MODEL = "semantic_model_mismatch"
    REPRESENTATION = "semantic_representation_invalid"
    SOURCE_CHANGED = "semantic_source_changed"
    EMBEDDING = "semantic_embedding_invalid"
    WRITE = "semantic_write_unconfirmed"
    LEGACY = "semantic_legacy_vector_scope"


class IndexingError(RuntimeError):
    """Only fixed diagnostic codes, never source content, cross the job boundary."""

    def __init__(self, code: IndexingCode, *, retryable: bool = False):
        self.code = code
        self.retryable = retryable
        super().__init__(code.value)
