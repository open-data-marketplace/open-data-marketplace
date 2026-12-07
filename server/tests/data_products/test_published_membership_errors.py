"""MCP callers receive the same safe, actionable membership-retention conflict."""

import json

import pytest
from fastapi import HTTPException

from app.data_products.membership import (
    REMOVAL_FORBIDDEN_CODE,
    REMOVAL_FORBIDDEN_REASON,
)
from app.mcp.runtime import _safe_error


@pytest.mark.parametrize(
    "tool", ["data_product_publish", "data_product_validate_publication"]
)
def test_mcp_retention_conflict_is_permanent_and_sanitized(tool):
    # Return the known policy reason without echoing arbitrary submitted metadata or suggesting a retry.
    error = HTTPException(
        409, {"code": REMOVAL_FORBIDDEN_CODE, "message": "private submitted text"}
    )
    problem = json.loads(_safe_error(error, tool, correlation_id="retention-test"))
    assert problem["code"] == REMOVAL_FORBIDDEN_CODE
    assert problem["message"] == REMOVAL_FORBIDDEN_REASON
    assert problem["retryable"] is False
    assert problem["correlation_id"] is None
    assert "private submitted text" not in json.dumps(problem)
