"""Store and read artifacts, in a local folder or in S3.

Both stores use the same layout, so a bucket reads like the pipeline:

  raw/datasets/<name>/...                          the labelled benchmark, as published
  raw/projects/<project>/<snapshot>.zip            what a user uploaded, before any processing
  processed/projects/<project>/<time>/files.zip    the files after approved fixes
  results/projects/<project>/<time>/report.*       reports for people
  results/evaluations/<run>/results.json           metrics of one evaluation run
"""

import logging
import re
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")


class StorageError(RuntimeError):
    """An artifact could not be stored or read."""


class ArtifactStore(Protocol):
    name: str

    def put(self, key: str, data: bytes, content_type: str) -> str:
        """Store data and return its location."""
        ...

    def get(self, key: str) -> bytes:
        """Return the stored data."""
        ...

    def keys(self, prefix: str) -> Iterator[str]:
        """Yield every key under a prefix (a folder, ending in /)."""
        ...


def _check(key: str) -> str:
    if not _KEY.match(key):
        raise ValueError(f"invalid artifact key: {key!r}")
    return key


def _check_prefix(prefix: str) -> str:
    if not prefix.endswith("/"):
        raise ValueError(f"invalid artifact prefix: {prefix!r}")
    _check(prefix.removesuffix("/"))
    return prefix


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

    def get(self, key: str) -> bytes:
        try:
            return (self._root / _check(key)).read_bytes()
        except OSError as exc:
            raise StorageError(f"{key} could not be read.") from exc

    def keys(self, prefix: str) -> Iterator[str]:
        folder = self._root / _check_prefix(prefix)
        if folder.is_dir():
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    yield path.relative_to(self._root).as_posix()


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

    def get(self, key: str) -> bytes:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            body = self._client.get_object(Bucket=self._bucket, Key=f"{self._prefix}{_check(key)}")["Body"]
            return bytes(body.read())
        except (ClientError, BotoCoreError) as exc:
            logger.exception("S3 download failed", extra={"event": "s3_download_failed"})
            raise StorageError(f"{key} could not be read from S3.") from exc

    def keys(self, prefix: str) -> Iterator[str]:
        from botocore.exceptions import BotoCoreError, ClientError

        pages = self._client.get_paginator("list_objects_v2").paginate(
            Bucket=self._bucket, Prefix=f"{self._prefix}{_check_prefix(prefix)}"
        )
        try:
            for page in pages:
                for item in page.get("Contents", []):
                    yield item["Key"].removeprefix(self._prefix)
        except (ClientError, BotoCoreError) as exc:
            logger.exception("S3 listing failed", extra={"event": "s3_list_failed"})
            raise StorageError(f"{prefix} could not be listed in S3.") from exc


@lru_cache
def get_store() -> ArtifactStore:
    settings = get_settings()
    return S3Store(settings) if settings.storage_backend == "s3" else LocalStore(settings.storage_local_path)
