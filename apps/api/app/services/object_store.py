"""Object store for large agent-trace blobs — raw transcripts, full tool
outputs (e.g. big Bash stdout, whole file reads), and context snapshots.

Two drivers, selected by ``settings.STORAGE_DRIVER``:

  - ``"local"``  — writes under ``settings.LOCAL_STORAGE_PATH`` (zero infra, default)
  - ``"minio"``  — S3-compatible MinIO; lazy-imports the ``minio`` package so the
                    local driver has no hard dependency on it.

Postgres keeps the structured/queryable fields plus a truncated inline preview;
the full payload lives here, addressed by an opaque ``blob_key``.
"""

import io
import logging
from pathlib import Path
from typing import Optional, Tuple

from ..core.config import settings

logger = logging.getLogger(__name__)

PREVIEW_LIMIT = 2000  # chars of a payload kept inline in Postgres


def make_key(prefix: str, name: str) -> str:
    """Build a namespaced, traversal-safe blob key (e.g. ``traces/<run>/<seq>.txt``)."""
    safe = name.strip("/").replace("..", "")
    return f"{prefix.strip('/')}/{safe}"


def truncate_preview(text: Optional[str], limit: int = PREVIEW_LIMIT) -> Optional[str]:
    """Return an inline preview of ``text``, with a marker if it was truncated."""
    if text is None:
        return None
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…[truncated {len(text) - limit} chars]"


class _LocalDriver:
    """Filesystem-backed blob store (dev default; no external service)."""

    def __init__(self, base: str):
        self.base = Path(base)

    def _path(self, key: str) -> Path:
        # Resolve and confine within base to prevent traversal outside the root.
        p = (self.base / key).resolve()
        if not str(p).startswith(str(self.base.resolve())):
            raise ValueError(f"Refusing to access key outside storage root: {key}")
        return p

    def put(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            pass

    def exists(self, key: str) -> bool:
        return self._path(key).exists()


class _MinioDriver:
    """MinIO / S3-compatible blob store. Imports ``minio`` lazily."""

    def __init__(self):
        from minio import Minio  # lazy import — only needed for this driver

        self.bucket = settings.MINIO_BUCKET_NAME
        self.client = Minio(
            settings.MINIO_ENDPOINT,
            access_key=settings.MINIO_ACCESS_KEY,
            secret_key=settings.MINIO_SECRET_KEY,
            secure=settings.MINIO_USE_SSL,
        )
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def put(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        self.client.put_object(
            self.bucket,
            key,
            io.BytesIO(data),
            length=len(data),
            content_type=content_type or "application/octet-stream",
        )
        return key

    def get(self, key: str) -> bytes:
        resp = self.client.get_object(self.bucket, key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    def delete(self, key: str) -> None:
        from minio.error import S3Error

        try:
            self.client.remove_object(self.bucket, key)
        except S3Error:
            pass

    def exists(self, key: str) -> bool:
        from minio.error import S3Error

        try:
            self.client.stat_object(self.bucket, key)
            return True
        except S3Error:
            return False


class BlobStore:
    """Driver-agnostic blob facade. The driver is built lazily on first use so
    importing this module never touches the filesystem or network."""

    def __init__(self):
        self._driver = None

    @property
    def driver(self):
        if self._driver is None:
            if settings.STORAGE_DRIVER == "minio":
                self._driver = _MinioDriver()
            else:
                self._driver = _LocalDriver(settings.LOCAL_STORAGE_PATH)
        return self._driver

    # ── bytes ──
    def put_bytes(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        return self.driver.put(key, data, content_type)

    def get_bytes(self, key: str) -> bytes:
        return self.driver.get(key)

    # ── text ──
    def put_text(self, key: str, text: str, content_type: str = "text/plain") -> str:
        return self.driver.put(key, text.encode("utf-8"), content_type)

    def get_text(self, key: str) -> str:
        return self.driver.get(key).decode("utf-8")

    # ── lifecycle ──
    def delete(self, key: str) -> None:
        return self.driver.delete(key)

    def exists(self, key: str) -> bool:
        return self.driver.exists(key)

    # ── convenience for trace capture ──
    def store_with_preview(
        self,
        prefix: str,
        name: str,
        text: str,
        content_type: str = "text/plain",
        preview_limit: int = PREVIEW_LIMIT,
    ) -> Tuple[str, str]:
        """Store full ``text`` as a blob and return ``(blob_key, inline_preview)``.

        Callers persist the preview on the row and the key for lazy full-payload
        loads — the core pattern for AgentTraceEvent payloads."""
        key = make_key(prefix, name)
        self.put_text(key, text, content_type)
        return key, truncate_preview(text, preview_limit)


# Module-level singleton.
blob_store = BlobStore()
