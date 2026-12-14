"""Store exported archives and reports, locally or in S3."""

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")


class StorageError(RuntimeError):
    """An artifact could not be stored."""


class ArtifactStore(Protocol):
    name: str

    def put(self, key: str, data: bytes, content_type: str) -> str:
        """Store data and return its location."""
        ...


def _check(key: str) -> str:
    if not _KEY.match(key):
        raise ValueError(f"invalid artifact key: {key!r}")
    return key


class LocalStore:
    name = "local"

    def __init__(self, root: str) -> None:
        self._root = Path(root)

    def put(self, key: str, data: bytes, content_type: str) -> str:
        target = self._root / _check(key)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError as exc:
            raise StorageError("The file could not be written.") from exc
        return str(target)


class S3Store:
    """Private, encrypted objects. The bucket is created by Terraform, never by the app."""

    name = "s3"

    def __init__(self, settings: Settings, client: Any = None) -> None:
        if not settings.s3_bucket:
            raise StorageError("S3_BUCKET is not set.")
        if client is None:
            import boto3

            client = boto3.client("s3", region_name=settings.aws_region)
        self._client, self._bucket, self._prefix = client, settings.s3_bucket, settings.s3_prefix

    def put(self, key: str, data: bytes, content_type: str) -> str:
        from botocore.exceptions import BotoCoreError, ClientError

        full_key = f"{self._prefix}{_check(key)}"
        try:
            self._client.put_object(
                Bucket=self._bucket, Key=full_key, Body=data, ContentType=content_type, ServerSideEncryption="AES256"
            )
        except (ClientError, BotoCoreError) as exc:
            logger.exception("S3 upload failed", extra={"event": "s3_upload_failed"})
            raise StorageError("The file could not be uploaded to S3.") from exc
        return f"s3://{self._bucket}/{full_key}"


@lru_cache
def get_store() -> ArtifactStore:
    settings = get_settings()
    return S3Store(settings) if settings.storage_backend == "s3" else LocalStore(settings.storage_local_path)
