

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from jose import jwt
from jose.exceptions import (
    ExpiredSignatureError,
    JWTClaimsError,
    JWTError,
)

from app.core.auth_config import AuthConfig
from app.core.exceptions import (
    ExpiredTokenException,
    InvalidTokenException,
)



TYPE_CLAIM: str = "type"

SUBJECT_CLAIM: str = "sub"


JTI_CLAIM: str = "jti"


ISSUED_AT_CLAIM: str = "iat"


EXPIRATION_CLAIM: str = "exp"


ISSUER_CLAIM: str = "iss"


AUDIENCE_CLAIM: str = "aud"


class TokenType(str, enum.Enum):
    """The two token types the auth subsystem issues.

    A string-valued enum so the ``type`` claim serialises
    as a plain string in the token body.
    """

    ACCESS = "access"
    REFRESH = "refresh"


class JWTManager:
    """JWT creation, decoding, and verification.

    Built from an :class:`AuthConfig`; the manager is
    stateless apart from the config and is safe to share
    across requests and threads.
    """

    def __init__(self, config: AuthConfig) -> None:
        self._config = config



    def create_access_token(
        self, sub: str, **extra_claims: Any
    ) -> str:
        """Create an access token with the given subject.

        ``extra_claims`` are merged into the payload after
        the standard claims, so a caller's ``sub`` /
        ``type`` / ``exp`` / ``iat`` / ``jti`` cannot
        override the values this method sets.
        """
        return self._create_token(
            sub=sub,
            token_type=TokenType.ACCESS,
            expires_in_seconds=self._config.access_token_expire_seconds,
            **extra_claims,
        )

    def create_refresh_token(
        self, sub: str, **extra_claims: Any
    ) -> str:
        """Create a refresh token with the given subject."""
        return self._create_token(
            sub=sub,
            token_type=TokenType.REFRESH,
            expires_in_seconds=self._config.refresh_token_expire_seconds,
            **extra_claims,
        )

    def _create_token(
        self,
        *,
        sub: str,
        token_type: TokenType,
        expires_in_seconds: int,
        **extra_claims: Any,
    ) -> str:
        if not isinstance(sub, str) or not sub:
            raise InvalidTokenException(
                "subject must be a non-empty string",
                code="invalid_subject",
            )
        now = datetime.now(timezone.utc)
        exp = now + timedelta(seconds=expires_in_seconds)
        payload: dict[str, Any] = {
            SUBJECT_CLAIM: sub,
            JTI_CLAIM: uuid.uuid4().hex,
            ISSUED_AT_CLAIM: int(now.timestamp()),
            EXPIRATION_CLAIM: int(exp.timestamp()),
            TYPE_CLAIM: token_type.value,
            ISSUER_CLAIM: self._config.jwt_issuer,
            AUDIENCE_CLAIM: self._config.jwt_audience,
        }

        for key, value in extra_claims.items():
            if key in payload:
                continue
            payload[key] = value
        return jwt.encode(
            payload,
            self._config.secret_key,
            algorithm=self._config.algorithm,
        )



    def decode_token(self, token: str) -> dict[str, Any]:
        """Decode and validate ``token``; return the claims dict.

        Raises
        ------
        ExpiredTokenException
            If the token's ``exp`` claim is in the past.
        InvalidTokenException
            For any other failure: bad signature, malformed
            body, wrong ``iss`` / ``aud`` / ``alg``, etc.
        """
        if not isinstance(token, str) or not token:
            raise InvalidTokenException(
                "token must be a non-empty string",
                code="empty_token",
            )
        try:
            return jwt.decode(
                token,
                self._config.secret_key,
                algorithms=[self._config.algorithm],
                issuer=self._config.jwt_issuer,
                audience=self._config.jwt_audience,
                options={
                    "verify_aud": True,
                    "verify_iss": True,
                    "verify_exp": True,
                    "verify_iat": True,
                },
            )
        except ExpiredSignatureError as exc:
            raise ExpiredTokenException(
                "token has expired", code="token_expired"
            ) from exc
        except JWTClaimsError as exc:
           
            raise InvalidTokenException(
                f"token claims are invalid: {exc}",
                code="invalid_claims",
            ) from exc
        except JWTError as exc:

            raise InvalidTokenException(
                f"token is invalid: {exc}",
                code="invalid_token",
            ) from exc

    def verify_token(
        self, token: str, expected_type: TokenType
    ) -> dict[str, Any]:
        
        payload = self.decode_token(token)
        actual_type = payload.get(TYPE_CLAIM)
        if actual_type != expected_type.value:
            raise InvalidTokenException(
                f"expected token type {expected_type.value!r}, "
                f"got {actual_type!r}",
                code="wrong_token_type",
            )
        return payload

    def get_token_type(self, token: str) -> TokenType:
        
        payload = self.decode_token(token)
        type_str = payload.get(TYPE_CLAIM)
        if type_str not in (
            TokenType.ACCESS.value,
            TokenType.REFRESH.value,
        ):
            raise InvalidTokenException(
                f"unknown token type: {type_str!r}",
                code="unknown_token_type",
            )
        return TokenType(type_str)
