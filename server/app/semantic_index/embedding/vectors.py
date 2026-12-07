import math
from collections.abc import Sequence

from .errors import EmbeddingErrorCode, EmbeddingServiceError

NORM_TOLERANCE = 1e-5


def normalize_vector(vector: Sequence[float]) -> tuple[float, ...]:
    """Hypot avoids sum-of-squares overflow and underflow for finite vectors."""
    if not vector or not all(math.isfinite(value) for value in vector):
        raise EmbeddingServiceError(EmbeddingErrorCode.NORMALIZATION)
    norm = math.hypot(*vector)
    if norm == 0 or not math.isfinite(norm):
        raise EmbeddingServiceError(EmbeddingErrorCode.NORMALIZATION)
    return tuple(float(value / norm) for value in vector)


def validate_vector(vector: tuple[float, ...], dimensions: int) -> None:
    """Reject malformed backend outputs rather than repairing incompatible indexes."""
    if len(vector) != dimensions:
        raise EmbeddingServiceError(EmbeddingErrorCode.DIMENSION)
    if not all(math.isfinite(value) for value in vector) or not math.isclose(
        math.hypot(*vector), 1.0, rel_tol=NORM_TOLERANCE, abs_tol=NORM_TOLERANCE
    ):
        raise EmbeddingServiceError(EmbeddingErrorCode.NORMALIZATION)
