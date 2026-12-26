"""Password hashing, access tokens and run poll tokens. Pure functions: no database, no HTTP."""

import base64
import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Literal

import bcrypt
import jwt
from pydantic import SecretStr

TokenKind = Literal["tenant", "platform"]

_JWT_ALGORITHM = "HS256"
# bcrypt only reads the first 72 bytes; bcrypt 5 raises instead of silently truncating.
_BCRYPT_MAX_BYTES = 72


class InvalidTokenError(Exception):
    """The token is missing a claim, expired, tampered with or otherwise unusable."""


@dataclass(frozen=True)
class TokenClaims:
    subject: uuid.UUID
    kind: TokenKind
    tenant_id: uuid.UUID | None


def hash_password(password: str, *, rounds: int = 12) -> str:
    encoded = password.encode()
    if len(encoded) > _BCRYPT_MAX_BYTES:
        raise ValueError(f"password must be at most {_BCRYPT_MAX_BYTES} bytes")
    return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    encoded = password.encode()
    if len(encoded) > _BCRYPT_MAX_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode())
    except ValueError:  # malformed stored hash
        return False


@lru_cache
def _dummy_hash() -> str:
    return hash_password("timing-equaliser")


def burn_password_check(password: str) -> None:
    """Spend the same time as a real check, so an unknown email is not faster to reject."""
    verify_password(password, _dummy_hash())


def poll_token(secret: SecretStr, run_id: uuid.UUID) -> str:
    """base64url(HMAC-SHA256(secret, run_id)) without padding: re-derivable, never stored."""
    digest = hmac.new(
        secret.get_secret_value().encode(), str(run_id).encode(), hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def verify_poll_token(secret: SecretStr, run_id: uuid.UUID, token: str) -> bool:
    return hmac.compare_digest(poll_token(secret, run_id), token)


def create_access_token(
    claims: TokenClaims, secret: SecretStr, lifetime: timedelta, *, now: datetime | None = None
) -> str:
    issued_at = now or datetime.now(UTC)
    payload: dict[str, object] = {
        "sub": str(claims.subject),
        "typ": claims.kind,
        "iat": issued_at,
        "exp": issued_at + lifetime,
    }
    if claims.tenant_id is not None:
        payload["tid"] = str(claims.tenant_id)
    return jwt.encode(payload, secret.get_secret_value(), algorithm=_JWT_ALGORITHM)


def decode_access_token(token: str, secret: SecretStr) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            secret.get_secret_value(),
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "typ", "iat", "exp"]},
        )
        kind = payload["typ"]
        subject = uuid.UUID(payload["sub"])
        tenant_id = uuid.UUID(payload["tid"]) if "tid" in payload else None
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise InvalidTokenError(type(exc).__name__) from exc
    if kind not in ("tenant", "platform"):
        raise InvalidTokenError("unknown token type")
    if (kind == "tenant") != (tenant_id is not None):
        raise InvalidTokenError("tenant claim does not match token type")
    return TokenClaims(subject=subject, kind=kind, tenant_id=tenant_id)
