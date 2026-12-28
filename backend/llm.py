import asyncio
import logging
import os
import random
from functools import lru_cache

from openai import APIStatusError, APITimeoutError, AsyncOpenAI, OpenAIError
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

logger = logging.getLogger("uvicorn.error")

USE_STUB = os.getenv("USE_STUB_LLM", "true").lower() == "true"
MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
CACHE_MODEL = "stub" if USE_STUB else MODEL  # keeps stub answers separate
MAX_ATTEMPTS = 2

STUB_DELAY_SECONDS = 2
STUB_ANSWER = "Stub answer"
STUB_FAIL_MARKER = "[fail]"    # every attempt fails
STUB_FLAKY_MARKER = "[flaky]"  # each attempt has a 50% chance of failing


class LLMError(Exception):
    """The LLM call failed, whichever provider is behind it."""


class RetryableLLMError(LLMError):
    """A temporary failure: a timeout, a 429 or a 5xx."""


@retry(
    retry=retry_if_exception_type(RetryableLLMError),
    stop=stop_after_attempt(MAX_ATTEMPTS),
    wait=wait_exponential_jitter(initial=1, max=10, jitter=1),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
async def call_llm(instructions: str, prompt: str) -> str:
    if USE_STUB:
        return await _call_stub(prompt)
    return await _call_openai(instructions, prompt)


async def _call_stub(prompt: str) -> str:
    await asyncio.sleep(STUB_DELAY_SECONDS)
    if STUB_FAIL_MARKER in prompt:
        raise RetryableLLMError("Stub failure requested")
    if STUB_FLAKY_MARKER in prompt and random.random() < 0.5:
        raise RetryableLLMError("Stub flaky failure")
    return STUB_ANSWER


@lru_cache
def _get_client() -> AsyncOpenAI:
    # reads OPENAI_API_KEY from the environment
    # max_retries=0 because tenacity does the retrying
    return AsyncOpenAI(max_retries=0, timeout=30)


def _is_retryable(exc: OpenAIError) -> bool:
    if isinstance(exc, APITimeoutError):
        return True
    return isinstance(exc, APIStatusError) and (
        exc.status_code == 429 or exc.status_code >= 500
    )


async def _call_openai(instructions: str, prompt: str) -> str:
    try:
        response = await _get_client().responses.create(
            model=MODEL, instructions=instructions, input=prompt
        )
    except OpenAIError as exc:
        error_type = RetryableLLMError if _is_retryable(exc) else LLMError
        raise error_type(f"OpenAI request failed: {type(exc).__name__}") from exc
    return response.output_text