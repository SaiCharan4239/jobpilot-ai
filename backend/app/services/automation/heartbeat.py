"""Whether the background service is running, so that the web app can say so if it is not."""

import redis

from app.core.ratelimit import get_redis

KEY = "worker:heartbeat"
SILENT_AFTER_SECONDS = 180


def beat() -> None:
    try:
        get_redis().set(KEY, 1, ex=SILENT_AFTER_SECONDS)
    except redis.RedisError:
        pass  # seen as not running, which is close to the truth without Redis


def is_running() -> bool:
    try:
        return bool(get_redis().exists(KEY))
    except redis.RedisError:
        return False
