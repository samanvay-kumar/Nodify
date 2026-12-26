import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

from app.core.security import (
    InvalidTokenError,
    TokenClaims,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

SECRET = SecretStr("s" * 32)
USER_ID = uuid.uuid4()
TENANT_ID = uuid.uuid4()


def test_password_round_trip() -> None:
    password_hash = hash_password("correct horse", rounds=4)

    assert verify_password("correct horse", password_hash)
    assert not verify_password("wrong horse", password_hash)


def test_password_over_72_bytes_is_rejected_not_truncated() -> None:
    long_password = "é" * 37  # 74 bytes in UTF-8

    with pytest.raises(ValueError, match="72 bytes"):
        hash_password(long_password, rounds=4)
    assert verify_password(long_password, hash_password("x", rounds=4)) is False


def test_malformed_stored_hash_does_not_verify() -> None:
    assert verify_password("anything", "not-a-bcrypt-hash") is False


@pytest.mark.parametrize(
    "claims",
    [TokenClaims(USER_ID, "tenant", TENANT_ID), TokenClaims(USER_ID, "platform", None)],
)
def test_token_round_trip(claims: TokenClaims) -> None:
    token = create_access_token(claims, SECRET, timedelta(minutes=5))

    assert decode_access_token(token, SECRET) == claims


def test_expired_token_is_rejected() -> None:
    issued = datetime.now(UTC) - timedelta(hours=2)
    token = create_access_token(
        TokenClaims(USER_ID, "tenant", TENANT_ID), SECRET, timedelta(hours=1), now=issued
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, SECRET)


def test_token_signed_with_another_secret_is_rejected() -> None:
    token = create_access_token(
        TokenClaims(USER_ID, "tenant", TENANT_ID), SecretStr("o" * 32), timedelta(minutes=5)
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, SECRET)


def _raw_token(payload: dict[str, object], algorithm: str = "HS256") -> str:
    key = None if algorithm == "none" else SECRET.get_secret_value()
    now = datetime.now(UTC)
    return jwt.encode(
        {"iat": now, "exp": now + timedelta(minutes=5), **payload}, key, algorithm=algorithm
    )


@pytest.mark.parametrize(
    ("payload", "algorithm"),
    [
        ({"sub": str(USER_ID), "typ": "tenant", "tid": str(TENANT_ID)}, "none"),
        ({"sub": str(USER_ID), "tid": str(TENANT_ID)}, "HS256"),
        ({"sub": str(USER_ID), "typ": "tenant"}, "HS256"),
        ({"sub": str(USER_ID), "typ": "platform", "tid": str(TENANT_ID)}, "HS256"),
        ({"sub": str(USER_ID), "typ": "superuser"}, "HS256"),
        ({"sub": "not-a-uuid", "typ": "platform"}, "HS256"),
    ],
    ids=[
        "alg-none",
        "missing-typ",
        "tenant-without-tid",
        "platform-with-tid",
        "unknown-typ",
        "bad-subject",
    ],
)
def test_malformed_tokens_are_rejected(payload: dict[str, object], algorithm: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(_raw_token(payload, algorithm), SECRET)
