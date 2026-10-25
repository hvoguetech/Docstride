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


def _slug(value: str) -> str:
    """Lower-case, path-safe slug for a key segment (keeps it readable in the bucket)."""
    out = "".join(c if (c.isalnum() or c in "-._") else "-" for c in str(value).strip())
    return out.strip("-").replace("..", "") or "x"


def artifact_key(
    owner: str,
    repo: str,
    owner_type: str,   # "releases" | "issues"
    owner_ref: str,    # release tag/name or issue number — human-readable
    artifact_id: str,
    version: int,
    filename: str,
) -> str:
    """Structured, traceable object key so the bucket mirrors the app:

        repos/{owner}/{repo}/{owner_type}/{owner_ref}/{artifact_id}/v{n}/{filename}
    """
    fname = _slug(filename) or "artifact.bin"
    return "/".join([
        "repos", _slug(owner), _slug(repo), _slug(owner_type), _slug(owner_ref),
        str(artifact_id), f"v{int(version)}", fname,
    ])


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

    def size(self, key: str) -> Optional[int]:
        try:
            return self._path(key).stat().st_size
        except FileNotFoundError:
            return None

    # The local driver cannot mint S3 presigned URLs; callers fall back to
    # tokenized API stream routes when these return None.
    def presign_put(self, key: str, content_type: Optional[str] = None, ttl: int = 3600) -> Optional[str]:
        return None

    def presign_get(self, key: str, ttl: int = 300, download_name: Optional[str] = None) -> Optional[str]:
        return None


class _S3Driver:
    """S3-compatible object store (AWS S3, MinIO, R2, …). Imports ``minio`` lazily.

    Config resolves from the S3_* settings, falling back to the legacy MINIO_*
    values so existing deployments keep working.
    """

    def __init__(self, *, endpoint: str, access_key: str, secret_key: str, bucket: str,
                 region: Optional[str] = None, use_ssl: Optional[bool] = None,
                 ensure_bucket: bool = True, use_iam_role: bool = False):
        from minio import Minio  # lazy import — only needed for this driver

        endpoint = (endpoint or "").strip()
        secure = True if use_ssl is None else bool(use_ssl)
        # Accept full URLs (strip scheme, infer TLS); the minio client wants host[:port].
        if endpoint.startswith("https://"):
            endpoint, secure = endpoint[len("https://"):], True
        elif endpoint.startswith("http://"):
            endpoint, secure = endpoint[len("http://"):], False
        endpoint = endpoint.rstrip("/")

        self.bucket = bucket
        if use_iam_role:
            # AWS: credentials from the runtime's IAM role (ECS task role / instance profile) via
            # the standard provider chain — no long-lived access keys in config.
            from minio.credentials import ChainedProvider, EnvAWSProvider, IamAwsProvider
            self.client = Minio(
                endpoint, credentials=ChainedProvider([EnvAWSProvider(), IamAwsProvider()]),
                secure=bool(secure), region=region or None,
            )
        else:
            self.client = Minio(
                endpoint,
                access_key=access_key,
                secret_key=secret_key,
                secure=bool(secure),
                region=region or None,
            )
        # Only auto-create for the central bucket; a workspace's BYO bucket must already
        # exist (their key may lack CreateBucket, and we don't want to probe every request).
        if ensure_bucket and not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    @classmethod
    def from_settings(cls) -> "_S3Driver":
        return cls(
            endpoint=settings.S3_ENDPOINT_URL or settings.MINIO_ENDPOINT or "",
            access_key=settings.S3_ACCESS_KEY_ID or settings.MINIO_ACCESS_KEY,
            secret_key=settings.S3_SECRET_ACCESS_KEY or settings.MINIO_SECRET_KEY,
            bucket=settings.S3_BUCKET or settings.MINIO_BUCKET_NAME,
            region=settings.S3_REGION or None,
            use_ssl=settings.MINIO_USE_SSL if settings.S3_USE_SSL is None else settings.S3_USE_SSL,
            ensure_bucket=True,
            use_iam_role=settings.S3_USE_IAM_ROLE,
        )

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

    def size(self, key: str) -> Optional[int]:
        from minio.error import S3Error

        try:
            return self.client.stat_object(self.bucket, key).size
        except S3Error:
            return None

    def presign_put(self, key: str, content_type: Optional[str] = None, ttl: int = 3600) -> Optional[str]:
        from datetime import timedelta

        return self.client.presigned_put_object(self.bucket, key, expires=timedelta(seconds=ttl))

    def presign_get(self, key: str, ttl: int = 300, download_name: Optional[str] = None) -> Optional[str]:
        from datetime import timedelta

        headers = None
        if download_name:
            headers = {"response-content-disposition": f'attachment; filename="{download_name}"'}
        return self.client.presigned_get_object(
            self.bucket, key, expires=timedelta(seconds=ttl), response_headers=headers
        )


class BlobStore:
    """Driver-agnostic blob facade. The driver is built lazily on first use so
    importing this module never touches the filesystem or network."""

    def __init__(self):
        self._driver = None

    @property
    def driver(self):
        if self._driver is None:
            if settings.STORAGE_DRIVER in ("s3", "minio"):
                self._driver = _S3Driver.from_settings()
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

    def size(self, key: str) -> Optional[int]:
        return self.driver.size(key)

    # ── presigned URLs (None on the local driver → caller uses tokenized routes) ──
    def presign_put(self, key: str, content_type: Optional[str] = None, ttl: Optional[int] = None) -> Optional[str]:
        return self.driver.presign_put(key, content_type, ttl or settings.S3_PRESIGN_UPLOAD_TTL)

    def presign_get(self, key: str, ttl: Optional[int] = None, download_name: Optional[str] = None) -> Optional[str]:
        return self.driver.presign_get(key, ttl or settings.S3_PRESIGN_DOWNLOAD_TTL, download_name)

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


def make_s3_blob_store(*, endpoint: str, access_key: str, secret_key: str, bucket: str,
                       region: Optional[str] = None, use_ssl: Optional[bool] = None,
                       ensure_bucket: bool = False) -> "BlobStore":
    """A BlobStore backed by an explicit S3 config (e.g. a workspace's own bucket).

    Raises if the minio client can't be built. Used for bring-your-own-storage; callers
    pass the DECRYPTED secret. ensure_bucket defaults False (don't auto-create a BYO bucket).
    """
    store = BlobStore()
    store._driver = _S3Driver(
        endpoint=endpoint, access_key=access_key, secret_key=secret_key, bucket=bucket,
        region=region, use_ssl=use_ssl, ensure_bucket=ensure_bucket,
    )
    return store


# Module-level singleton (central storage from settings).
blob_store = BlobStore()
