"""Tests for :mod:`app.core.jwt` — :class:`JWTManager` and :class:`TokenType`.

Coverage:

* creation: standard claims (``sub``, ``jti``, ``iat``,
  ``exp``, ``type``, ``iss``, ``aud``) are present and
  correct;
* access vs. refresh: lifetimes match the config;
* decoding: valid tokens decode to the original payload;
* validation: expired, wrong-signature, malformed,
  wrong-issuer, wrong-audience tokens all raise the right
  exception with the right code;
* token type: access / refresh are correctly identified;
  mismatches raise with ``code="wrong_token_type"``;
  unknown types raise with ``code="unknown_token_type"``;
* jti uniqueness: two consecutive tokens have distinct
  ``jti`` claims.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from jose import jwt as jose_jwt

from app.core.auth_config import AuthConfig
from app.core.exceptions import (
    ConfigurationException,
    ExpiredTokenException,
    InvalidTokenException,
)
from app.core.jwt import (
    AUDIENCE_CLAIM,
    EXPIRATION_CLAIM,
    ISSUED_AT_CLAIM,
    ISSUER_CLAIM,
    JTI_CLAIM,
    SUBJECT_CLAIM,
    TYPE_CLAIM,
    JWTManager,
    TokenType,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def config() -> AuthConfig:
    return AuthConfig.build(
        secret_key="a" * 32,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        jwt_issuer="test-issuer",
        jwt_audience="test-audience",
        bcrypt_rounds=4,
    )


@pytest.fixture
def manager(config: AuthConfig) -> JWTManager:
    return JWTManager(config)


# ---------------------------------------------------------------------------
# create_access_token / create_refresh_token — claim shape
# ---------------------------------------------------------------------------


def test_create_access_token_has_standard_claims(
    manager: JWTManager,
) -> None:
    token = manager.create_access_token(sub="user-1")
    payload = manager.decode_token(token)
    assert payload[SUBJECT_CLAIM] == "user-1"
    assert payload[TYPE_CLAIM] == "access"
    assert payload[ISSUER_CLAIM] == "test-issuer"
    assert payload[AUDIENCE_CLAIM] == "test-audience"
    assert isinstance(payload[JTI_CLAIM], str)
    assert isinstance(payload[ISSUED_AT_CLAIM], int)
    assert isinstance(payload[EXPIRATION_CLAIM], int)


def test_create_refresh_token_has_standard_claims(
    manager: JWTManager,
) -> None:
    token = manager.create_refresh_token(sub="user-1")
    payload = manager.decode_token(token)
    assert payload[SUBJECT_CLAIM] == "user-1"
    assert payload[TYPE_CLAIM] == "refresh"
    assert payload[ISSUER_CLAIM] == "test-issuer"
    assert payload[AUDIENCE_CLAIM] == "test-audience"


def test_access_token_lifetime_matches_config(
    config: AuthConfig, manager: JWTManager
) -> None:
    before = int(time.time())
    token = manager.create_access_token(sub="user-1")
    after = int(time.time())
    payload = manager.decode_token(token)
    exp = payload[EXPIRATION_CLAIM]
    iat = payload[ISSUED_AT_CLAIM]
    # iat is between the two probes
    assert before <= iat <= after
    # exp == iat + lifetime
    assert exp - iat == config.access_token_expire_seconds


def test_refresh_token_lifetime_matches_config(
    config: AuthConfig, manager: JWTManager
) -> None:
    token = manager.create_refresh_token(sub="user-1")
    payload = manager.decode_token(token)
    exp = payload[EXPIRATION_CLAIM]
    iat = payload[ISSUED_AT_CLAIM]
    assert exp - iat == config.refresh_token_expire_seconds


def test_jti_is_unique_per_call(manager: JWTManager) -> None:
    a = manager.create_access_token(sub="user-1")
    b = manager.create_access_token(sub="user-1")
    pa = manager.decode_token(a)
    pb = manager.decode_token(b)
    assert pa[JTI_CLAIM] != pb[JTI_CLAIM]


def test_iat_is_close_to_now(manager: JWTManager) -> None:
    before = int(time.time())
    token = manager.create_access_token(sub="user-1")
    after = int(time.time())
    iat = manager.decode_token(token)[ISSUED_AT_CLAIM]
    assert before <= iat <= after


def test_exp_is_utc(manager: JWTManager) -> None:
    token = manager.create_access_token(sub="user-1")
    payload = manager.decode_token(token)
    # exp and iat are integers (seconds since epoch). The
    # jose library compares them to ``datetime.utcnow()``;
    # the round-trip through integer timestamps is
    # timezone-agnostic.
    assert isinstance(payload[EXPIRATION_CLAIM], int)


def test_extra_claims_are_merged(manager: JWTManager) -> None:
    token = manager.create_access_token(
        sub="user-1", role="admin", scopes=("read", "write")
    )
    payload = manager.decode_token(token)
    assert payload["role"] == "admin"
    assert payload["scopes"] == ["read", "write"]


def test_extra_claims_cannot_override_iss(
    manager: JWTManager,
) -> None:
    """Standard claims win over extras with the same name.

    A caller passing ``iss=...`` in ``**extra_claims`` must
    not override the configured issuer (the implementation
    drops extras with keys that collide with the standard
    claims). We test against ``iss`` because ``sub`` /
    ``type`` collide with positional/kwarg names and can't
    reach the extras dict via the public API.
    """
    extras = {ISSUER_CLAIM: "evil-issuer"}
    token = manager.create_access_token(sub="user-1", **extras)
    payload = manager.decode_token(token)
    assert payload[ISSUER_CLAIM] == "test-issuer"


def test_extra_claims_cannot_override_aud(
    manager: JWTManager,
) -> None:
    extras = {AUDIENCE_CLAIM: "evil-audience"}
    token = manager.create_access_token(sub="user-1", **extras)
    payload = manager.decode_token(token)
    assert payload[AUDIENCE_CLAIM] == "test-audience"


def test_subject_must_be_non_empty(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.create_access_token(sub="")
    assert exc_info.value.code == "invalid_subject"


def test_subject_must_be_string(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.create_access_token(sub=123)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_subject"


# ---------------------------------------------------------------------------
# decode_token — happy path
# ---------------------------------------------------------------------------


def test_decode_returns_full_payload(manager: JWTManager) -> None:
    token = manager.create_access_token(
        sub="user-42", role="admin"
    )
    payload = manager.decode_token(token)
    assert payload[SUBJECT_CLAIM] == "user-42"
    assert payload["role"] == "admin"


def test_decode_empty_token_raises(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token("")
    assert exc_info.value.code == "empty_token"


def test_decode_non_string_token_raises(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token(123)  # type: ignore[arg-type]
    assert exc_info.value.code == "empty_token"


# ---------------------------------------------------------------------------
# decode_token — failure modes
# ---------------------------------------------------------------------------


def test_decode_malformed_raises(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token("not.a.token")
    assert exc_info.value.code == "invalid_token"


def test_decode_garbage_raises(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token("x" * 100)
    assert exc_info.value.code == "invalid_token"


def test_decode_wrong_signature_raises(manager: JWTManager) -> None:
    """A token signed with a different secret must be rejected."""
    other = AuthConfig.build(
        secret_key="b" * 32,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        jwt_issuer="test-issuer",
        jwt_audience="test-audience",
        bcrypt_rounds=4,
    )
    other_manager = JWTManager(other)
    foreign_token = other_manager.create_access_token(sub="user-1")
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token(foreign_token)
    assert exc_info.value.code == "invalid_token"


def test_decode_wrong_algorithm_raises(
    config: AuthConfig, manager: JWTManager
) -> None:
    """A token signed with HS512 must be rejected (we expect HS256)."""
    now = datetime.now(timezone.utc)
    payload = {
        SUBJECT_CLAIM: "user-1",
        JTI_CLAIM: "abc",
        ISSUED_AT_CLAIM: int(now.timestamp()),
        EXPIRATION_CLAIM: int((now + timedelta(minutes=5)).timestamp()),
        TYPE_CLAIM: "access",
        ISSUER_CLAIM: config.jwt_issuer,
        AUDIENCE_CLAIM: config.jwt_audience,
    }
    hs512_token = jose_jwt.encode(
        payload, config.secret_key, algorithm="HS512"
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token(hs512_token)
    assert exc_info.value.code == "invalid_token"


def test_decode_wrong_issuer_raises(manager: JWTManager) -> None:
    """A token with a different ``iss`` must be rejected."""
    other = AuthConfig.build(
        secret_key="a" * 32,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        jwt_issuer="other-issuer",
        jwt_audience="test-audience",
        bcrypt_rounds=4,
    )
    foreign = JWTManager(other).create_access_token(sub="user-1")
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token(foreign)
    assert exc_info.value.code == "invalid_claims"


def test_decode_wrong_audience_raises(manager: JWTManager) -> None:
    other = AuthConfig.build(
        secret_key="a" * 32,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        jwt_issuer="test-issuer",
        jwt_audience="other-audience",
        bcrypt_rounds=4,
    )
    foreign = JWTManager(other).create_access_token(sub="user-1")
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.decode_token(foreign)
    assert exc_info.value.code == "invalid_claims"


def test_decode_expired_raises_expired_exception(
    manager: JWTManager,
) -> None:
    """Hand-craft an already-expired token (avoids sleeping)."""
    now = datetime.now(timezone.utc) - timedelta(hours=1)
    payload = {
        SUBJECT_CLAIM: "user-1",
        JTI_CLAIM: uuid.uuid4().hex,
        ISSUED_AT_CLAIM: int((now - timedelta(minutes=20)).timestamp()),
        EXPIRATION_CLAIM: int(now.timestamp()),
        TYPE_CLAIM: "access",
        ISSUER_CLAIM: "test-issuer",
        AUDIENCE_CLAIM: "test-audience",
    }
    expired = jose_jwt.encode(
        payload, "a" * 32, algorithm="HS256"
    )
    with pytest.raises(ExpiredTokenException) as exc_info:
        manager.decode_token(expired)
    assert exc_info.value.code == "token_expired"
    # ExpiredTokenException is a subclass of InvalidTokenException
    assert isinstance(exc_info.value, InvalidTokenException)


# ---------------------------------------------------------------------------
# verify_token — token type matching
# ---------------------------------------------------------------------------


def test_verify_access_token_with_access_type(
    manager: JWTManager,
) -> None:
    token = manager.create_access_token(sub="user-1")
    payload = manager.verify_token(token, TokenType.ACCESS)
    assert payload[SUBJECT_CLAIM] == "user-1"


def test_verify_refresh_token_with_refresh_type(
    manager: JWTManager,
) -> None:
    token = manager.create_refresh_token(sub="user-1")
    payload = manager.verify_token(token, TokenType.REFRESH)
    assert payload[SUBJECT_CLAIM] == "user-1"


def test_verify_access_token_with_refresh_type_raises(
    manager: JWTManager,
) -> None:
    token = manager.create_access_token(sub="user-1")
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.verify_token(token, TokenType.REFRESH)
    assert exc_info.value.code == "wrong_token_type"


def test_verify_refresh_token_with_access_type_raises(
    manager: JWTManager,
) -> None:
    token = manager.create_refresh_token(sub="user-1")
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.verify_token(token, TokenType.ACCESS)
    assert exc_info.value.code == "wrong_token_type"


def test_verify_propagates_expired(
    manager: JWTManager,
) -> None:
    now = datetime.now(timezone.utc) - timedelta(hours=1)
    payload = {
        SUBJECT_CLAIM: "user-1",
        JTI_CLAIM: uuid.uuid4().hex,
        ISSUED_AT_CLAIM: int((now - timedelta(minutes=20)).timestamp()),
        EXPIRATION_CLAIM: int(now.timestamp()),
        TYPE_CLAIM: "access",
        ISSUER_CLAIM: "test-issuer",
        AUDIENCE_CLAIM: "test-audience",
    }
    expired = jose_jwt.encode(
        payload, "a" * 32, algorithm="HS256"
    )
    with pytest.raises(ExpiredTokenException):
        manager.verify_token(expired, TokenType.ACCESS)


def test_verify_propagates_invalid(manager: JWTManager) -> None:
    with pytest.raises(InvalidTokenException):
        manager.verify_token("not.a.token", TokenType.ACCESS)


# ---------------------------------------------------------------------------
# get_token_type
# ---------------------------------------------------------------------------


def test_get_token_type_access(manager: JWTManager) -> None:
    token = manager.create_access_token(sub="user-1")
    assert manager.get_token_type(token) is TokenType.ACCESS


def test_get_token_type_refresh(manager: JWTManager) -> None:
    token = manager.create_refresh_token(sub="user-1")
    assert manager.get_token_type(token) is TokenType.REFRESH


def test_get_token_type_unknown_raises(manager: JWTManager) -> None:
    """Hand-craft a token with a non-standard ``type`` claim."""
    now = datetime.now(timezone.utc)
    payload = {
        SUBJECT_CLAIM: "user-1",
        JTI_CLAIM: uuid.uuid4().hex,
        ISSUED_AT_CLAIM: int(now.timestamp()),
        EXPIRATION_CLAIM: int((now + timedelta(minutes=5)).timestamp()),
        TYPE_CLAIM: "service",
        ISSUER_CLAIM: "test-issuer",
        AUDIENCE_CLAIM: "test-audience",
    }
    weird = jose_jwt.encode(payload, "a" * 32, algorithm="HS256")
    with pytest.raises(InvalidTokenException) as exc_info:
        manager.get_token_type(weird)
    assert exc_info.value.code == "unknown_token_type"


def test_get_token_type_invalid_token_raises(
    manager: JWTManager,
) -> None:
    with pytest.raises(InvalidTokenException):
        manager.get_token_type("garbage")


# ---------------------------------------------------------------------------
# TokenType enum
# ---------------------------------------------------------------------------


def test_token_type_values() -> None:
    assert TokenType.ACCESS.value == "access"
    assert TokenType.REFRESH.value == "refresh"


def test_token_type_is_str_subclass() -> None:
    assert isinstance(TokenType.ACCESS, str)
