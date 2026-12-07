"""Offline model fixtures exercise the real Agents SDK loop and function tools."""

import asyncio
import json
from collections.abc import AsyncIterator

from agents import Model, ModelResponse
from openai.types.responses import (
    Response,
    ResponseCompletedEvent,
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
    ResponseTextDeltaEvent,
)


class ScriptedModel(Model):
    def __init__(
        self, steps: list[tuple[str, str | dict[str, object]]], delay: bool = False
    ):
        # Each step produces a real SDK response containing a tool call or answer.
        self.steps = steps
        self.inputs: list[object] = []
        self.delay = delay
        self.cancelled = False

    async def get_response(self, *args, **kwargs) -> ModelResponse:
        # Production uses streaming; accidental non-streaming calls fail the test.
        raise AssertionError("Expected SDK streaming execution")

    async def stream_response(self, *args, **kwargs) -> AsyncIterator:
        # Retain the actual model input to prove tool results and history reach the SDK.
        self.inputs.append(args[1] if len(args) > 1 else kwargs.get("input"))
        index = len(self.inputs) - 1
        if self.delay:
            try:
                await asyncio.sleep(60)
            finally:
                self.cancelled = True
        name, payload = self.steps[min(index, len(self.steps) - 1)]
        identifier = f"call-{index}"
        if name == "answer":
            text = str(payload)
            output = [
                ResponseOutputMessage(
                    id=identifier,
                    role="assistant",
                    status="completed",
                    type="message",
                    content=[
                        ResponseOutputText(
                            type="output_text", text=text, annotations=[]
                        )
                    ],
                )
            ]
            for sequence, part in enumerate(
                [text[: len(text) // 2], text[len(text) // 2 :]]
            ):
                yield ResponseTextDeltaEvent(
                    type="response.output_text.delta",
                    delta=part,
                    sequence_number=sequence,
                    item_id=identifier,
                    output_index=0,
                    content_index=0,
                    logprobs=[],
                )
        else:
            output = [
                ResponseFunctionToolCall(
                    id=identifier,
                    call_id=identifier,
                    name=name,
                    arguments=json.dumps(payload),
                    type="function_call",
                )
            ]
        response = Response.model_construct(
            id=f"response-{index}", output=output, usage=None
        )
        yield ResponseCompletedEvent(
            type="response.completed", sequence_number=3, response=response
        )
