"""Application settings shared by every ODP process."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-backed settings.

    Every process reads the same settings object. Service-specific values can be
    supplied with environment variables at process start.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "production"] = "development"
    service_name: str = "odp-api"
    version: str = "0.1.0"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://odp:odp@localhost:5432/odp"

    public_web_url: str = "http://localhost:3000"
    public_api_url: str = "http://localhost:8000"
    mcp_public_url: str = "http://localhost:8001/mcp"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    worker_poll_interval: float = 1.0
    worker_max_attempts: int = 8
    worker_id: str = "worker-local"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
