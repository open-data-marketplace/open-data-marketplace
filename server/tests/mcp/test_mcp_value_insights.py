"""Verify configuration and registration of the value insight MCP tools."""

import asyncio
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.mcp.config import McpSettings
from app.mcp.tools import mcp
from app.mcp.value_insights import (
    FindUnusedDataProductsInput,
    FindUseCasesWithoutBusinessValueInput,
    find_unused_data_products,
    find_use_cases_without_meaningful_business_value,
)
from app.users.model import User

TOOLS = (
    "data_product_list_limited_reuse",
    "use_case_list_value_gaps",
)


def test_thresholds_have_safe_defaults_and_bounds() -> None:
    settings = McpSettings()

    assert settings.minimum_consuming_use_cases == 2
    assert settings.minimum_meaningful_business_values == 1
    with pytest.raises(ValidationError):
        McpSettings(minimum_consuming_use_cases=0)
    with pytest.raises(ValidationError):
        McpSettings(minimum_meaningful_business_values=0)


def test_inputs_reject_unknown_fields_and_invalid_bounds() -> None:
    for model in (FindUnusedDataProductsInput, FindUseCasesWithoutBusinessValueInput):
        assert model().limit == 25
        with pytest.raises(ValidationError):
            model(limit=51)
        with pytest.raises(ValidationError):
            model.model_validate({"unexpected": 1})
        with pytest.raises(ValidationError):
            model(domain_ids=[0])
        with pytest.raises(ValidationError):
            model(domain_ids=[1] * 1001)
    with pytest.raises(ValidationError):
        FindUnusedDataProductsInput(minimum_consuming_use_cases=0)


def test_tools_are_registered_read_only_with_one_input_object() -> None:
    catalogue = asyncio.run(mcp.get_tools())

    for name in TOOLS:
        tool = catalogue[name]
        assert tool.annotations is not None and tool.annotations.read_only_hint is True
        assert list(tool.parameters["properties"]) == ["input"]
        assert tool.description


@pytest.mark.parametrize(
    ("operation", "input_type"),
    [
        (find_unused_data_products, FindUnusedDataProductsInput),
        (
            find_use_cases_without_meaningful_business_value,
            FindUseCasesWithoutBusinessValueInput,
        ),
    ],
)
@pytest.mark.parametrize("domains", [[1, 3], []])
def test_domain_scope_is_in_both_count_and_page_queries(operation, input_type, domains):
    """Resolved multi-domain and empty scopes must filter before totals/pagination."""
    db = MagicMock()
    db.scalar.return_value = 0
    db.execute.return_value.all.return_value = []
    result = operation(db, User(id=7, role="admin"), input_type(domain_ids=domains))
    for statement in [db.scalar.call_args.args[0], db.execute.call_args.args[0]]:
        sql = str(
            statement.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        assert ".domain_id IN (" in sql
        if domains:
            assert "IN (1, 3)" in sql
        else:
            assert "1 != 1" in sql
    assert result.metadata.filters_applied["domain_ids"] == domains
    assert result.metadata.total == result.metadata.returned == 0
    assert result.metadata.has_more is False
    if input_type is FindUseCasesWithoutBusinessValueInput:
        assert (
            "The Use Case business objective field is not evaluated by this check."
            in result.limitations
        )
    db.commit.assert_not_called()
    db.add.assert_not_called()
