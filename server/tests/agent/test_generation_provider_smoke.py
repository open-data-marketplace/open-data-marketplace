"""Opt-in live generation checks using only synthetic prompts and tool results."""

import asyncio
import os

import pytest
from agents import Agent, RunConfig, Runner, function_tool
from pydantic import BaseModel

from app.agent.providers import generation_provider
from app.agent.settings import agent_settings
from tests.agent.test_agent import message, setup_run, source, state

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_GENERATION_PROVIDER_SMOKE") != "1",
    reason="explicit opt-in required for paid synthetic provider checks",
)


class SyntheticDraft(BaseModel):
    name: str
    description: str


def test_live_text_and_structured_drafts():
    provider = generation_provider(agent_settings())
    text = provider.generate_text(
        instructions="Define the supplied synthetic business term in one sentence.",
        input="Synthetic widget: a fictional object used only for software testing.",
        max_output_tokens=512,
    )
    assert text.strip()
    draft = provider.generate_structured(
        instructions="Return a name and description for this synthetic test concept.",
        input="Synthetic widget: a fictional object used only for software testing.",
        text_format=SyntheticDraft,
        max_output_tokens=1024,
    )
    assert draft.name.strip() and draft.description.strip()


def test_live_streamed_agent_tool_round_trip():
    async def scenario():
        calls: list[str] = []

        @function_tool
        def lookup_synthetic_product(name: str) -> str:
            """Look up a fictional product used only for this integration test."""
            calls.append(name)
            return "Synthetic Widget has test identifier SW-42. It is fictional."

        settings = agent_settings()
        provider = generation_provider(settings)
        async with provider.async_client() as client:
            agent = Agent(
                name="Synthetic adapter check",
                instructions=(
                    "You must call lookup_synthetic_product before answering. "
                    "Report the identifier returned by that tool. Do not invent an identifier."
                ),
                model=provider.agent_model(client),
                tools=[lookup_synthetic_product],
                model_settings=provider.model_settings(1024),
            )
            async with asyncio.timeout(settings.timeout_seconds):
                result = Runner.run_streamed(
                    agent,
                    input="Look up Synthetic Widget and report its identifier.",
                    max_turns=3,
                    run_config=RunConfig(
                        tracing_disabled=True, trace_include_sensitive_data=False
                    ),
                )
                deltas = []
                async for event in result.stream_events():
                    if (
                        event.type == "raw_response_event"
                        and event.data.type == "response.output_text.delta"
                    ):
                        deltas.append(event.data.delta)
            assert calls
            assert "SW-42" in result.final_output
            assert "SW-42" in "".join(deltas)
            usage = result.context_wrapper.usage
            assert usage.requests >= 2
            assert usage.input_tokens > 0 and usage.output_tokens > 0
            print(
                f"provider={settings.provider} model={settings.model} "
                f"requests={usage.requests} input_tokens={usage.input_tokens} "
                f"output_tokens={usage.output_tokens} tool_calls={len(calls)}"
            )

    asyncio.run(scenario())


def test_live_marketplace_stream_with_synthetic_sources(monkeypatch):
    async def scenario():
        # Replace only catalogue/persistence boundaries; use real Marketplace tools and orchestration.
        from app.agent import service

        settings = agent_settings()
        ctx, turn = state(), message()
        ctx.settings = settings
        turn = turn.model_copy(
            update={
                "prompt": (
                    "This is a synthetic software test. Call data_product_get with entity_id 42 "
                    "and summarise that product with its source citation. Do not search."
                ),
            }
        )
        writes = setup_run(monkeypatch, ctx, turn)
        monkeypatch.setattr(
            "app.agent.tools.details",
            lambda *_: ([source()], {"update_frequency": "daily"}),
        )
        provider = generation_provider(settings)
        async with provider.async_client() as client:
            events = [
                event
                async for event in service.stream_message(
                    ctx,
                    turn,
                    provider.agent_model(client),
                )
            ]
        assert events[-1].type == "message_completed", [event.type for event in events]
        assert any(event.type == "tool_completed" for event in events)
        assert events[-1].sources[0].entity_id == 42
        assert "[data_product:42]" in events[-1].text
        assert writes[0][-1] == "completed"

    asyncio.run(scenario())
