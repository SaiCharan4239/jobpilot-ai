"""File storage. Files are encrypted before they reach the backend, local or S3."""

import shutil
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.core.crypto import decrypt, encrypt


class Backend(Protocol):
    def write(self, key: str, data: bytes) -> None: ...
    def read(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...


class LocalBackend:
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError("Storage key escapes the storage root")
        return path

    def write(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        shutil.rmtree(self._path(prefix), ignore_errors=True)


class S3Backend:
    def __init__(self, bucket: str, endpoint_url: str | None, region: str | None) -> None:
        import boto3

        self.bucket = bucket
        self.client = boto3.client("s3", endpoint_url=endpoint_url, region_name=region)

    def write(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)

    def read(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def delete_prefix(self, prefix: str) -> None:
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=f"{prefix.rstrip('/')}/"
        )
        for page in pages:
            for item in page.get("Contents", []):
                self.delete(item["Key"])


class FileStore:
    def __init__(self, backend: Backend) -> None:
        self.backend = backend

    def save(self, user_id: uuid.UUID, data: bytes) -> str:
        key = f"users/{user_id}/{uuid.uuid4()}"
        self.backend.write(key, encrypt(data))
        return key

    def load(self, key: str) -> bytes:
        return decrypt(self.backend.read(key))

    def delete(self, key: str) -> None:
        self.backend.delete(key)

    def delete_user(self, user_id: uuid.UUID) -> None:
        self.backend.delete_prefix(f"users/{user_id}")


@lru_cache
def get_store() -> FileStore:
    s = get_settings()
    if s.storage_backend == "s3":
        assert s.s3_bucket  # enforced by Settings
        return FileStore(S3Backend(s.s3_bucket, s.s3_endpoint_url, s.s3_region))
    return FileStore(LocalBackend(s.storage_local_path))
