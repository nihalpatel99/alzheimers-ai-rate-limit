import hashlib
import json
import logging
import os
import unicodedata
from functools import lru_cache

import redis
import redis.asyncio
from redis.exceptions import RedisError

from llm import CACHE_MODEL
from prompts import PROMPT_VERSION

logger = logging.getLogger("uvicorn.error")

TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "86400"))  # 24 hours
INDEX_VERSION_KEY = "index_version"
ENABLED = os.getenv("CACHE_ENABLED", "true").lower() == "true"


@lru_cache
def get_redis() -> redis.asyncio.Redis:
    return redis.asyncio.Redis.from_url(
        os.environ["REDIS_URL"],
        decode_responses=True,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
        retry=None,  # a slow cache is worse than no cache
    )


def normalize(question: str) -> str:
    text = unicodedata.normalize("NFKC", question).replace("’", "'")
    return " ".join(text.casefold().split()).rstrip(" ?!.")


async def make_key(question: str) -> str | None:
    """Return the cache key, or None if the cache is off or unavailable."""
    if not ENABLED:
        return None
    try:
        index_version = await get_redis().get(INDEX_VERSION_KEY) or "0"
    except RedisError as exc:
        logger.warning("Cache unavailable: %s", exc)
        return None
    parts = [normalize(question), CACHE_MODEL, PROMPT_VERSION, index_version]
    digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
    return f"answer:{digest}"


async def get_answer(key: str) -> dict | None:
    try:
        value = await get_redis().get(key)
    except RedisError as exc:
        logger.warning("Cache read failed: %s", exc)
        return None
    return json.loads(value) if value else None


async def save_answer(key: str, result: dict) -> None:
    try:
        await get_redis().set(key, json.dumps(result), ex=TTL_SECONDS)
    except RedisError as exc:
        logger.warning("Cache write failed: %s", exc)


def bump_index_version() -> None:
    """Make every cached answer unreachable. Call when documents change."""
    with redis.Redis.from_url(os.environ["REDIS_URL"]) as client:
        client.incr(INDEX_VERSION_KEY)