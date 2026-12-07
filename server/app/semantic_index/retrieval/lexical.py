"""Shared SQL expression for the indexed Use Case lexical candidate prefilter."""

from sqlalchemy import (
    ColumnElement,
    SQLColumnExpression,
    Text,
    cast,
    func,
    literal,
    type_coerce,
)


def use_case_keyword_text(
    name: SQLColumnExpression[str],
    description: SQLColumnExpression[str],
    objective: SQLColumnExpression[str],
) -> ColumnElement[str]:
    # Spaces keep field boundaries; false cross-field matches are rejected by the final lexical predicates.
    # Explicit text casts and grouping also keep bound queries and reflected PostgreSQL indexes identical.
    combined: ColumnElement[str] = type_coerce(name, Text())
    for field in (description, objective):
        combined = combined.op("||", return_type=Text())(cast(literal(" "), Text()))
        combined = combined.op("||", return_type=Text())(type_coerce(field, Text()))
    return type_coerce(
        func.marketplace_search_key(combined.collate("C")),
        Text(),
    )
