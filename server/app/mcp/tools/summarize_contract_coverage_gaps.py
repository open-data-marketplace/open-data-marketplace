"""Marketplace MCP adapter for data_product_analyze_contract_coverage."""

from starlette.requests import Request

from app.data_management_maturity import advanced as maturity_advanced
from app.data_management_maturity.advanced_schemas import (
    ContractDiagnosticsRequest,
    ContractDiagnosticsResponse,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def summarize_contract_coverage_gaps(
    input: ContractDiagnosticsRequest,
    request: Request = _HTTP_REQUEST,
) -> ContractDiagnosticsResponse:
    """Explain aggregate contractual coverage evidence for published Products without a current approved contractual consumer. Categories count distinct Products and overlap: their sum is NOT the uncovered total. For one Product use data_management_analyze_maturity_record instead. Contractual gaps do not prove lack of runtime usage."""
    return await runtime._execute(
        "data_product_analyze_contract_coverage",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            maturity_advanced.summarize_contract_coverage_gaps(db, actor, input),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
