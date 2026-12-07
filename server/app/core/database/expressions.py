"""Text projections that retain the catalogue's comparison and search contract."""

from sqlalchemy import type_coerce
from sqlalchemy.sql.elements import SQLColumnExpression, TypeCoerce

from app.core.database.types import String


def catalogue_text(expression: SQLColumnExpression) -> TypeCoerce:
    # SQL functions otherwise return generic strings that lose deterministic pattern matching.
    return type_coerce(expression, String())


def escape_like_literal(value: str) -> str:
    # Keep user-entered wildcards literal in patterns that use a backslash escape.
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
