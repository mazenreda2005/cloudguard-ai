"""Application settings, read from environment variables only."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Secrets use SecretStr so they never appear in logs or reprs."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", env_ignore_empty=True)

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: SecretStr = SecretStr("postgresql+psycopg://cloudguard@localhost:5433/cloudguard")

    # Sessions
    cookie_secure: bool = False
    session_hours: int = Field(default=12, ge=1, le=168)
    require_four_eyes: bool = False
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    # Upload limits
    max_files: int = 200
    max_file_bytes: int = 512 * 1024
    max_total_bytes: int = 5 * 1024 * 1024
    max_zip_ratio: int = 100

    # Scanners
    scan_timeout_seconds: int = 300
    checkov_path: str = "/opt/checkov/bin/checkov"
    kics_path: str = "/opt/kics/kics"
    kics_assets: str = "/opt/kics/assets"
    trivy_path: str = "/usr/local/bin/trivy"

    # LLM
    llm_provider: Literal["mock", "bedrock", "anthropic", "openai_compatible"] = "mock"
    llm_model: str | None = None
    llm_strong_model: str | None = None
    llm_max_output_tokens: int = Field(default=16000, ge=512, le=64000)
    llm_timeout_seconds: int = 300
    llm_daily_token_limit: int = Field(default=2_000_000, ge=0)
    anthropic_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_api_key: SecretStr | None = None

    # AWS
    aws_region: str = "eu-north-1"
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "/data/artifacts"
    s3_bucket: str | None = None
    # Empty keeps the raw/ processed/ results/ layout at the top of the bucket.
    s3_prefix: str = ""
    # "storage" reads the benchmark from raw/datasets/ in the artifact store instead of the image.
    evaluation_dataset: Literal["bundled", "storage"] = "bundled"


@lru_cache
def get_settings() -> Settings:
    return Settings()
