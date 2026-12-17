"""Validate successful SDK tool results against their discovered contracts."""

import json
from time import perf_counter

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError


class Tools:
    def __init__(self, client, definitions, record):
        # Use the caller's live discovery response as the wire contract.
        self.client = client
        self.definitions = {tool.name: tool for tool in definitions}
        self.record = record

    async def call(self, operation, **arguments):
        # Check both representations as well as.output_schema before the workflow asserts business facts.
        tool = self.definitions[operation]
        payload = {"input": arguments}
        Draft202012Validator(tool.input_schema).validate(payload)
        began = perf_counter()
        result = await self.client.call_tool_mcp(operation, payload)
        if result.is_error:
            code = json.loads(result.content[0].text).get("code")
            raise AssertionError(f"{operation} returned {code}")
        data = result.structured_content
        assert data is not None, operation
        try:
            Draft202012Validator(
                tool.output_schema, format_checker=FormatChecker()
            ).validate(data)
        except ValidationError as error:
            raise AssertionError(
                f"{operation} response violated {error.validator} at {list(error.absolute_path)}"
            ) from None
        assert len(result.content) == 1 and result.content[0].type == "text", operation
        assert json.loads(result.content[0].text) == data, operation
        elapsed = perf_counter() - began
        self.record(
            "mcp_success",
            f"{operation} | {elapsed:.6f} | {len(result.model_dump_json().encode())}",
        )
        return data
