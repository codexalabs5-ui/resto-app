"""StorageProvider interface with S3-compatible and local-disk implementations (RULES.md #4).

Switch with STORAGE_BACKEND=s3|local. S3 works with AWS S3, Cloudflare R2 or MinIO
(set S3_ENDPOINT_URL). Files are served to clients through GET /api/files/{key}.
"""
import re
import secrets
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .config import settings

# Public names are random and carry no tenant or record id; ownership lives in the tenant-scoped `files` collection.
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{32}\.(png|jpg|webp)$")
LEGACY_KEY_RE = re.compile(r"^t/[0-9a-f-]{36}/[0-9a-f]{32}\.(png|jpg|webp)$")  # pre-M5 format, migrated by seed
CONTENT_TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}


def new_key(ext: str) -> str:
    return f"{secrets.token_urlsafe(24)}.{ext}"


def public_url(key: Optional[str]) -> Optional[str]:
    return f"/api/files/{key}" if key else None


class StorageProvider(ABC):
    @abstractmethod
    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    @abstractmethod
    def get(self, key: str) -> Optional[bytes]: ...


class LocalStorageProvider(StorageProvider):
    """Dev fallback: files on disk under LOCAL_STORAGE_DIR."""

    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not (KEY_RE.match(key) or LEGACY_KEY_RE.match(key)):
            raise ValueError("bad storage key")
        return self.root / key

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> Optional[bytes]:
        path = self._path(key)
        return path.read_bytes() if path.exists() else None


class S3StorageProvider(StorageProvider):
    def __init__(self):
        import boto3  # imported lazily so local dev doesn't need S3 credentials

        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region or None,
        )  # credentials come from the standard AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY env vars

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, key: str) -> Optional[bytes]:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.client.exceptions.NoSuchKey:
            return None


@lru_cache
def get_storage() -> StorageProvider:
    if settings.storage_backend == "s3":
        if not settings.s3_bucket:
            raise RuntimeError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        return S3StorageProvider()
    if settings.storage_backend == "local":
        if not settings.local_storage_dir:
            raise RuntimeError("LOCAL_STORAGE_DIR is required when STORAGE_BACKEND=local")
        return LocalStorageProvider(settings.local_storage_dir)
    raise RuntimeError("STORAGE_BACKEND must be 's3' or 'local'")
