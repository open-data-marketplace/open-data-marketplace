"""Allowlisted relational predicate contracts shared by API and immutable policy storage."""

from collections.abc import Iterator
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

ParameterName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]
Scalar = str | int | float | bool | None


class FilterComparison(BaseModel):
    # Owners select a stable column and operator, never an identifier or SQL fragment.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    op: Literal[
        "eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "is_null", "is_not_null"
    ]
    column_asset_id: int = Field(gt=0, strict=True)
    parameter: ParameterName | None = None

    @model_validator(mode="after")
    def require_comparison_value(self) -> Self:
        # Null checks take no parameter; every value comparison binds a named value.
        if (self.op in {"is_null", "is_not_null"}) != (self.parameter is None):
            raise ValueError(
                "Null checks take no parameter; other comparisons require one"
            )
        return self


class FilterGroup(BaseModel):
    # Explicit groups retain parentheses instead of relying on SQL precedence.
    model_config = ConfigDict(extra="forbid")
    op: Literal["and", "or"]
    arguments: list["FilterExpression"] = Field(min_length=1, max_length=100)


FilterExpression = Annotated[FilterComparison | FilterGroup, Field(discriminator="op")]
FilterGroup.model_rebuild()


def comparisons(expression: FilterExpression) -> Iterator[FilterComparison]:
    # Bound depth and work before translating a reviewed filter into a preview.
    pending: list[tuple[FilterExpression, int]] = [(expression, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if depth > 8 or count > 100:
            raise ValueError("Filters support at most 100 nodes and 8 levels")
        if isinstance(item, FilterComparison):
            yield item
        else:
            pending.extend((child, depth + 1) for child in reversed(item.arguments))


def validate_values(
    expression: FilterExpression, parameters: dict[str, Scalar | list[Scalar]]
) -> set[int]:
    # Parameter shape and referenced IDs are derived from the predicate, not trusted client summaries.
    leaves = list(comparisons(expression))
    if set(parameters) != {
        item.parameter for item in leaves if item.parameter is not None
    }:
        raise ValueError("Filter parameters must exactly match predicate references")
    for item in leaves:
        if item.parameter is None:
            continue
        value = parameters[item.parameter]
        if (item.op in {"in", "not_in"}) != isinstance(value, list):
            raise ValueError("Only IN comparisons accept list parameters")
        if value is None or value == [] or (isinstance(value, list) and None in value):
            raise ValueError(
                "Use null operators or nonempty, non-null comparison values"
            )
    return {item.column_asset_id for item in leaves}
