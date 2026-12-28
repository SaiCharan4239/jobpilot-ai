"""One way to ask Claude for structured data. It gets no tools, and input is passed as data."""

import json
from functools import lru_cache
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings


class ClaudeError(Exception):
    pass


def is_configured() -> bool:
    return get_settings().anthropic_api_key is not None


@lru_cache
def _client() -> anthropic.Anthropic:
    key = get_settings().anthropic_api_key
    assert key  # callers check that it is configured
    return anthropic.Anthropic(api_key=key.get_secret_value(), timeout=180)


def structured[T: BaseModel](system: str, data: dict[str, Any], output: type[T]) -> T:
    try:
        response = _client().beta.messages.parse(
            model=get_settings().anthropic_model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": json.dumps(data, ensure_ascii=False)}],
            output_config={"effort": "low"},  # reading and comparing, not deep reasoning
            output_format=output,
            # If a safety classifier wrongly declines a request, retry on another Claude model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIError as exc:
        raise ClaudeError(f"Claude API error: {type(exc).__name__}") from exc
    except (ValidationError, ValueError) as exc:
        raise ClaudeError("Claude returned output that does not match the schema") from exc
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise ClaudeError(f"Claude stopped early: {response.stop_reason}")
    return response.parsed_output
