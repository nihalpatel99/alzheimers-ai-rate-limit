import json
from collections.abc import Callable

from fastapi import HTTPException
from redis import Redis

TTL_SECONDS = 86400  # 24 hours
PROCESSING = b"processing"


def run_once(
    redis: Redis,
    key: str,
    action: Callable[[], dict],
    has_failed: Callable[[dict], bool],
) -> dict:
    """Run action once per key, and return its saved result for repeats."""
    redis_key = f"idempotency:{key}"

    claimed = redis.set(redis_key, PROCESSING, nx=True, ex=TTL_SECONDS)
    if not claimed:
        saved = redis.get(redis_key)
        # None means the first request failed a moment ago and freed the key
        if saved is None or saved == PROCESSING:
            raise HTTPException(
                409, "This upload is still being received. Try again in a moment."
            )
        result = json.loads(saved)
        if not has_failed(result):
            return result
        # the work failed later, in the background: free the key and start again
        redis.delete(redis_key)
        return run_once(redis, key, action, has_failed)

    try:
        result = action()
        redis.set(redis_key, json.dumps(result), ex=TTL_SECONDS)
    except Exception:
        redis.delete(redis_key)
        raise
    return result