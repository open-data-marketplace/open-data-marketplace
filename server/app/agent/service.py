"""Agents SDK orchestration, authorization renewal and the stable streaming contract."""

import asyncio
import json
import logging
import re
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from typing import cast

from agents import (
    Agent,
    MaxTurnsExceeded,
    Model,
    RunConfig,
    RunContextWrapper,
    RunHooks,
    Runner,
    TResponseInputItem,
)
from fastapi import FastAPI
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)
from openai.types.responses import ResponseTextDeltaEvent
from sqlalchemy import select

from app.core.database.session import SessionLocal
from app.core.identity import PRODUCT_NAME
from app.data_management_maturity.metric_catalogue import BY_ID
from app.data_management_maturity.metric_measurement import SharedMetricResult
from app.domains.model import Domain
from app.investigations import orchestration
from app.investigations import service as investigations
from app.investigations.contracts import AssistantPageContext
from app.semantic_index.indexing.resources import offload

from . import conversations
from .execution import current_browser_actor
from .prompts import instructions_for
from .providers import generation_provider
from .schemas import (
    ChatConversation,
    ChatEntityType,
    ChatEvent,
    ChatScope,
    ChatSource,
    ChatTurn,
)
from .settings import agent_settings
from .tools import (
    AgentContext,
    available_tools,
    load_sources,
    publication_blocks,
    reauthorize_issue_source,
)

logger = logging.getLogger(__name__)
CITATION = re.compile(
    r"\[(data_product|use_case|business_term|data_asset|access_request|source_system|data_domain|data_issue):([^\]\s]+)\]"
)
METRIC_QUANTITY = re.compile(r"\b\d+(?:\.\d+)?\s*%|\b\d+\s+(?:of|out of)\s+\d+\b", re.I)


@asynccontextmanager
async def agent_lifespan(app: FastAPI) -> AsyncIterator[None]:
    # One server-side client serves all turns; traces and provider-side storage are disabled.
    settings = agent_settings()
    provider = generation_provider(settings)
    client = provider.async_client() if settings.ready else None
    app.state.agent_model = provider.agent_model(client) if client else None
    logger.info("event=marketplace_agent_readiness ready=%s", settings.ready)
    try:
        yield
    finally:
        if client:
            await client.close()


async def authorized_history(
    conversation: ChatConversation, state: AgentContext, *, for_provider: bool = False
) -> ChatConversation:
    # A revoked or changed source invalidates the whole stored answer, not just its card.
    turns: list[ChatTurn] = []
    for turn in conversation.turns:
        evidence_authorized = True
        issue_failed = False
        for source in turn.sources:
            if source.entity_type == "data_issue":
                try:
                    await offload(
                        lambda source=source: reauthorize_issue_source(
                            source, conversation.id, state.principal.principal_id
                        )
                    )
                except Exception:
                    # A failed access check must never return either saved issue prose or its card.
                    evidence_authorized = False
                    issue_failed = True
        for evidence_id in turn.evidence_refs:
            try:
                await orchestration.authorized_receipt(
                    "general",
                    conversation.id,
                    evidence_id,
                    state.principal.principal_id,
                )
            except Exception:
                evidence_authorized = False
                break
        legacy = bool(turn.answer) and (
            (not turn.sources and not turn.evidence_refs)
            or any(source.evidence_contract_version is None for source in turn.sources)
        )
        issue_citations = {
            int(identifier)
            for kind, identifier in CITATION.findall(turn.answer)
            if kind == "data_issue" and identifier.isdigit()
        }
        verified_issues = {
            source.entity_id
            for source in turn.sources
            if source.entity_type == "data_issue" and source.provenance is not None
        }
        if legacy or issue_citations - verified_issues:
            evidence_authorized = False
        if not turn.evidence_refs and any(
            turn.answer.startswith(definition.display_name + ":")
            or (
                definition.metric_id in turn.answer
                and METRIC_QUANTITY.search(turn.answer)
            )
            for definition in BY_ID.values()
        ):
            # Pre-migration metric turns cannot be bound to a receipt, so require refresh.
            evidence_authorized = False
        identities: list[tuple[ChatEntityType, int]] = [
            (source.entity_type, source.entity_id)
            for source in turn.sources
            if not ((issue_failed or legacy) and source.entity_type == "data_issue")
        ]
        sources = await offload(
            lambda identities=identities: load_sources(identities, state.principal)
        )
        unchanged = (
            evidence_authorized
            and len(sources) == len(turn.sources)
            and all(
                current.model_dump(exclude={"evidence", "provenance"})
                == old.model_dump(exclude={"evidence", "provenance"})
                for current, old in zip(sources, turn.sources, strict=False)
            )
        )
        if for_provider and not unchanged:
            # The original user question can quote earlier evidence and must stay out of provider replay too.
            continue
        # Safe current catalogue cards can survive a failed issue claim; prose cannot be segmented reliably.
        safe_sources = [
            source for source in sources if source.entity_type != "data_issue"
        ]
        restored_sources = (
            [
                current.model_copy(update={"provenance": old.provenance})
                for current, old in zip(sources, turn.sources, strict=False)
            ]
            if unchanged
            else safe_sources
            if issue_failed or legacy
            else []
        )
        turns.append(
            turn.model_copy(
                update={
                    "sources": restored_sources,
                    "evidence_refs": turn.evidence_refs if unchanged else [],
                    "answer": turn.answer
                    if unchanged
                    else "This answer is no longer available because its evidence or source access changed. Please ask again.",
                }
            )
        )
    return conversation.model_copy(update={"turns": turns})


def previous_model_turns(
    conversation: ChatConversation, message: ChatTurn, state: AgentContext
) -> list[tuple[ChatTurn, str]]:
    # Keep whole recent messages within a separate bounded history window.
    selected: list[tuple[ChatTurn, str]] = []
    limit = state.settings.max_history_messages // 2
    if not limit:
        return selected
    remaining = state.settings.max_context_characters
    previous = [
        turn
        for turn in conversation.turns
        if turn.id != message.id and turn.status == "completed"
    ]
    for turn in reversed(previous[-limit:]):
        context = "\nSources previously discussed: " + ", ".join(
            f"[{source.entity_type}:{source.entity_id}] {source.name}"
            for source in turn.sources
        )
        answer = turn.answer + context
        if len(turn.prompt) + len(answer) > remaining:
            break
        selected.append((turn, answer))
        remaining -= len(turn.prompt) + len(answer)
    return list(reversed(selected))


def model_history(
    conversation: ChatConversation, message: ChatTurn, state: AgentContext
) -> list[TResponseInputItem]:
    # Assemble provider messages from the same bounded turns the run will recheck.
    items: list[TResponseInputItem] = []
    for turn, answer in previous_model_turns(conversation, message, state):
        items.extend(
            cast(
                list[TResponseInputItem],
                [
                    {"role": "user", "content": turn.prompt},
                    {"role": "assistant", "content": answer},
                ],
            )
        )
    items.append(
        {
            "role": "user",
            "content": json.dumps(
                {
                    "question": message.prompt,
                    "investigation_scope": state.investigation.explicit_scope.model_dump()
                    if state.investigation.explicit_scope
                    else None,
                    "page_origin": state.investigation.page_origin,
                    "page_scope": state.investigation.page_context.model_dump()
                    if state.investigation.page_context
                    else None,
                    "page_metric_id": state.investigation.page_metric_id,
                    "selected_metric_id": state.investigation.selected_metric_id,
                    # Follow-up explanations need the rule even after measurement leaves chat history.
                    "selected_metric_definition": BY_ID[
                        state.investigation.selected_metric_id
                    ].model_dump()
                    if state.investigation.selected_metric_id
                    else None,
                    "selected_entity": state.investigation.selected_entity.model_dump()
                    if state.investigation.selected_entity
                    else None,
                    "active_finding_set": state.investigation.active_finding_set,
                    "recent_evidence_refs": state.investigation.evidence_refs[-3:],
                }
            ),
        }
    )
    return items


def validate_answer(answer: str, state: AgentContext) -> str:
    # Copy the one observed legacy misspelling only when its exact resource was checked.
    answer = re.sub(
        r"\[datap_product:([1-9]\d*)\]",
        lambda m: (
            f"[data_product:{m[1]}]"
            if f"data_product:{m[1]}" in state.sources
            else m[0]
        ),
        answer,
    )
    # Unknown kinds and malformed identities cannot survive as ordinary unlinked prose.
    for token in re.findall(r"\[[A-Za-z_]+:[^\]\s]+\]", answer):
        if not CITATION.fullmatch(token):
            raise ValueError("Unsupported or malformed citation")
    # Unsupported model citations never become completed answers or stored facts.
    if not answer.strip() or len(answer) > state.settings.max_answer_characters:
        raise ValueError("Invalid answer length")
    # Aggregate numbers in a metric investigation require a checked measurement from this turn.
    if (
        not state.metric_evidence
        and (
            state.investigation.selected_metric_id is not None
            or re.search(
                r"\b(?:product\s+reuse|cde\s+(?:quality\s+)?coverage)\b",
                state.question,
                re.I,
            )
        )
        and METRIC_QUANTITY.search(answer)
    ):
        raise ValueError("Unchecked metric quantity")
    citations = {
        f"{kind}:{identifier}" for kind, identifier in CITATION.findall(answer)
    }
    if citations - state.sources.keys() or (state.sources and not citations):
        raise ValueError("Unsupported or missing citations")
    if state.issue_lookup_attempted and not any(
        source.entity_type == "data_issue" for source in state.sources.values()
    ):
        raise ValueError("Issue evidence unavailable")
    if any(
        source.entity_type == "data_issue"
        and f"data_issue:{source.entity_id}" not in citations
        for source in state.sources.values()
    ):
        raise ValueError("Unsupported or missing citations")
    if re.search(r"(?:https?://|marketplace://|\]\()", answer):
        raise ValueError("Unsupported generated links")
    if state.metric_evidence:
        # All numerical facts are rendered from checked results, not provider prose.
        return " ".join(
            investigations.metric_summary(result) for _, result in state.metric_evidence
        )
    return answer


async def refresh_sources(
    state: AgentContext, *, allow_changed: bool = False
) -> list[ChatSource]:
    """Renew issue receipts as well as current cards before normal or partial disclosure."""
    eligible = dict(state.sources)
    for key, source in state.sources.items():
        if source.entity_type == "data_issue":
            try:
                await offload(
                    lambda source=source: reauthorize_issue_source(
                        source, state.conversation_id, state.principal.principal_id
                    )
                )
            except Exception:
                if not allow_changed:
                    raise
                # Failed issue evidence cannot poison independently authorized catalogue cards.
                eligible.pop(key)
                if source.provenance:
                    state.new_evidence_refs = [
                        reference
                        for reference in state.new_evidence_refs
                        if reference != source.provenance.evidence_id
                    ]
    if state.sources and not eligible:
        raise ValueError("Issue evidence unavailable")
    sources = await offload(
        lambda: load_sources(
            [(source.entity_type, source.entity_id) for source in eligible.values()],
            state.principal,
        )
    )
    if len(sources) != len(eligible) or (
        any(
            (not allow_changed or source.entity_type == "data_issue")
            and source.model_dump(exclude={"evidence", "provenance"})
            != state.sources[f"{source.entity_type}:{source.entity_id}"].model_dump(
                exclude={"evidence", "provenance"}
            )
            for source in sources
        )
    ):
        raise ValueError("Source visibility changed")
    return [
        source.model_copy(
            update={
                "evidence": state.sources[
                    f"{source.entity_type}:{source.entity_id}"
                ].evidence,
                "provenance": state.sources[
                    f"{source.entity_type}:{source.entity_id}"
                ].provenance,
            }
        )
        for source in sources
    ]


async def require_live_session(state: AgentContext) -> None:
    # HTTP browser contexts carry the authenticated generation without retaining the cookie or a connection.
    if state.principal.session_version is None:
        return

    def check() -> None:
        with SessionLocal() as db:
            current_browser_actor(db, state.principal)

    await offload(check)


async def renew_receipts(state: AgentContext) -> None:
    # Non-card evidence such as metrics and relationship observations must pass independently.
    for reference in dict.fromkeys(state.new_evidence_refs):
        await orchestration.authorized_receipt(
            "general", state.conversation_id, reference, state.principal.principal_id
        )


class CheckedModelTurns(RunHooks[AgentContext]):
    def __init__(self, history: ChatConversation):
        # Retain exactly the previously authorized turns selected for this provider run.
        self.history = history
        self.started = False

    async def on_llm_start(
        self,
        context: RunContextWrapper[AgentContext],
        agent: Agent[AgentContext],
        system_prompt: str | None,
        input_items: list[TResponseInputItem],
    ) -> None:
        # The SDK replays tool results between model calls. Abort a stale replay before it leaves the server.
        state = context.context
        await require_live_session(state)
        if self.started:
            if self.history.turns:
                current = await authorized_history(
                    self.history, state, for_provider=True
                )
                if len(current.turns) != len(self.history.turns):
                    raise ValueError("Source visibility changed")
            if state.sources:
                await refresh_sources(state)
            await renew_receipts(state)
        self.started = True


def failure_message(error: Exception, correlation: str) -> str:
    # Explain actionable provider categories without forwarding exception bodies.
    if isinstance(error, AuthenticationError):
        message = "Marketplace AI authentication failed. Ask an administrator to check the server provider."
    elif isinstance(error, RateLimitError):
        message = "Marketplace AI is busy. Please retry shortly."
    elif isinstance(error, (APITimeoutError, TimeoutError)):
        message = "Marketplace AI timed out. Try a narrower question or retry."
    elif isinstance(error, APIConnectionError):
        message = "Marketplace AI could not reach the provider. Please retry."
    elif isinstance(error, MaxTurnsExceeded):
        message = (
            "Marketplace AI reached its discovery limit. Try a more specific question."
        )
    else:
        message = "Marketplace AI could not complete this response. Please retry."
    return f"{message} Reference: {correlation}"


async def stream_message(
    state: AgentContext,
    message: ChatTurn,
    model: Model,
    scope: ChatScope = "marketplace",
    page_context: AssistantPageContext | None = None,
) -> AsyncGenerator[ChatEvent, None]:
    # SDK events reflect actual tools and generation; no simulated retrieval progress.
    sequence = 0
    started = perf_counter()
    result = None
    status = "failed"
    answer = ""
    buffered_deltas: list[str] = []
    state.request_id = message.request_id or message.id
    state.question = message.prompt
    sources = []

    def event(kind, **payload) -> ChatEvent:
        # Every event can be associated with one ordered conversation turn.
        nonlocal sequence
        sequence += 1
        return ChatEvent(
            type=kind,
            conversation_id=state.conversation_id,
            message_id=message.id,
            sequence=sequence,
            **payload,
        )

    try:
        async with asyncio.timeout(state.settings.timeout_seconds):
            yield event("message_started")
            await require_live_session(state)
            history = await offload(
                lambda: conversations.read(
                    state.conversation_id, state.principal.principal_id
                )
            )
            history = await authorized_history(history, state, for_provider=True)
            state.known_issue_ids.update(
                source.entity_id
                for turn in history.turns
                for source in turn.sources
                if source.entity_type == "data_issue" and source.provenance is not None
            )
            state.investigation, revision = await orchestration.load_context(
                "general",
                state.conversation_id,
                state.principal.principal_id,
                page_details=page_context,
            )

            def explicit_scope():
                # A live directory disambiguates named Domains without trusting prior prose.
                with SessionLocal() as db:
                    names = dict(db.execute(select(Domain.id, Domain.name)).all())
                return investigations.scope_from_question(message.prompt, names)

            try:
                chosen = await offload(explicit_scope)
            except ValueError as clarification:
                answer = str(clarification)
                await offload(
                    lambda: conversations.finish(
                        state.conversation_id,
                        state.principal.principal_id,
                        message.id,
                        answer,
                        [],
                        False,
                        "completed",
                    )
                )
                status = "completed"
                yield event("answer_delta", text=answer)
                yield event("message_completed", text=answer)
                return
            if chosen is not None:
                state.investigation, revision = await offload(
                    lambda: investigations.switch_scope(
                        "general",
                        state.conversation_id,
                        state.principal.principal_id,
                        revision,
                        chosen,
                    )
                )
            reuse_evidence = bool(
                re.search(
                    r"\b(retry|explain (?:that|it) again)\b", message.prompt.casefold()
                )
                and state.investigation.evidence_refs
            )
            if reuse_evidence:
                # An explanation retry keeps the current checked observation unless it expired.
                receipt = await offload(
                    lambda: investigations.evidence(
                        "general",
                        state.conversation_id,
                        state.investigation.evidence_refs[-1],
                        state.principal.principal_id,
                    )
                )
                if receipt.source_capability == "shared_metric":
                    state.new_evidence_refs.append(receipt.evidence_id)
                    state.metric_evidence.append(
                        (
                            receipt.evidence_id,
                            SharedMetricResult.model_validate(
                                receipt.payload["result"]
                            ),
                        )
                    )
            if (
                re.search(
                    r"\b(this one|that one|this product|that product)\b",
                    message.prompt.casefold(),
                )
                and state.investigation.selected_entity is None
            ):
                answer = "Which record do you mean? Select a record or give its ID."
                await offload(
                    lambda: conversations.finish(
                        state.conversation_id,
                        state.principal.principal_id,
                        message.id,
                        answer,
                        [],
                        False,
                        "completed",
                    )
                )
                status = "completed"
                yield event("answer_delta", text=answer)
                yield event("message_completed", text=answer)
                return
            selected_tools = await offload(lambda: available_tools(state.principal))
            if scope == "use_case_inspiration":
                # The read-only workflow does not expose a mutation for retrieved text to invoke.
                selected_tools = [
                    tool
                    for tool in selected_tools
                    if tool.name not in orchestration.NATIVE_MUTATION_TOOLS
                ]
            elif not publication_blocks(message.prompt):
                selected_tools = [
                    tool
                    for tool in selected_tools
                    if tool.name != "data_product_publish"
                ]
            if reuse_evidence and state.metric_evidence:
                selected_tools = [
                    tool
                    for tool in selected_tools
                    if tool.name != "data_management_get_metric"
                ]
            from .execution import prioritize

            selected_tools = prioritize(selected_tools, message.prompt)
            agent = orchestration.coordinator(
                context_type=AgentContext,
                name=f"{PRODUCT_NAME} AI",
                instructions=instructions_for(scope),
                model=model,
                tools=selected_tools,
                settings=state.settings,
            )
            result = Runner.run_streamed(
                agent,
                input=model_history(history, message, state),
                context=state,
                hooks=CheckedModelTurns(
                    history.model_copy(
                        update={
                            "turns": [
                                turn
                                for turn, _ in previous_model_turns(
                                    history, message, state
                                )
                            ]
                        }
                    )
                ),
                max_turns=state.settings.max_turns,
                run_config=RunConfig(
                    tracing_disabled=True, trace_include_sensitive_data=False
                ),
            )
            async for sdk_event in result.stream_events():
                if sdk_event.type == "raw_response_event" and isinstance(
                    sdk_event.data, ResponseTextDeltaEvent
                ):
                    answer += sdk_event.data.delta
                    if len(answer) > state.settings.max_answer_characters:
                        raise ValueError("Answer budget exhausted")
                    # Keep provider prose private until grounding and current source access pass.
                    if sdk_event.data.delta:
                        buffered_deltas.append(sdk_event.data.delta)
                elif sdk_event.type == "run_item_stream_event":
                    if sdk_event.item.type == "tool_call_item":
                        name = getattr(sdk_event.item.raw_item, "name", None)
                        yield event(
                            "tool_started",
                            tool=name
                            if name in {tool.name for tool in agent.tools}
                            else None,
                        )
                    elif sdk_event.item.type == "tool_call_output_item":
                        yield event("tool_completed", degraded=state.degraded)
            from .execution import log_usage

            log_usage(state, result.context_wrapper.usage)
            answer = validate_answer(str(result.final_output), state)
            # Permission changes during generation invalidate delivery as well as storage.
            sources = await refresh_sources(state)
            # Persist supporting-receipt ancestry before any grounded answer reaches the browser.
            composed = await orchestration.finalize_receipts(
                "general",
                state.conversation_id,
                state.principal.principal_id,
                state.new_evidence_refs,
            )
            if composed:
                state.new_evidence_refs.append(composed)
            await require_live_session(state)
            # Only replay provider chunks when they exactly match the validated final answer.
            # Intermediate SDK prose must never replace or precede the approved response.
            deltas = (
                buffered_deltas
                if state.settings.streaming_enabled
                and "".join(buffered_deltas) == answer
                else [answer]
            )
            await offload(
                lambda: conversations.finish(
                    state.conversation_id,
                    state.principal.principal_id,
                    message.id,
                    answer,
                    sources,
                    state.degraded,
                    "completed",
                    state.new_evidence_refs,
                )
            )
            status = "completed"
            if sources:
                # Announce checked, persisted cards only after the final authorization boundary.
                yield event("sources_updated", sources=sources, degraded=state.degraded)
            for delta in deltas:
                yield event("answer_delta", text=delta)
            yield event(
                "message_completed",
                text=answer,
                sources=sources,
                degraded=state.degraded,
            )
    except (asyncio.CancelledError, GeneratorExit):
        status = "cancelled"
        raise
    except Exception as error:
        # Logs omit prompts, tool arguments, context, exception messages and secrets.
        logger.warning(
            "event=marketplace_agent_failed correlation_id=%s category=%s validation=%s",
            state.correlation_id,
            type(error).__name__,
            # Fixed labels correlate grounding failures without logging provider content or secrets.
            {
                "Invalid answer length": "answer_length",
                "Unsupported or missing citations": "citations",
                "Unsupported generated links": "links",
                "Source visibility changed": "source_changed",
                "Unchecked metric quantity": "unchecked_metric",
            }.get(str(error), "other")
            if isinstance(error, ValueError)
            else "not_applicable",
        )
        if state.metric_evidence or state.sources:
            try:
                # Stored evidence is reauthorized before a failed narrative becomes a partial answer.
                await require_live_session(state)
                for evidence_id, _ in state.metric_evidence:
                    await orchestration.authorized_receipt(
                        "general",
                        state.conversation_id,
                        evidence_id,
                        state.principal.principal_id,
                    )
                current_sources = await refresh_sources(state, allow_changed=True)
                await renew_receipts(state)
                summary = " ".join(
                    investigations.metric_summary(result)
                    for _, result in state.metric_evidence
                )
                if current_sources:
                    summary += (
                        " Checked catalogue records: "
                        + ", ".join(
                            f"{source.name} ({source.entity_type} {source.entity_id})"
                            for source in current_sources
                        )
                        + "."
                    )
                answer = (
                    summary.strip()
                    + f" The explanation could not be completed. Reference: {state.correlation_id}"
                )
                await offload(
                    lambda: conversations.finish(
                        state.conversation_id,
                        state.principal.principal_id,
                        message.id,
                        answer,
                        current_sources,
                        True,
                        "partial",
                        state.new_evidence_refs,
                    )
                )
                status = "partial"
                yield event("answer_delta", text=answer)
                yield event(
                    "message_completed",
                    text=answer,
                    sources=current_sources,
                    degraded=True,
                    partial=True,
                )
            except Exception:
                yield event(
                    "message_failed", text=failure_message(error, state.correlation_id)
                )
        else:
            yield event(
                "message_failed", text=failure_message(error, state.correlation_id)
            )
    finally:
        if result is not None and not result.is_complete:
            result.cancel()
        if status not in {"completed", "partial"}:
            await offload(
                lambda: conversations.finish(
                    state.conversation_id,
                    state.principal.principal_id,
                    message.id,
                    "",
                    [],
                    state.degraded,
                    status,
                )
            )
        logger.info(
            "event=marketplace_agent_finished correlation_id=%s principal_id=%s status=%s tools=%s sources=%s elapsed_ms=%s",
            state.correlation_id,
            state.principal.principal_id,
            status,
            state.calls,
            len(sources),
            int((perf_counter() - started) * 1000),
        )
