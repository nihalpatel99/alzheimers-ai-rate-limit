import logging
import os
import time
import uuid

from fastapi import HTTPException, Request, Response
from redis.exceptions import RedisError

from cache import get_redis

logger = logging.getLogger("uvicorn.error")

LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "10"))  # 0 turns it off
WINDOW_SECONDS = 60
COOKIE_NAME = "user_id"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # one year


def get_user_id(request: Request, response: Response) -> str:
    """Identify the caller. Replace this when the app has logins."""
    try:
        return str(uuid.UUID(request.cookies.get(COOKIE_NAME, "")))
    except ValueError:
        # new visitor: count this request by IP address and set a cookie
        response.set_cookie(
            COOKIE_NAME,
            str(uuid.uuid4()),
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
        )
        return f"ip:{request.client.host}"


async def rate_limit(request: Request, response: Response) -> None:
    if LIMIT_PER_MINUTE == 0:
        return

    user_id = get_user_id(request, response)
    window, elapsed = divmod(int(time.time()), WINDOW_SECONDS)
    key = f"rate:{user_id}:{window}"
    try:
        async with get_redis().pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, WINDOW_SECONDS)
            count, _ = await pipe.execute()
    except RedisError as exc:
        logger.warning("Rate limit skipped: %s", exc)
        return

    if count > LIMIT_PER_MINUTE:
        retry_after = WINDOW_SECONDS - elapsed
        raise HTTPException(
            429,
            f"Too many requests. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )