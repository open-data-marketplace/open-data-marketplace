"""Small Agents SDK coordination helpers shared by both assistant adapters."""

from dataclasses import replace
from typing import cast

from agents import Agent, FunctionTool, Model, Tool
from pydantic import BaseModel

from app.agent.providers import generation_provider
from app.agent.settings import AgentSettings
from app.semantic_index.indexing.resources import offload

from . import service
from .contracts import AssistantPageContext, InvestigationContext, InvestigationScope

NATIVE_MUTATION_TOOLS = frozenset(
    {"data_product_execute_access_request", "data_product_publish", "use_case_create"}
)


def coordinator[TContext](
    *,
    context_type: type[TContext],
    name: str,
    instructions: str,
    model: Model,
    tools: list[FunctionTool],
    settings: AgentSettings,
    output_type: type[BaseModel] | None = None,
) -> Agent[TContext]:
    """Use one bounded SDK agent shape for discovery and governance conversations."""
    del context_type
    # Share business meaning while keeping the native SDK's distinct schemas and callable set.
    from fastmcp.tools import FunctionTool as McpFunctionTool

    from app.mcp import tools as mcp_tools
    from app.mcp.catalog import NATIVE_ALIASES, native_guidance

    native_names = {tool.name for tool in tools}
    matching = {
        NATIVE_ALIASES.get(name, name): getattr(
            mcp_tools, NATIVE_ALIASES.get(name, name)
        )
        for name in native_names
        if isinstance(
            getattr(mcp_tools, NATIVE_ALIASES.get(name, name), None), McpFunctionTool
        )
    }
    tools = [
        replace(
            tool,
            description=tool.description
            + "\n"
            + native_guidance(tool.name, native_names, matching),
        )
        if NATIVE_ALIASES.get(tool.name, tool.name) in matching
        else tool
        for tool in tools
    ]
    from app.agent.execution import (
        install_query_counter,
        native_authority,
        wrap_tool,
    )

    install_query_counter()
    tools = [
        wrap_tool(
            tool,
            settings,
            read_only=tool.name not in NATIVE_MUTATION_TOOLS,
            authorize=native_authority,
        )
        for tool in tools
    ]
    # Ordering is advisory; retaining all authorized tools avoids locking a run into its first intent.
    return Agent[TContext](
        name=name,
        instructions=instructions,
        model=model,
        tools=cast(list[Tool], tools),
        output_type=output_type,
        model_settings=generation_provider(settings).model_settings(5000),
    )


async def load_context(
    kind: str,
    conversation_id: str,
    owner_id: int,
    *,
    page: InvestigationScope | None = None,
    page_details: AssistantPageContext | None = None,
) -> tuple[InvestigationContext, int]:
    """Keep ownership and page-context updates outside the provider event loop."""
    return await offload(
        lambda: service.load_or_create(
            kind, conversation_id, owner_id, page=page, page_details=page_details
        )
    )


async def authorized_receipt(
    kind: str, conversation_id: str, evidence_id: str, owner_id: int
) -> None:
    """Renew access before either adapter delivers evidence after a failed explanation."""
    await offload(
        lambda: service.evidence(kind, conversation_id, evidence_id, owner_id)
    )


async def finalize_receipts(
    kind: str, conversation_id: str, owner_id: int, references: list[str]
) -> str | None:
    """Link a bounded answer's selected receipts and reauthorize all support before delivery."""
    from .composition import compose

    selected = list(dict.fromkeys(references))
    if not 2 <= len(selected) <= 8:
        # Larger answers retain individual checked receipts; do not expand the configured store budget.
        for reference in selected:
            await authorized_receipt(kind, conversation_id, reference, owner_id)
        return None
    reference = await offload(
        lambda: compose(kind, conversation_id, owner_id, selected)
    )
    await authorized_receipt(kind, conversation_id, reference, owner_id)
    return reference
