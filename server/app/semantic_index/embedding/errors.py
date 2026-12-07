from enum import StrEnum


class EmbeddingErrorCode(StrEnum):
    CONFIGURATION = "embedding_configuration"
    INPUT = "embedding_input"
    BATCH_TOO_LARGE = "embedding_batch_too_large"
    TEXT_TOO_LONG = "embedding_text_too_long"
    DIMENSION = "embedding_dimension"
    OPTIONS = "embedding_options"
    MODEL_NOT_READY = "embedding_model_not_ready"
    BACKEND = "embedding_backend"
    OUTPUT = "embedding_backend_output"
    NORMALIZATION = "embedding_normalization"
    CAPACITY = "embedding_capacity"


MESSAGES = {
    EmbeddingErrorCode.CONFIGURATION: "Check embedding service configuration.",
    EmbeddingErrorCode.INPUT: "Provide nonempty text strings in a nonempty sequence.",
    EmbeddingErrorCode.BATCH_TOO_LARGE: "The request exceeds the maximum document count.",
    EmbeddingErrorCode.TEXT_TOO_LONG: "Input exceeds the configured character or token limit.",
    EmbeddingErrorCode.DIMENSION: "The requested or returned embedding dimension is unsupported.",
    EmbeddingErrorCode.OPTIONS: "The requested embedding options are unsupported.",
    EmbeddingErrorCode.MODEL_NOT_READY: "The configured embedding model is not ready.",
    EmbeddingErrorCode.BACKEND: "Embedding inference failed.",
    EmbeddingErrorCode.OUTPUT: "The embedding backend returned incompatible results.",
    EmbeddingErrorCode.NORMALIZATION: "Embeddings must be finite, nonzero unit vectors.",
    EmbeddingErrorCode.CAPACITY: "Timed out waiting for embedding capacity.",
}


class EmbeddingServiceError(RuntimeError):
    """Safe boundary error; chained runtime exceptions are internal diagnostics only."""

    def __init__(self, code: EmbeddingErrorCode, *, input_index: int | None = None):
        self.code = code
        self.input_index = input_index
        super().__init__(MESSAGES[code])
