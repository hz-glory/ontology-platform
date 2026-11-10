from __future__ import annotations

import pytest
from pydantic import ValidationError

from odp_core.settings import Settings


def test_cors_origins_accept_comma_separated_values() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://odp:odp@localhost:5432/odp",
        cors_origins="http://localhost:3000,https://app.example.com",
    )

    assert settings.cors_origins == [
        "http://localhost:3000",
        "https://app.example.com",
    ]


def test_m1_auth_and_email_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.auth_mode == "none"
    assert settings.jwt_access_ttl == 900
    assert settings.jwt_refresh_ttl == 2_592_000
    assert settings.password_min_length == 12
    assert settings.login_rate_limit_attempts == 10
    assert settings.email_backend == "smtp"
    assert settings.email_verification_ttl == 86_400
    assert settings.password_reset_ttl == 3_600
    assert settings.invitation_ttl == 604_800
    assert settings.max_projects_per_tenant == 10


def test_production_rejects_default_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(
            app_env="production",
            jwt_secret="dev-only-change-me",
            _env_file=None,
        )


def test_production_accepts_strong_jwt_secret() -> None:
    settings = Settings(
        app_env="production",
        jwt_secret="x" * 32,
        auth_mode="jwt",
        _env_file=None,
    )

    assert settings.is_production is True


def test_production_rejects_development_auth_mode() -> None:
    with pytest.raises(ValidationError, match="AUTH_MODE"):
        Settings(
            app_env="production",
            auth_mode="dev",
            jwt_secret="x" * 32,
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="AUTH_MODE"):
        Settings(
            app_env="production",
            auth_mode="none",
            jwt_secret="x" * 32,
            _env_file=None,
        )
    settings = Settings(
        app_env="production",
        auth_mode="jwt",
        jwt_secret="x" * 32,
        _env_file=None,
    )
    assert settings.auth_mode == "jwt"


def test_smtp_from_must_be_a_valid_email() -> None:
    with pytest.raises(ValidationError, match="SMTP_FROM"):
        Settings(smtp_from="not-an-email", _env_file=None)
