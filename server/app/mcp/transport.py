"""Keep advertised MCP inputs and safe transport errors aligned with Pydantic contracts."""

import logging
from asyncio import CancelledError
from collections.abc import Awaitable, Callable
from functools import partial
from time import perf_counter
from typing import get_type_hints
from uuid import uuid4

import anyio
import structlog
from fastapi import HTTPException
from fastmcp import FastMCP
from fastmcp.exceptions import NotFoundError, ToolError
from fastmcp.exceptions import ValidationError as FastMCPValidationError
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import FunctionTool, ToolResult
from fastmcp.utilities.json_schema import compress_schema
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS, CallToolRequestParams, ToolAnnotations
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.core.logging import safe_exception_evidence
from app.core.request_logging import REQUEST_ID
from app.mcp.naming import canonical_name, canonical_text

tool_log = structlog.get_logger(__name__)


class MarketplaceToolError(ToolError):
    # Keep the wire message intact while allowing middleware to classify the translated error.
    def __init__(self, message: str, status_code: int, receipt_id: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.receipt_id = receipt_id


def _keep_sdk_tool_record(record: logging.LogRecord) -> bool:
    # Marketplace owns the diagnostic for calls it observes. Leave every other SDK boundary alone.
    return (
        record.funcName != "call_tool"
        or "mcp_invocation_id" not in structlog.contextvars.get_contextvars()
    )


logging.getLogger("fastmcp.server.server").addFilter(_keep_sdk_tool_record)


def invalid_request_error(name: str) -> ToolError:
    from app.mcp.navigation import safe_error

    # Preserve typed errors for every tool while never reflecting rejected argument values.
    problem = safe_error(422)
    if name not in {
        "data_issue_create",
        "data_issue_add_comment",
        "data_quality_get_asset",
    }:
        problem.message = (
            "The discovery request is invalid. Check the tool's input schema."
        )
    return MarketplaceToolError(problem.model_dump_json(), 422)


class SafeToolValidation(Middleware):
    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        # Pydantic errors can include the entire rejected request, including credential-bearing identifiers.
        requested = context.message.name
        # The SDK dispatches stateful HTTP in a session task. Read the current request's
        # trusted scope instead of inheriting a possibly older task's correlation ID.
        invocation_id = uuid4().hex
        try:
            parent_id = get_http_request().scope.get("state", {}).get(REQUEST_ID)
        except RuntimeError:
            parent_id = structlog.contextvars.get_contextvars().get("correlation_id")
        tokens = structlog.contextvars.bind_contextvars(
            correlation_id=parent_id or invocation_id,
            mcp_invocation_id=invocation_id,
        )
        started = perf_counter()
        fields: dict[str, str] = {}
        try:
            # Validate the same Python types before the SDK can log rejected argument values.
            execution_context = context.fastmcp_context
            if execution_context is None:
                raise RuntimeError("MCP tool validation requires an execution context.")
            tool = await execution_context.fastmcp.get_tool(requested)
            # The public middleware boundary preserves protocol errors in the installed SDK.
            # Agent visibility is checked before schema validation; services still reauthorize execution.
            try:
                http_request = get_http_request()
                authorization = http_request.headers.get("authorization")
            except RuntimeError:
                http_request = None
                authorization = None
            from app.mcp import service
            from app.mcp.navigation import safe_error

            try:
                visible = (
                    await anyio.to_thread.run_sync(
                        partial(
                            service.agent_tool_lookup,
                            authorization,
                            requested,
                            registered=tool is not None,
                            correlation_id=invocation_id,
                        )
                    )
                    if authorization is not None
                    else tool is not None
                )
            except HTTPException as error:
                raise MarketplaceToolError(
                    safe_error(error.status_code).model_dump_json(), error.status_code
                ) from None
            except Exception:
                # Authentication or required receipt failures must fail closed without leaking infrastructure details.
                raise MarketplaceToolError(
                    safe_error(500, invocation_id).model_dump_json(), 500, invocation_id
                ) from None
            if not visible:
                # Direct Python lookup retains its SDK exception; real MCP requests use JSON-RPC errors.
                if http_request is None and execution_context.request_context is None:
                    raise NotFoundError("Tool not found or not available.")
                raise MCPError(INVALID_PARAMS, "Tool not found or not available.")
            if tool is not None:
                fields["tool_name"] = tool.name
                tool_log.debug("mcp.tool_started", **fields)
            if isinstance(tool, FunctionTool):
                arguments = context.message.arguments or {}
                accepted = set(tool.parameters.get("properties", {}))
                required = set(tool.parameters.get("required", []))
                if set(arguments) - accepted or required - set(arguments):
                    raise invalid_request_error(requested)
                annotations = get_type_hints(tool.fn)
                for name, value in arguments.items():
                    TypeAdapter(annotations[name]).validate_python(value)
            result = await call_next(context)
        except (ValidationError, FastMCPValidationError):
            tool_log.info(
                "mcp.tool_rejected",
                outcome="rejected",
                reason_code="invalid_arguments",
                duration_ms=(perf_counter() - started) * 1000,
                **fields,
            )
            raise invalid_request_error(requested) from None
        except CancelledError:
            tool_log.info(
                "mcp.tool_interrupted",
                outcome="interrupted",
                duration_ms=(perf_counter() - started) * 1000,
                **fields,
            )
            raise
        except Exception as exc:
            self._log_error(exc, started, fields)
            raise
        else:
            if isinstance(result, ToolResult) and result.is_error:
                tool_log.info(
                    "mcp.tool_rejected",
                    outcome="rejected",
                    reason_code="tool_error_result",
                    duration_ms=(perf_counter() - started) * 1000,
                    **fields,
                )
            else:
                tool_log.info(
                    "mcp.tool_completed",
                    outcome="success",
                    duration_ms=(perf_counter() - started) * 1000,
                    **fields,
                )
            return result
        finally:
            structlog.contextvars.reset_contextvars(**tokens)

    @staticmethod
    def _log_error(exc: Exception, started: float, fields: dict[str, str]) -> None:
        # Resolve only controlled categories. The SDK or Marketplace still owns the public error.
        duration = (perf_counter() - started) * 1000
        reason = None
        error: BaseException = exc
        if (
            isinstance(exc, NotFoundError)
            or isinstance(exc, MCPError)
            and exc.code == INVALID_PARAMS
        ):
            reason = "unknown_tool"
        elif isinstance(exc, MarketplaceToolError):
            status = exc.status_code
            if status != 408 and status < 500:
                reason = {
                    401: "authentication_required",
                    403: "forbidden",
                    422: "invalid_arguments",
                }.get(status, "business_rejection")
            elif exc.__context__ is not None:
                error = exc.__context__
        elif isinstance(exc, ToolError) and exc.__cause__ is not None:
            error = exc.__cause__
        if reason is not None:
            tool_log.info(
                "mcp.tool_rejected",
                outcome="rejected",
                reason_code=reason,
                duration_ms=duration,
                **fields,
            )
        else:
            # Keep the existing public failure reference searchable without attaching the raw exception.
            receipt_id = (
                exc.receipt_id if isinstance(exc, MarketplaceToolError) else None
            )
            tool_log.error(
                "mcp.tool_failed",
                mcp_receipt_id=receipt_id,
                outcome="failed",
                error_type=type(error).__name__,
                duration_ms=duration,
                mcp_trace=safe_exception_evidence(error),
                **fields,
            )


def documented_tool(
    server: FastMCP, *, annotations: dict[str, bool]
) -> Callable[[Callable[..., Awaitable[BaseModel]]], FunctionTool]:
    # FastMCP's default schema compression removes extra-field restrictions that execution still enforces.
    def register(function: Callable[..., Awaitable[BaseModel]]) -> FunctionTool:
        # Build the public input from the same model used at execution, keeping injected requests private.
        tool = FunctionTool.from_function(
            function,
            name=canonical_name(function.__name__),
            annotations=ToolAnnotations.model_validate(annotations),
        )
        # Preserve the established discovery envelope across SDK schema-compression defaults.
        if tool.output_schema is not None:
            tool.output_schema = compress_schema(
                tool.output_schema,
                prune_additional_properties=True,
                prune_titles=True,
                dereference=True,
            )
        server.add_tool(tool)
        input_model = get_type_hints(function)["input"]
        assert isinstance(input_model, type) and issubclass(input_model, BaseModel)
        schema = input_model.model_json_schema()
        definitions = schema.pop("$defs", {})
        tool.parameters = compress_schema(
            {
                "type": "object",
                "properties": {"input": schema},
                "required": ["input"],
                "additionalProperties": False,
                "$defs": definitions,
            },
            prune_additional_properties=False,
            prune_titles=True,
            dereference=True,
        )
        # Describe actual registered fields while keeping the original business limitations intact.
        original = canonical_text(tool.description or "")
        outputs = (
            ", ".join((tool.output_schema or {}).get("properties", {}))
            or "typed result"
        )
        tool.description = (
            "PURPOSE: " + original + "\n"
            "WHEN TO USE: "
            + canonical_text(input_model.__doc__ or tool.name.replace("_", " "))
            + "\n"
            "INPUTS: input; use the advertised typed schema, defaults and validation.\n"
            "OUTPUTS: "
            + outputs
            + ". Preserve completeness and applied scope where returned.\n"
            "WORKS WITH: Validated field mappings are supplied by the capability catalog.\n"
            "WORKFLOW GUIDANCE: Follow relevant returned references only; sequence dependent reads.\n"
            "LIMITATIONS: Existing scope, authorization and business caveats above apply. References grant no access."
        )
        # Generate descriptive metadata from this registration, never a second signature list.
        from app.mcp.catalog import build_catalog, discovery_metadata

        entry = build_catalog({tool.name: tool})[0]
        tool.meta = {**(tool.meta or {}), "marketplace": discovery_metadata(entry)}
        return tool

    return register
