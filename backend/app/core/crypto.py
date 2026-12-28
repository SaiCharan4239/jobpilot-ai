"""Application-level encryption for personal data at rest."""

import json
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import LargeBinary
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings


@lru_cache
def _fernet() -> MultiFernet:
    raw = get_settings().encryption_keys.get_secret_value()
    return MultiFernet([Fernet(k.strip()) for k in raw.split(",") if k.strip()])


def encrypt(data: bytes) -> bytes:
    return _fernet().encrypt(data)


def decrypt(token: bytes) -> bytes:
    return _fernet().decrypt(token)


class EncryptedJSON(TypeDecorator[Any]):
    """JSON value stored as an encrypted blob. It cannot be queried in SQL, by design."""

    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> bytes | None:
        if value is None:
            return None
        return encrypt(json.dumps(value, ensure_ascii=False, sort_keys=True).encode())

    def process_result_value(self, value: bytes | None, dialect: Any) -> Any:
        if value is None:
            return None
        return json.loads(decrypt(bytes(value)))
