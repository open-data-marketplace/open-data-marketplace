from enum import StrEnum


class Code(StrEnum):
    CONFIGURATION = "retrieval_configuration"
    INPUT = "retrieval_input"
    AUTHORIZATION = "retrieval_authorization"
    TIMEOUT = "retrieval_timeout"
    VECTOR = "retrieval_vector"
    KEYWORD = "retrieval_keyword"
    RELATIONSHIP = "retrieval_relationship"
    LOAD = "retrieval_entity_load"
    SCORING = "retrieval_scoring"
    UNAVAILABLE = "retrieval_unavailable"


class RetrievalError(RuntimeError):
    """Only fixed codes cross HTTP/logging boundaries; causes stay private."""

    def __init__(self, code: Code, *, transient: bool = False):
        self.code, self.transient = code, transient
        super().__init__(code.value)
