"""Fixed-window rate limiting in Redis, with a per-process fallback if Redis is down."""

import hashlib
import logging
import threading
import time
from functools import lru_cache

import redis

from app.core.config import get_settings
from app.core.errors import ApiError

log = logging.getLogger(__name__)
_local: dict[str, tuple[int, int]] = {}
_lock = threading.Lock()


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_timeout=1, socket_connect_timeout=1
    )


def _count_local(key: str, bucket: int) -> int:
    with _lock:
        if len(_local) > 10_000:
            _local.clear()
        seen_bucket, count = _local.get(key, (bucket, 0))
        count = count + 1 if seen_bucket == bucket else 1
        _local[key] = (bucket, count)
        return count


def enforce(scope: str, subject: str, limit: int, window_seconds: int) -> None:
    """Raise 429 once `subject` exceeds `limit` calls within the current window."""
    now = int(time.time())
    bucket = now // window_seconds
    # Hashed so that emails and IP addresses are not readable in Redis.
    name = f"rl:{scope}:{hashlib.sha256(subject.encode()).hexdigest()[:32]}"
    try:
        pipe = get_redis().pipeline()
        pipe.incr(f"{name}:{bucket}")
        pipe.expire(f"{name}:{bucket}", window_seconds)
        count = pipe.execute()[0]
    except redis.RedisError:
        log.warning("Redis unavailable; using in-process rate limiting")
        count = _count_local(name, bucket)
    if count > limit:
        retry = window_seconds - now % window_seconds
        raise ApiError(
            429,
            "rate_limited",
            f"Too many attempts. Try again in {max(1, round(retry / 60))} minute(s).",
            {"Retry-After": str(retry)},
        )
