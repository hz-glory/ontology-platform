from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from odp_core.auth import (
    AuthenticationError,
    AuthorizationError,
    Principal,
    current_principal,
    get_development_principal,
    require_role,
)
from odp_core.enums import ActorType, Role
from odp_core.settings import Settings


def test_development_principal_is_explicit_owner() -> None:
    tenant_id = uuid.uuid4()
    settings = Settings(auth_mode="dev", _env_file=None)

    principal = get_development_principal(settings=settings, tenant_id=tenant_id)

    assert principal.actor_type is ActorType.DEVELOPMENT
    assert principal.tenant_id == tenant_id
    assert principal.roles == frozenset({Role.OWNER})
    assert principal.is_development is True


def test_current_principal_uses_explicit_dev_mode() -> None:
    settings = Settings(auth_mode="dev", _env_file=None)

    principal = current_principal(settings=settings)

    assert principal.is_development is True
    assert principal.roles == frozenset({Role.OWNER})


def test_development_principal_fails_closed_when_disabled() -> None:
    settings = Settings(auth_mode="none", _env_file=None)

    with pytest.raises(AuthenticationError, match="AUTH_MODE=dev") as exc_info:
        get_development_principal(settings=settings)

    assert exc_info.value.code == "AUTH_MODE_DISABLED"


def test_require_role_enforces_membership() -> None:
    principal = Principal(
        subject="builder",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.BUILDER}),
    )

    require_role(principal, {Role.OWNER, Role.BUILDER})

    with pytest.raises(AuthorizationError) as exc_info:
        require_role(principal, {Role.OWNER, Role.ADMIN})

    assert exc_info.value.code == "FORBIDDEN"
    assert set(exc_info.value.required_roles) == {"owner", "admin"}


def test_require_role_rejects_empty_allowed_set() -> None:
    principal = Principal(
        subject="owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )

    with pytest.raises(ValueError, match="at least one"):
        require_role(principal, set())


# -- D9/E4-T11: production settings guardrails -----------------------------------


def test_production_rejects_dev_auth_mode() -> None:
    with pytest.raises(ValidationError, match="AUTH_MODE"):
        Settings(
            app_env="production",
            auth_mode="dev",
            jwt_secret="production-secret-0123456789abcdef",
            _env_file=None,
        )


def test_production_rejects_none_auth_mode() -> None:
    with pytest.raises(ValidationError, match="AUTH_MODE"):
        Settings(
            app_env="production",
            auth_mode="none",
            jwt_secret="production-secret-0123456789abcdef",
            _env_file=None,
        )


def test_production_rejects_development_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(app_env="production", auth_mode="jwt", jwt_secret="dev-only-change-me", _env_file=None)


def test_production_rejects_short_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(app_env="production", auth_mode="jwt", jwt_secret="too-short", _env_file=None)


def test_production_accepts_strong_jwt_config() -> None:
    settings = Settings(
        app_env="production",
        auth_mode="jwt",
        jwt_secret="production-secret-0123456789abcdef",
        _env_file=None,
    )
    assert settings.is_production is True


def test_non_production_allows_development_defaults() -> None:
    settings = Settings(app_env="development", _env_file=None)
    assert settings.is_production is False
    assert settings.auth_mode in ("none", "dev", "jwt")
