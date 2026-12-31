"""Password hashing, JWT issuance/validation and opaque secrets."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

_hasher = PasswordHasher()

TokenType = Literal["user", "device"]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# Pre-computed hash used to equalise timing when a username does not exist.
DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


def new_secret(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def create_token(
    subject: str,
    token_type: TokenType,
    *,
    version: int,
    minutes: int | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[str, datetime, str]:
    settings = get_settings()
    if minutes is None:
        minutes = settings.access_token_minutes if token_type == "user" else settings.device_token_minutes
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=minutes)
    jti = uuid.uuid4().hex
    claims: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "ver": version,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": jti,
        "iss": "android-security-lab",
    }
    if extra:
        claims.update(extra)
    token = jwt.encode(claims, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, exp, jti


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT. Raises jwt.PyJWTError on any failure."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],  # never accept "none" or alg switching
        issuer="android-security-lab",
        options={"require": ["exp", "iat", "sub", "typ", "jti", "ver"]},
    )
