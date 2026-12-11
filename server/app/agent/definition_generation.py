"""Generate editable catalogue definitions through Marketplace AI."""

import json

from fastapi import HTTPException
from openai import APIError, APITimeoutError, RateLimitError

from app.agent.admission import synchronous_generation
from app.agent.providers import IncompleteGenerationError, generation_provider
from app.agent.settings import agent_settings


def generate_definition(
    instructions: str, context: dict[str, str], principal_id: int
) -> str:
    # Keep provider availability, error handling and output limits consistent across editors.
    settings = agent_settings()
    if not settings.ready or settings.api_key is None:
        raise HTTPException(
            status_code=503, detail="AI definition suggestions are unavailable."
        )

    # Draft generation shares the configured provider with Marketplace AI.
    try:
        with synchronous_generation(principal_id, settings):
            definition = generation_provider(settings).generate_text_with_timeout(
                timeout_seconds=settings.timeout_seconds,
                instructions=instructions,
                input=json.dumps(context),
                max_output_tokens=2048,
            )
    except (APITimeoutError, TimeoutError):
        raise HTTPException(
            status_code=504,
            detail="AI definition suggestion timed out. Please try again.",
        ) from None
    except RateLimitError:
        raise HTTPException(
            status_code=503,
            detail="AI definition suggestions are busy. Please try again later.",
        ) from None
    except IncompleteGenerationError:
        raise HTTPException(
            status_code=502,
            detail="AI did not return a complete definition. Please try again.",
        ) from None
    except APIError:
        raise HTTPException(
            status_code=502,
            detail="AI could not suggest a definition. Please try again.",
        ) from None

    # Refused, empty or incomplete answers must never replace an author's current definition.
    if not definition or len(definition) > 10_000:
        raise HTTPException(
            status_code=502,
            detail="AI did not return a complete definition. Please try again.",
        )
    return definition
