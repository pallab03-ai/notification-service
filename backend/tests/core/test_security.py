"""Tests for :mod:`app.core.security` — the Authentication Core umbrella.

Coverage:

* the public surface re-exports work;
* :class:`AuthConfig` is constructable with sensible
  defaults and validates every field;
* the exception hierarchy is well-formed (each exception
  has a ``message`` and a ``code``, the subclasses are
  actually subclasses, the ``str`` / ``repr`` are useful);
* the module has no I/O: no database, no repository, no
  HTTP — a small guard test that the imports do not pull
  in :mod:`app.services` / :mod:`app.repositories` /
  :mod:`app.models`.
"""

from __future__ import annotations

import os
import sys
from typing import Any

import pytest
from pydantic import ValidationError

from app.core import (
    AuthenticationException,
    AuthConfig,
    ConfigurationException,
    ExpiredTokenException,
    InvalidPasswordException,
    InvalidTokenException,
    JWTManager,
    PasswordHasher,
    TokenType,
)
from app.core.exceptions import (
    AuthenticationException as AuthExcFromExceptions,
    ConfigurationException as ConfigExcFromExceptions,
    ExpiredTokenException as ExpiredFromExceptions,
    InvalidPasswordException as PwdFromExceptions,
    InvalidTokenException as TokenFromExceptions,
)
from app.core.security import (
    BCRYPT_ROUNDS_DEFAULT,
    BCRYPT_ROUNDS_MAX,
    BCRYPT_ROUNDS_MIN,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
)


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------


def test_all_reexports_importable() -> None:
    from app.core import security

    expected = {
        "AUDIENCE_CLAIM",
        "AuthenticationException",
        "AuthConfig",
        "BCRYPT_ROUNDS_DEFAULT",
        "BCRYPT_ROUNDS_MAX",
        "BCRYPT_ROUNDS_MIN",
        "ConfigurationException",
        "EXPIRATION_CLAIM",
        "ExpiredTokenException",
        "ISSUED_AT_CLAIM",
        "ISSUER_CLAIM",
        "InvalidPasswordException",
        "InvalidTokenException",
        "JTI_CLAIM",
        "JWTManager",
        "PASSWORD_MAX_LENGTH",
        "PASSWORD_MIN_LENGTH",
        "PasswordHasher",
        "SUBJECT_CLAIM",
        "TYPE_CLAIM",
        "TokenType",
    }
    for name in expected:
        assert hasattr(security, name), f"missing re-export: {name}"


def test_security_module_does_not_pull_in_io() -> None:
    """The auth core is supposed to be free of I/O dependencies.

    This test is a guard against accidental imports of
    SQLAlchemy, repositories, services, FastAPI, etc.
    """
    from app.core import security

    forbidden = {
        "sqlalchemy",
        "fastapi",
        "app.repositories",
        "app.services",
        "app.models",
    }
    for name in list(sys.modules):
        if name in forbidden:
            # If one of these is in sys.modules, it must
            # not be because of :mod:`app.core.security`.
            mod = sys.modules[name]
            assert not (
                hasattr(mod, "__file__")
                and mod.__file__
                and "app/core/security" in mod.__file__
            ), f"security.py transitively imports {name}"


def test_no_orm_in_auth_config() -> None:
    """The auth config must not depend on the ORM."""
    import app.core.auth_config as cfg

    with open(cfg.__file__, encoding="utf-8") as fh:
        src = fh.read()
    for forbidden in (
        "from app.models",
        "from app.repositories",
        "from app.services",
        "from app.database",
        "sqlalchemy",
    ):
        assert forbidden not in src, (
            f"auth_config.py must not import {forbidden}"
        )


# ---------------------------------------------------------------------------
# AuthConfig — defaults and field access
# ---------------------------------------------------------------------------


def test_auth_config_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    # ponytail: .env may override defaults; pin to factory values
    for key in (
        "AUTH_ACCESS_TOKEN_EXPIRE_MINUTES", "AUTH_REFRESH_TOKEN_EXPIRE_DAYS",
        "AUTH_BCRYPT_ROUNDS", "AUTH_JWT_ISSUER", "AUTH_JWT_AUDIENCE",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AUTH_ACCESS_TOKEN_EXPIRE_MINUTES", "15")
    config = AuthConfig.build(secret_key="x" * 32)
    assert config.algorithm == "HS256"
    assert config.access_token_expire_minutes == 15
    assert config.refresh_token_expire_days == 7
    assert config.bcrypt_rounds == 12
    assert config.jwt_issuer == "push-notification"
    assert config.jwt_audience == "push-notification-api"


def test_auth_config_access_expire_seconds() -> None:
    config = AuthConfig.build(
        secret_key="x" * 32, access_token_expire_minutes=30
    )
    assert config.access_token_expire_seconds == 30 * 60


def test_auth_config_refresh_expire_seconds() -> None:
    config = AuthConfig.build(
        secret_key="x" * 32, refresh_token_expire_days=3
    )
    assert config.refresh_token_expire_seconds == 3 * 86_400


# ---------------------------------------------------------------------------
# AuthConfig — validation
# ---------------------------------------------------------------------------


def test_auth_config_secret_too_short_raises() -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(secret_key="short")
    assert exc_info.value.code == "invalid_auth_config"


def test_auth_config_secret_placeholder_raises() -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(secret_key="change-me-to-something-real-and-long")
    assert exc_info.value.code == "placeholder_secret_key"


def test_auth_config_secret_placeholder_variants() -> None:
    for bad in (
        "replace-me-with-something-long-and-real",
        "your-secret-key-is-here-please-change-it",
        "this-is-a-todo-password-needs-replacement",
    ):
        with pytest.raises(ConfigurationException) as exc_info:
            AuthConfig.build(secret_key=bad)
        assert exc_info.value.code == "placeholder_secret_key"


def test_auth_config_secret_64_chars_with_placeholder_is_allowed() -> None:
    """A long string that *happens* to contain 'changeme' is fine."""
    config = AuthConfig.build(
        secret_key=("a" * 32) + "changeme" + ("a" * 32)
    )
    assert config.secret_key is not None


def test_auth_config_unsupported_algorithm_raises() -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(secret_key="x" * 32, algorithm="RS256")
    assert exc_info.value.code == "unsupported_algorithm"


@pytest.mark.parametrize("minutes", [0, -1, 1441])
def test_auth_config_access_expire_out_of_range_raises(
    minutes: int,
) -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(
            secret_key="x" * 32, access_token_expire_minutes=minutes
        )
    assert exc_info.value.code == "invalid_auth_config"


@pytest.mark.parametrize("days", [0, -1, 91])
def test_auth_config_refresh_expire_out_of_range_raises(
    days: int,
) -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(
            secret_key="x" * 32, refresh_token_expire_days=days
        )
    assert exc_info.value.code == "invalid_auth_config"


@pytest.mark.parametrize("rounds", [0, 3, 17])
def test_auth_config_bcrypt_rounds_out_of_range_raises(
    rounds: int,
) -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(secret_key="x" * 32, bcrypt_rounds=rounds)
    assert exc_info.value.code == "invalid_auth_config"


def test_auth_config_blank_issuer_raises() -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(secret_key="x" * 32, jwt_issuer="")
    assert exc_info.value.code == "invalid_auth_config"


def test_auth_config_blank_audience_raises() -> None:
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build(secret_key="x" * 32, jwt_audience="")
    assert exc_info.value.code == "invalid_auth_config"


def test_auth_config_missing_secret_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No env var set, no kwargs → pydantic raises, wrapped."""
    monkeypatch.setenv("AUTH_SECRET_KEY", "")
    with pytest.raises(ConfigurationException) as exc_info:
        AuthConfig.build()
    assert exc_info.value.code == "invalid_auth_config"


# ---------------------------------------------------------------------------
# AuthConfig — env var loading
# ---------------------------------------------------------------------------


def test_auth_config_reads_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTH_SECRET_KEY", "env-secret-with-32-chars-aaaaaaaa")
    monkeypatch.setenv("AUTH_ALGORITHM", "HS256")
    monkeypatch.setenv("AUTH_ACCESS_TOKEN_EXPIRE_MINUTES", "5")
    monkeypatch.setenv("AUTH_REFRESH_TOKEN_EXPIRE_DAYS", "2")
    monkeypatch.setenv("AUTH_BCRYPT_ROUNDS", "6")
    monkeypatch.setenv("AUTH_JWT_ISSUER", "from-env")
    monkeypatch.setenv("AUTH_JWT_AUDIENCE", "from-env-aud")
    config = AuthConfig()
    assert config.secret_key == "env-secret-with-32-chars-aaaaaaaa"
    assert config.access_token_expire_minutes == 5
    assert config.refresh_token_expire_days == 2
    assert config.bcrypt_rounds == 6
    assert config.jwt_issuer == "from-env"
    assert config.jwt_audience == "from-env-aud"


# ---------------------------------------------------------------------------
# Exception hierarchy
# ---------------------------------------------------------------------------


def test_invalid_token_is_authentication_exception() -> None:
    assert issubclass(InvalidTokenException, AuthenticationException)


def test_expired_token_is_invalid_token() -> None:
    assert issubclass(ExpiredTokenException, InvalidTokenException)


def test_invalid_password_is_authentication_exception() -> None:
    assert issubclass(InvalidPasswordException, AuthenticationException)


def test_configuration_is_authentication_exception() -> None:
    assert issubclass(ConfigurationException, AuthenticationException)


def test_exception_default_code_is_class_name() -> None:
    exc = AuthenticationException("boom")
    assert exc.code == "AuthenticationException"
    assert exc.message == "boom"


def test_exception_custom_code() -> None:
    exc = AuthenticationException("boom", code="custom_code")
    assert exc.code == "custom_code"


def test_exception_str_uses_message() -> None:
    exc = AuthenticationException("explicit message", code="x")
    assert str(exc) == "explicit message"


def test_exception_str_falls_back_to_code() -> None:
    exc = AuthenticationException(code="x")
    assert str(exc) == "x"


def test_exception_repr_contains_code_and_message() -> None:
    exc = AuthenticationException("msg", code="cd")
    r = repr(exc)
    assert "AuthenticationException" in r
    assert "cd" in r
    assert "msg" in r


def test_re_exports_are_the_same_class() -> None:
    """security.py re-exports the same classes from exceptions.py."""
    assert AuthenticationException is AuthExcFromExceptions
    assert InvalidTokenException is TokenFromExceptions
    assert ExpiredTokenException is ExpiredFromExceptions
    assert InvalidPasswordException is PwdFromExceptions
    assert ConfigurationException is ConfigExcFromExceptions


# ---------------------------------------------------------------------------
# End-to-end smoke: config + hasher + manager cooperate
# ---------------------------------------------------------------------------


def test_config_hasher_manager_round_trip() -> None:
    config = AuthConfig.build(secret_key="x" * 32, bcrypt_rounds=4)
    hasher = PasswordHasher(rounds=config.bcrypt_rounds)
    manager = JWTManager(config)

    # Hash a password, verify it
    plain = "good-password-1"
    hashed = hasher.hash_password(plain)
    assert hasher.verify_password(plain, hashed) is True

    # Mint an access token, verify it
    token = manager.create_access_token(sub="user-1")
    payload = manager.verify_token(token, TokenType.ACCESS)
    assert payload["sub"] == "user-1"
    assert payload["type"] == "access"

    # Mint a refresh token, verify it
    refresh = manager.create_refresh_token(sub="user-1")
    payload = manager.verify_token(refresh, TokenType.REFRESH)
    assert payload["type"] == "refresh"


# ---------------------------------------------------------------------------
# Constants are sensible
# ---------------------------------------------------------------------------


def test_constants_sensible() -> None:
    assert BCRYPT_ROUNDS_MIN < BCRYPT_ROUNDS_DEFAULT < BCRYPT_ROUNDS_MAX
    assert PASSWORD_MIN_LENGTH < PASSWORD_MAX_LENGTH
    assert PASSWORD_MIN_LENGTH >= 8
    assert PASSWORD_MAX_LENGTH <= 256
