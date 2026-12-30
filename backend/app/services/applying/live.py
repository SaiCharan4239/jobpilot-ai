"""Show the user the page that the agent has open, and pass on what the user does there.

Used when a website wants to see a person. Pictures and input go through Redis, encrypted and
for seconds only. They can contain a login code, so they are never logged or stored.
"""

import json
import uuid

import redis

from app.core.crypto import decrypt, encrypt
from app.core.ratelimit import get_redis
from app.schemas.applying import LiveEvent

SECONDS = 20
MOST_EVENTS = 200


def _key(application_id: uuid.UUID, what: str) -> str:
    return f"live:{application_id}:{what}"


def show(application_id: uuid.UUID, picture: bytes) -> None:
    get_redis().set(_key(application_id, "picture"), encrypt(picture), ex=SECONDS)


def watched(application_id: uuid.UUID) -> bool:
    """Whether the user is looking, so that pictures are taken only then."""
    try:
        return bool(get_redis().exists(_key(application_id, "watched")))
    except redis.RedisError:
        return False


def picture(application_id: uuid.UUID) -> bytes | None:
    store = get_redis()
    store.set(_key(application_id, "watched"), 1, ex=10)
    found = store.get(_key(application_id, "picture"))
    return decrypt(found) if isinstance(found, bytes) else None


def send(application_id: uuid.UUID, events: list[LiveEvent]) -> None:
    key = _key(application_id, "events")
    data = [encrypt(e.model_dump_json().encode()) for e in events]
    pipe = get_redis().pipeline()
    pipe.rpush(key, *data)
    pipe.ltrim(key, -MOST_EVENTS, -1)
    pipe.expire(key, SECONDS)
    pipe.execute()


def received(application_id: uuid.UUID) -> list[LiveEvent]:
    try:
        found = get_redis().lpop(_key(application_id, "events"), 50)
    except redis.RedisError:
        return []
    return [LiveEvent(**json.loads(decrypt(item))) for item in found or []]  # type: ignore[union-attr]


def ask_code(application_id: uuid.UUID, seconds: int) -> None:
    """Tell the app that the website waits for a code, so that it shows a box for it."""
    get_redis().set(_key(application_id, "code"), 1, ex=max(1, seconds))


def wants_code(application_id: uuid.UUID) -> bool:
    try:
        return bool(get_redis().exists(_key(application_id, "code")))
    except redis.RedisError:
        return False


def close(application_id: uuid.UUID) -> None:
    try:
        get_redis().delete(
            *(_key(application_id, k) for k in ("picture", "events", "watched", "code"))
        )
    except redis.RedisError:
        pass
