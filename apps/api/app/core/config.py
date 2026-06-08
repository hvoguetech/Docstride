"""Application configuration settings."""

import secrets
from typing import Any, List, Union
from pydantic import AnyHttpUrl, validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings from environment variables."""

    # API settings
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "GitHub Projects Clone"
    VERSION: str = "1.0.0"
    DESCRIPTION: str = "GitHub-like project management system"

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

    # Database
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/gh_projects_clone"

    # File Storage
    STORAGE_DRIVER: str = "local"  # "local" or "minio"
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin123"
    MINIO_BUCKET_NAME: str = "gh-projects-files"
    MINIO_USE_SSL: bool = False
    LOCAL_STORAGE_PATH: str = "/tmp/gh-projects-uploads"

    # Rate Limiting
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_PER_MINUTE_AUTHENTICATED: int = 1000

    # Beads / Dolt
    BEADS_DIR: str = ""  # Path to .beads/embeddeddolt/; auto-detected if empty
    DOLT_HOST: str = "localhost"
    DOLT_PORT: int = 3306
    DOLT_USER: str = "root"
    DOLT_DB: str = "ai_enalbed_git_project_management"

    # Development
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"
        case_sensitive = True


# Create global settings instance
settings = Settings()