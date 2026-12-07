"""Marketplace MCP adapter for data_product_list_limited_reuse."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    value_insights,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool
from app.mcp.value_insights import (
    FindUnusedDataProductsInput,
    FindUnusedDataProductsResponse,
)


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def find_unused_data_products(
    input: FindUnusedDataProductsInput, request: Request = _HTTP_REQUEST
) -> FindUnusedDataProductsResponse:
    """Find published Data Products with no or limited registered consumption. Consuming Use Cases are distinct active Use Cases with a discovery link or a current approved contract (approved Product approval, approved or implemented contract, current dates); a Use Case with both counts once. Implemented contracts are reported as access evidence. Returns per-evidence counts, bounded consuming Use Cases, finding_type no_consumption_evidence or limited_consumption_evidence, threshold (default 2, override with minimum_consuming_use_cases), optional data_domain_id and pagination. Non-published products are never returned; evidence is not runtime usage telemetry."""
    return await runtime._execute(
        "data_product_list_limited_reuse",
        request,
        lambda db, actor: value_insights.find_unused_data_products(db, actor, input),
        scope=_MATURITY_TOOL_SCOPE,
    )
