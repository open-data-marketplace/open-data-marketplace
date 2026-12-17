"""One registry-backed permission and reference projection for independent agents."""

from collections import defaultdict
from collections.abc import Mapping

from fastmcp.tools import Tool

from app.external_agents.access_policy import supported_callers
from app.external_agents.permissions import SUPPORTED_PERMISSIONS
from app.external_agents.schemas import (
    AgentToolOption,
    McpPermissionGroup,
    McpReference,
    McpToolReference,
)
from app.external_agents.tool_presentation import present


def permission_options(registry: Mapping[str, Tool]) -> list[AgentToolOption]:
    # Existing grant codes are authoritative; registering a future tool never makes it selectable.
    labels = {
        "data_product_execute_access_request.prepare": "Prepare access request",
        "data_product_execute_access_request.submit": "Submit access request",
        "data_product_publish.nominate_owner": "Nominate publication owner",
        "data_quality.ingest": "Publish Data Quality execution results (HTTP)",
    }
    return present(
        [
            AgentToolOption(
                name=code,
                label=labels.get(code, code.replace("_", " ").capitalize()),
                description="Explicitly selected authority; prerequisites, role, scope and resource policy remain independently enforced.",
            )
            for code in SUPPORTED_PERMISSIONS
            if not code.startswith("data_management_maturity:")
        ],
        registry,
    )


def reference(registry: Mapping[str, Tool]) -> McpReference:
    # The complete public reference describes potential access, never a caller's live authority.
    options = permission_options(registry)
    groups: dict[str, list[AgentToolOption]] = defaultdict(list)
    for option in options:
        groups[option.business_area].append(option)
    from app.mcp.config import settings

    return McpReference(
        endpoint=settings.path.rstrip("/") + "/",
        groups=[
            McpPermissionGroup(label=label, permissions=values)
            for label, values in sorted(groups.items())
        ],
        tools=[
            McpToolReference(
                name=name,
                description=tool.description or "",
                input_schema=tool.parameters,
                output_schema=tool.output_schema,
                annotations=tool.annotations.model_dump(
                    mode="json", by_alias=True, exclude_none=True
                )
                if tool.annotations
                else {},
                permissions=[item for item in options if item.source_tool == name],
                supported_callers=supported_callers(
                    name,
                    any(
                        item.available and item.source_tool == name for item in options
                    ),
                ),
            )
            for name, tool in sorted(registry.items())
        ],
    )
