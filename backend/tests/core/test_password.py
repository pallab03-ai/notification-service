"""Tests for :mod:`app.core.password` — :class:`PasswordHasher`.

Coverage:

* hash happy path (default and custom rounds);
* password policy (empty, whitespace, too short, too long,
  non-string);
* verify happy path (correct password);
* verify failure (wrong password, invalid hash, non-string
  inputs);
* constant-time safety (the algorithm is constant-time;
  we don't measure that here but we do verify the result
  is a bool);
* configuration (rounds bounds, integer-only).
"""

from __future__ import annotations

import pytest

from app.core.password import (
    BCRYPT_ROUNDS_DEFAULT,
    BCRYPT_ROUNDS_MAX,
    BCRYPT_ROUNDS_MIN,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    PasswordHasher,
)
from app.core.exceptions import InvalidPasswordException


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_default_rounds() -> None:
    ph = PasswordHasher()
    assert ph.rounds == BCRYPT_ROUNDS_DEFAULT


def test_custom_rounds() -> None:
    ph = PasswordHasher(rounds=8)
    assert ph.rounds == 8


@pytest.mark.parametrize("rounds", [0, 1, 3, 17, 100])
def test_rounds_out_of_range_raises(rounds: int) -> None:
    with pytest.raises(ValueError, match="rounds"):
        PasswordHasher(rounds=rounds)


def test_rounds_must_be_int() -> None:
    with pytest.raises(ValueError, match="rounds"):
        PasswordHasher(rounds="12")  # type: ignore[arg-type]


def test_rounds_rejects_bool() -> None:
    with pytest.raises(ValueError, match="rounds"):
        PasswordHasher(rounds=True)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# hash_password — happy path
# ---------------------------------------------------------------------------


def test_hash_password_returns_bcrypt_string() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    hashed = ph.hash_password("good-password-1")
    assert isinstance(hashed, str)
    assert hashed.startswith(f"$2b${BCRYPT_ROUNDS_MIN:02d}$") or \
           hashed.startswith(f"$2a${BCRYPT_ROUNDS_MIN:02d}$")


def test_hash_password_each_call_returns_distinct_hash() -> None:
    """Bcrypt salts every call; the same password must yield different hashes."""
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    a = ph.hash_password("good-password-1")
    b = ph.hash_password("good-password-1")
    assert a != b


def test_hash_password_min_length() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    ph.hash_password("a" * PASSWORD_MIN_LENGTH)


def test_hash_password_max_length() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    ph.hash_password("a" * PASSWORD_MAX_LENGTH)


# ---------------------------------------------------------------------------
# hash_password — policy
# ---------------------------------------------------------------------------


def test_hash_password_empty_raises() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    with pytest.raises(InvalidPasswordException) as exc_info:
        ph.hash_password("")
    assert exc_info.value.code == "empty_password"


def test_hash_password_whitespace_only_raises() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    with pytest.raises(InvalidPasswordException) as exc_info:
        ph.hash_password("        ")
    assert exc_info.value.code == "empty_password"


def test_hash_password_too_short_raises() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    with pytest.raises(InvalidPasswordException) as exc_info:
        ph.hash_password("a" * (PASSWORD_MIN_LENGTH - 1))
    assert exc_info.value.code == "password_too_short"


def test_hash_password_too_long_raises() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    with pytest.raises(InvalidPasswordException) as exc_info:
        ph.hash_password("a" * (PASSWORD_MAX_LENGTH + 1))
    assert exc_info.value.code == "password_too_long"


def test_hash_password_non_string_raises() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    with pytest.raises(InvalidPasswordException) as exc_info:
        ph.hash_password(12345)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_password"


def test_hash_password_none_raises() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    with pytest.raises(InvalidPasswordException) as exc_info:
        ph.hash_password(None)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_password"


# ---------------------------------------------------------------------------
# verify_password — happy path
# ---------------------------------------------------------------------------


def test_verify_password_correct_returns_true() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    plain = "good-password-1"
    hashed = ph.hash_password(plain)
    assert ph.verify_password(plain, hashed) is True


def test_verify_password_correct_with_custom_rounds() -> None:
    ph = PasswordHasher(rounds=8)
    plain = "good-password-1"
    hashed = ph.hash_password(plain)
    assert ph.verify_password(plain, hashed) is True


# ---------------------------------------------------------------------------
# verify_password — failure modes (always return False, never raise)
# ---------------------------------------------------------------------------


def test_verify_password_wrong_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    hashed = ph.hash_password("good-password-1")
    assert ph.verify_password("wrong-password-1", hashed) is False


def test_verify_password_invalid_hash_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    assert ph.verify_password("good-password-1", "not-a-bcrypt-hash") is False


def test_verify_password_empty_hash_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    assert ph.verify_password("good-password-1", "") is False


def test_verify_password_empty_plain_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    hashed = ph.hash_password("good-password-1")
    assert ph.verify_password("", hashed) is False


def test_verify_password_non_string_plain_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    hashed = ph.hash_password("good-password-1")
    assert ph.verify_password(123, hashed) is False  # type: ignore[arg-type]


def test_verify_password_non_string_hash_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    assert ph.verify_password("good-password-1", 123) is False  # type: ignore[arg-type]


def test_verify_password_none_inputs_return_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    assert ph.verify_password(None, "x") is False  # type: ignore[arg-type]
    assert ph.verify_password("x", None) is False  # type: ignore[arg-type]


def test_verify_password_malformed_bcrypt_returns_false() -> None:
    ph = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    # Right prefix, wrong payload
    assert ph.verify_password("good-password-1", "$2b$04$tooshort") is False
    # Truncated
    assert ph.verify_password("good-password-1", "$2b$04$abc") is False


# ---------------------------------------------------------------------------
# Cross-instance: one instance can verify another instance's hash
# ---------------------------------------------------------------------------


def test_hashes_are_portable_across_instances() -> None:
    hasher_a = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    hasher_b = PasswordHasher(rounds=BCRYPT_ROUNDS_MIN)
    plain = "good-password-1"
    hashed = hasher_a.hash_password(plain)
    assert hasher_b.verify_password(plain, hashed) is True
