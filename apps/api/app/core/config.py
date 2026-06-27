"""Application configuration settings."""

import secrets
from typing import Any, List, Optional, Union
from pydantic import AnyHttpUrl, validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings from environment variables."""

    # API settings
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "Ramanaos"
    VERSION: str = "1.0.0"
    DESCRIPTION: str = "Ramanaos project management system"

    # CORS
    BACKEND_CORS_ORIGINS: List[AnyHttpUrl] = ["http://localhost:3000"]

    @validator("BACKEND_CORS_ORIGINS", pre=True)
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    # Security
    SECRET_KEY: str = secrets.token_urlsafe(32)
    JWT_SECRET: str = secrets.token_urlsafe(32)
    JWT_REFRESH_SECRET: str = secrets.token_urlsafe(32)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8  # 8 days
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 30  # 30 days

    # Google OAuth (Sign in with Google) + multi-tenancy.
    # One tenant = one workspace, keyed by the Google Workspace hosted-domain (hd).
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_OAUTH_REDIRECT_URI: Optional[str] = None   # e.g. https://<api>/api/v1/auth/google/callback
    FRONTEND_BASE_URL: str = "http://localhost:3000"  # where the callback returns the user with a token
    # Consumer providers (no business hd) are rejected; allow-list extra domains if needed.

    # Database
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/gh_projects_clone"

    # File Storage
    STORAGE_DRIVER: str = "local"  # "local" | "s3" | "minio" (s3/minio are equivalent)
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin123"
    MINIO_BUCKET_NAME: str = "gh-projects-files"
    MINIO_USE_SSL: bool = False
    LOCAL_STORAGE_PATH: str = "/tmp/gh-projects-uploads"

    # S3 / S3-compatible object storage (AWS S3, MinIO, Cloudflare R2, Backblaze, …).
    # Used when STORAGE_DRIVER in {"s3", "minio"}. Each value falls back to the legacy
    # MINIO_* setting (resolved in object_store) so existing setups keep working.
    S3_ENDPOINT_URL: Optional[str] = None      # None = AWS S3; set host[:port] for MinIO/R2/etc.
    S3_REGION: str = "us-east-1"
    S3_ACCESS_KEY_ID: Optional[str] = None
    S3_SECRET_ACCESS_KEY: Optional[str] = None
    S3_BUCKET: Optional[str] = None
    S3_USE_SSL: Optional[bool] = None
    S3_PUBLIC_BASE_URL: Optional[str] = None   # optional CDN/public host for shareable links
    S3_PRESIGN_UPLOAD_TTL: int = 3600          # presigned PUT lifetime (seconds)
    S3_PRESIGN_DOWNLOAD_TTL: int = 300         # presigned GET lifetime (seconds)

    # Rate Limiting
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_PER_MINUTE_AUTHENTICATED: int = 1000

    # LLM / spec-extraction agent (c6g.7 / PRD→test_case_spec, plan §9).
    # Extraction no-ops when ANTHROPIC_API_KEY is unset, so the platform runs fine
    # without it; set the key to activate the server-side extraction agent.
    ANTHROPIC_API_KEY: Optional[str] = None
    SPEC_EXTRACTION_MODEL: str = "claude-opus-4-8"  # plan default; sonnet for cost at scale
    SPEC_EXTRACTION_ENABLED: bool = True            # master switch (independent of key presence)

    # Customer-support connectors (Slack / Gmail intake → support tickets).
    # Each is optional; a connector no-ops/401s without its config.
    SLACK_SIGNING_SECRET: Optional[str] = None   # verifies inbound Slack Events API requests
    SLACK_BOT_TOKEN: Optional[str] = None        # xoxb-… ; used to post acks back to the thread
    SLACK_SUPPORT_CHANNELS: Optional[str] = None  # comma-sep channel ids treated as support intake
    GMAIL_PUBSUB_AUDIENCE: Optional[str] = None  # expected aud for Pub/Sub push OIDC token (verify)
    # Rule-based intake classifier (until the LLM classifier is wired). Comma-sep keywords;
    # a message in a support channel, or matching a keyword, or using the trigger, is an issue.
    SUPPORT_ISSUE_KEYWORDS: str = "issue,bug,error,broken,not working,can't,cannot,failed,outage,help"
    SUPPORT_ISSUE_TRIGGER: str = "/issue"        # explicit opt-in trigger token

    # Development
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"
        case_sensitive = True


# Create global settings instance
settings = Settings()