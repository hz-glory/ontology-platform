"""Application settings shared by every ODP process."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import Field, field_validator, model_validator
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

    # Auth modes: ``none`` fails requests closed; ``dev`` is an explicit
    # local-only development owner; ``jwt`` resolves the principal from the
    # bearer access token. Production allows only ``jwt``.
    auth_mode: Literal["none", "dev", "jwt"] = "none"

    database_url: str = "postgresql+psycopg://odp:odp@localhost:5432/odp"
    # Deployment region used by data-residency checks; empty means unspecified
    # and disables enforcement until the operator pins a region.
    data_region: str = ""

    public_web_url: str = "http://localhost:3000"
    public_api_url: str = "http://localhost:8000"
    mcp_public_url: str = "http://localhost:8001/mcp"
    # Development convenience: bind every MCP request to a default project when
    # the client does not send X-Project-Id. Production API keys will carry the
    # project binding instead.
    mcp_default_project_id: str = ""

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Authentication. Production deployments must override the development secret.
    jwt_secret: str = "dev-only-change-me"
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "odp-core"
    jwt_audience: str = "odp-web"
    jwt_access_ttl: int = Field(default=900, gt=0)
    jwt_refresh_ttl: int = Field(default=2_592_000, gt=0)

    password_min_length: int = Field(default=12, ge=8, le=128)
    login_rate_limit_attempts: int = Field(default=10, gt=0)
    login_rate_limit_window_seconds: int = Field(default=60, gt=0)

    # OIDC login (E4-T10): exactly one active provider. An empty issuer
    # disables OIDC endpoints (stable OIDC_NOT_CONFIGURED error).
    oidc_issuer: str = ""  # e.g. https://accounts.google.com
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    # Defaults to ``{public_api_url}/api/v1/auth/oidc/callback`` when empty.
    oidc_redirect_uri: str = ""
    oidc_scopes: str = "openid email profile"
    oidc_http_timeout: float = Field(default=10.0, gt=0, le=60)

    # Transactional email. "smtp" is used by local MailHog and production SMTP;
    # "console" is a development fallback that logs the message instead.
    email_backend: Literal["smtp", "console"] = "smtp"
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, gt=0, le=65535)
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@example.com"
    smtp_from_name: str = "ODP Core"
    smtp_use_tls: bool = False

    email_verification_ttl: int = Field(default=86_400, gt=0)
    password_reset_ttl: int = Field(default=3_600, gt=0)
    invitation_ttl: int = Field(default=604_800, gt=0)

    max_projects_per_tenant: int = Field(default=10, ge=1, le=100)

    # CSV imports. Files are written through the storage adapter; the local
    # adapter is used until the S3/MinIO adapter is wired for a deployed stack.
    import_storage_dir: str = "var/imports"
    attachment_storage_dir: str = "var/attachments"
    attachment_max_bytes: int = 20 * 1024 * 1024
    import_max_bytes: int = Field(default=100 * 1024 * 1024, gt=0)
    import_max_rows: int = Field(default=100_000, gt=0)
    import_page_size: int = Field(default=1000, ge=1, le=10_000)
    import_retention_days: int = Field(default=7, gt=0)

    worker_poll_interval: float = 1.0
    worker_max_attempts: int = 8
    worker_id: str = "worker-local"
    sync_schedule_interval: float = 30.0
    # Approval timeout sweep (§9.57): pending approvals whose declared timeout
    # window elapsed are auto-cancelled with a system audit event.
    approval_sweep_interval: float = 30.0
    # P1-1b: pre-timeout SLA notices. Fractions of the current stage timeout.
    approval_reminder_ratio: float = Field(default=0.7, ge=0.1, le=1.0)
    approval_escalation_ratio: float = Field(default=0.9, ge=0.1, le=1.0)

    # Rate limiting and lightweight process metrics (P1-8)
    api_rate_limit_per_minute: int = Field(default=600, gt=0)
    mcp_rate_limit_per_minute: int = Field(default=60, gt=0)
    action_rate_limit_per_minute: int = Field(default=10, gt=0)
    import_rate_limit_per_hour: int = Field(default=5, gt=0)

    # Outbox delivery. Each event may override maxAttempts/backoff through its
    # side-effect contract; these values are the fallback used by the worker.
    outbox_max_attempts: int = Field(default=8, ge=1, le=100)
    outbox_retry_base_seconds: float = Field(default=2.0, gt=0, le=300)
    outbox_batch_size: int = Field(default=200, ge=1, le=1000)
    outbox_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    outbox_signing_secret: str = ""

    # Query Type runtime. The statement timeout is enforced by PostgreSQL.
    query_default_limit: int = Field(default=200, ge=1, le=1000)
    query_max_limit: int = Field(default=1000, ge=1, le=10_000)
    query_timeout_ms: int = Field(default=5000, ge=1, le=60_000)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("smtp_from")
    @classmethod
    def validate_smtp_from(cls, value: str) -> str:
        try:
            validate_email(value, check_deliverability=False)
        except EmailNotValidError as exc:
            raise ValueError("SMTP_FROM must be a valid email address") from exc
        return value

    @model_validator(mode="after")
    def validate_production_secrets(self) -> Settings:
        if self.is_production and (
            self.jwt_secret == "dev-only-change-me" or len(self.jwt_secret) < 32
        ):
            raise ValueError(
                "JWT_SECRET must be at least 32 characters and must not use the development default in production"
            )
        if self.is_production and self.auth_mode != "jwt":
            raise ValueError("AUTH_MODE must be 'jwt' in production (only 'none'/'dev' are local)")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
