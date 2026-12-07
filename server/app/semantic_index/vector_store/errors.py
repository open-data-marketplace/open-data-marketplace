from enum import StrEnum


class VectorErrorCode(StrEnum):
    CONFIGURATION = "vector_configuration"
    CONNECTION = "vector_connection"
    AUTHENTICATION = "vector_authentication"
    TIMEOUT = "vector_timeout"
    UNAVAILABLE = "vector_unavailable"
    NOT_FOUND = "vector_collection_not_found"
    CREATION_DISABLED = "vector_collection_creation_disabled"
    INCOMPATIBLE = "vector_collection_incompatible"
    PAYLOAD = "vector_payload_invalid"
    DIMENSION = "vector_dimension_mismatch"
    FILTER = "vector_filter_invalid"
    POINT_ID = "vector_point_id_invalid"
    INPUT = "vector_input_invalid"
    OUTPUT = "vector_output_invalid"
    UPSERT = "vector_upsert_failed"
    SEARCH = "vector_search_failed"
    DELETE = "vector_delete_failed"
    SCROLL = "vector_scroll_failed"


MESSAGES = {
    VectorErrorCode.CONFIGURATION: "Check vector-store configuration.",
    VectorErrorCode.CONNECTION: "The vector store could not be reached.",
    VectorErrorCode.AUTHENTICATION: "Vector-store authentication or authorization failed.",
    VectorErrorCode.TIMEOUT: "The vector-store operation timed out.",
    VectorErrorCode.UNAVAILABLE: "The vector store is temporarily unavailable.",
    VectorErrorCode.NOT_FOUND: "The expected vector collection does not exist.",
    VectorErrorCode.CREATION_DISABLED: "The expected collection is missing and creation is disabled.",
    VectorErrorCode.INCOMPATIBLE: "The collection does not match the expected index configuration.",
    VectorErrorCode.PAYLOAD: "Vector payload metadata is invalid or unsupported.",
    VectorErrorCode.DIMENSION: "The vector does not match the collection dimension.",
    VectorErrorCode.FILTER: "The vector filter is invalid or unsupported.",
    VectorErrorCode.POINT_ID: "The point ID is invalid or does not match its identity.",
    VectorErrorCode.INPUT: "The vector request is invalid or exceeds configured bounds.",
    VectorErrorCode.OUTPUT: "The vector store returned an invalid result.",
    VectorErrorCode.UPSERT: "The vector upsert was not acknowledged.",
    VectorErrorCode.SEARCH: "Vector search failed.",
    VectorErrorCode.DELETE: "The vector deletion was not acknowledged.",
    VectorErrorCode.SCROLL: "Vector scrolling failed.",
}


class VectorStoreError(RuntimeError):
    """Only safe counters cross the boundary; transport details stay in the cause."""

    def __init__(
        self,
        code: VectorErrorCode,
        *,
        submitted: int = 0,
        failed_batch: int | None = None,
    ) -> None:
        self.code = code
        self.submitted = submitted
        self.failed_batch = failed_batch
        super().__init__(MESSAGES[code])
