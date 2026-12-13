"""Bound provider-owned metadata before copying, serialization or persistence."""

import json
import math

# Business descriptions and provider definitions share a byte ceiling, independent of character width.
MAX_METADATA_FIELD_BYTES = 64 * 1024
MAX_METADATA_RECORD_BYTES = 256 * 1024
MAX_DISCOVERY_BATCH_BYTES = 4 * 1024 * 1024
MAX_METADATA_DEPTH = 16


class MetadataLimitError(ValueError):
    # Never include the rejected source text in diagnostics or validation messages.
    def __init__(self) -> None:
        super().__init__("Source metadata exceeds the supported byte or nesting limit")


def metadata_bytes(value: object, maximum: int = MAX_METADATA_RECORD_BYTES) -> int:
    # Check before JSON encoding so oversized fields, wide structures and deep nesting cannot allocate another large copy.
    remaining = maximum

    def charge(item: object, depth: int) -> None:
        # A small bounded traversal also rejects cycles before Pydantic or JSON recursively copies provider values.
        nonlocal remaining
        if depth > MAX_METADATA_DEPTH or remaining < 0:
            raise MetadataLimitError()
        if isinstance(item, str):
            if len(item) > min(MAX_METADATA_FIELD_BYTES, remaining):
                raise MetadataLimitError()
            length = len(item.encode("utf-8"))
            if length > MAX_METADATA_FIELD_BYTES:
                raise MetadataLimitError()
            remaining -= length + 2
        elif isinstance(item, dict):
            remaining -= 2
            for key, child in item.items():
                if not isinstance(key, str):
                    raise MetadataLimitError()
                charge(key, depth + 1)
                remaining -= 2
                charge(child, depth + 1)
        elif isinstance(item, list | tuple):
            remaining -= 2
            for child in item:
                remaining -= 1
                charge(child, depth + 1)
        elif item is None or isinstance(item, bool):
            remaining -= 5
        elif isinstance(item, int):
            if item.bit_length() > 256:
                raise MetadataLimitError()
            remaining -= len(str(item))
        elif isinstance(item, float) and math.isfinite(item):
            remaining -= len(str(item))
        else:
            raise MetadataLimitError()
        if remaining < 0:
            raise MetadataLimitError()

    charge(value, 0)
    # Account for escaped Unicode and control characters before ordinary JSON persistence can enlarge provider text.
    size = len(json.dumps(value, ensure_ascii=True).encode("utf-8"))
    if size > maximum:
        raise MetadataLimitError()
    return size
