"""Canonical presentation of stored Logical Attribute type declarations."""


def display_type(
    declared_type: str | None,
    length: int | None,
    precision: int | None,
    scale: int | None,
) -> str | None:
    """Keep unfamiliar types intact and append only explicitly stored dimensions."""
    if declared_type is None or "(" in declared_type or ")" in declared_type:
        return declared_type
    if precision is not None:
        dimensions = f"{precision},{scale}" if scale is not None else str(precision)
        return f"{declared_type}({dimensions})"
    if length is not None:
        return f"{declared_type}({length})"
    return declared_type
