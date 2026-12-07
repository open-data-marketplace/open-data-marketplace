"""Typed filter values for the reviewed MySQL and Databricks predicate profiles."""

import math
from datetime import date, datetime, time

from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.data_use_contracts.filter_predicates import comparisons
from app.data_use_contracts.native_types import column_metadata
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.revision_schemas import RowFilterPolicy


def validate_filter_types(db: Session, row: RowFilterPolicy) -> None:
    # Identifiers are already membership-checked; compare values against authoritative physical column types.
    for leaf in comparisons(row.predicate):
        column = db.get(Asset, leaf.column_asset_id)
        assert column is not None
        _, logical, _ = column_metadata(db, column)
        if leaf.parameter is None:
            continue
        value = row.parameters[leaf.parameter]
        values = value if isinstance(value, list) else [value]
        for item in values:
            valid = False
            if logical == "string":
                valid = isinstance(item, str)
            elif logical == "integer":
                valid = type(item) is int
            elif logical == "number":
                valid = (
                    isinstance(item, (int, float))
                    and not isinstance(item, bool)
                    and math.isfinite(float(item))
                )
            elif logical == "boolean":
                valid = type(item) is bool and leaf.op in {"eq", "ne", "in", "not_in"}
            elif isinstance(item, str):
                try:
                    if logical == "date":
                        date.fromisoformat(item)
                    elif logical == "time":
                        time.fromisoformat(item)
                    elif logical == "timestamp":
                        datetime.fromisoformat(item)
                    else:
                        raise ValueError("Unsupported comparison type")
                    valid = True
                except ValueError:
                    valid = False
            if not valid:
                raise invalid(
                    "FILTER_VALUE_TYPE",
                    f"policies.row_filters/{row.filter_id}/parameters/{leaf.parameter}",
                    f"Use a {logical} value and an operator supported by that type",
                )
