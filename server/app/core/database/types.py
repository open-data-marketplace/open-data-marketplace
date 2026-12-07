"""Preserve catalogue text comparison and search semantics on PostgreSQL."""

from sqlalchemy import String as SQLString
from sqlalchemy import Text as SQLText
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import JSONB as JSON
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, ColumnElement
from sqlalchemy.sql.operators import OperatorType

__all__ = [
    "JSON",
    "CaseInsensitiveString",
    "CaseInsensitiveText",
    "SensitiveString",
    "SensitiveText",
    "String",
    "Text",
]

_PATTERN_OPERATORS = frozenset(
    {
        operators.like_op,
        operators.not_like_op,
        operators.ilike_op,
        operators.not_ilike_op,
        operators.startswith_op,
        operators.not_startswith_op,
        operators.istartswith_op,
        operators.not_istartswith_op,
        operators.endswith_op,
        operators.not_endswith_op,
        operators.iendswith_op,
        operators.not_iendswith_op,
        operators.contains_op,
        operators.not_contains_op,
        operators.icontains_op,
        operators.not_icontains_op,
    }
)
_INSENSITIVE_OPERATORS = frozenset(
    {
        operators.ilike_op,
        operators.not_ilike_op,
        operators.istartswith_op,
        operators.not_istartswith_op,
        operators.iendswith_op,
        operators.not_iendswith_op,
        operators.icontains_op,
        operators.not_icontains_op,
    }
)


class _TextComparator(SQLString.Comparator):
    def operate(
        self, op: OperatorType, *other: object, **kwargs: object
    ) -> ColumnElement[object]:
        # Let SQLAlchemy escape literal wildcards before making pattern matching deterministic.
        expression = super().operate(op, *other, **kwargs)
        if op not in _PATTERN_OPERATORS or not isinstance(expression, BinaryExpression):
            return expression
        collation = (
            self.type.collation if isinstance(self.type, SQLString) else None
        ) or "marketplace_ai_ci"

        def searchable(value: ColumnElement[object]) -> ColumnElement[object]:
            if collation == "marketplace_ai_ci":
                return func.marketplace_search_key(value.collate("C")).collate("C")
            if collation == "marketplace_as_ci" or op in _INSENSITIVE_OPERATORS:
                return func.lower(value.collate("marketplace_as_ci")).collate("C")
            return value.collate("C")

        return BinaryExpression(
            searchable(expression.left),
            searchable(expression.right),
            expression.operator,
            type_=expression.type,
            negate=expression.negate,
            modifiers=expression.modifiers,
        )


class String(SQLString):
    comparator_factory = _TextComparator

    def __init__(self, length: int | None = None, collation: str | None = None) -> None:
        super().__init__(length=length, collation=collation or "marketplace_ai_ci")


class Text(SQLText):
    comparator_factory = _TextComparator

    def __init__(self, length: int | None = None, collation: str | None = None) -> None:
        super().__init__(length=length, collation=collation or "marketplace_ai_ci")


class CaseInsensitiveString(String):
    def __init__(self, length: int | None = None, collation: str | None = None) -> None:
        super().__init__(length=length, collation=collation or "marketplace_as_ci")


class CaseInsensitiveText(Text):
    def __init__(self, length: int | None = None, collation: str | None = None) -> None:
        super().__init__(length=length, collation=collation or "marketplace_as_ci")


class SensitiveString(String):
    def __init__(self, length: int | None = None, collation: str | None = None) -> None:
        super().__init__(length=length, collation=collation or "C")


class SensitiveText(Text):
    def __init__(self, length: int | None = None, collation: str | None = None) -> None:
        super().__init__(length=length, collation=collation or "C")
