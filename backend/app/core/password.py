

from __future__ import annotations

import bcrypt

from app.core.exceptions import InvalidPasswordException



PASSWORD_MIN_LENGTH: int = 8


PASSWORD_MAX_LENGTH: int = 72


BCRYPT_ROUNDS_MIN: int = 4


BCRYPT_ROUNDS_MAX: int = 16


BCRYPT_ROUNDS_DEFAULT: int = 12


class PasswordHasher:
    """Bcrypt-based password hasher.

    Stateless apart from the work factor. A single instance
    can be reused across requests; the bcrypt library is
    thread-safe.
    """

    def __init__(self, rounds: int = BCRYPT_ROUNDS_DEFAULT) -> None:
        if (
            not isinstance(rounds, int)
            or isinstance(rounds, bool)
            or not BCRYPT_ROUNDS_MIN <= rounds <= BCRYPT_ROUNDS_MAX
        ):
            raise ValueError(
                f"rounds must be an int in [{BCRYPT_ROUNDS_MIN}, "
                f"{BCRYPT_ROUNDS_MAX}], got {rounds!r}"
            )
        self._rounds = rounds

    @property
    def rounds(self) -> int:
        """Return the configured bcrypt work factor."""
        return self._rounds

    def hash_password(self, plain: str) -> str:
        """Hash ``plain`` and return the encoded hash as a string.

        The policy is enforced first; a password that fails
        the policy raises :class:`InvalidPasswordException`.
        """
        self._validate_password(plain)
        salt = bcrypt.gensalt(rounds=self._rounds)
        hashed = bcrypt.hashpw(plain.encode("utf-8"), salt)
        return hashed.decode("utf-8")

    def verify_password(self, plain: str, hashed: str) -> bool:
        """Constant-time verify ``plain`` against ``hashed``.

        Returns ``False`` for any failure (wrong password,
        invalid hash, non-string input). Never raises. This
        shape is deliberate: a malformed stored hash and a
        wrong password must look identical to a caller.
        """
        if not isinstance(plain, str) or not isinstance(hashed, str):
            return False
        if not plain or not hashed:
            return False
        try:
            return bcrypt.checkpw(
                plain.encode("utf-8"), hashed.encode("utf-8")
            )
        except (ValueError, TypeError):
            # Invalid salt / malformed hash. Treat as "no
            # match" — never propagate the error.
            return False

    @staticmethod
    def _validate_password(password: str) -> None:
        """Enforce the password policy. Raises on failure."""
        if not isinstance(password, str):
            raise InvalidPasswordException(
                "password must be a string", code="invalid_password"
            )
        if not password or not password.strip():
            raise InvalidPasswordException(
                "password must not be empty", code="empty_password"
            )
        if len(password) < PASSWORD_MIN_LENGTH:
            raise InvalidPasswordException(
                f"password must be at least {PASSWORD_MIN_LENGTH} characters",
                code="password_too_short",
            )
        if len(password) > PASSWORD_MAX_LENGTH:
            raise InvalidPasswordException(
                f"password must be at most {PASSWORD_MAX_LENGTH} characters",
                code="password_too_long",
            )
