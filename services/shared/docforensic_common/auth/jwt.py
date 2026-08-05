"""JWT token creation, decoding, and password hashing utilities.

Extracted from old_mono_app/utils/utils.py — parameterized to accept
secret_key / algorithm as arguments instead of reading module-level globals.
"""

from __future__ import annotations

import hashlib
import random
import string
from datetime import datetime, timedelta, timezone

import jwt
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Check a plain-text password against a bcrypt hash."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Return a bcrypt hash of *password*."""
    return pwd_context.hash(password)


# ---------------------------------------------------------------------------
# JWT tokens
# ---------------------------------------------------------------------------

def create_access_token(
    data: dict,
    secret_key: str,
    algorithm: str = "HS256",
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived access JWT."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(hours=1))
    to_encode.update({"exp": expire, "token_type": "access"})
    return jwt.encode(to_encode, secret_key, algorithm=algorithm)


def create_refresh_token(
    data: dict,
    secret_key: str,
    algorithm: str = "HS256",
    expires_delta: timedelta | None = None,
) -> str:
    """Create a long-lived refresh JWT."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(days=30))
    to_encode.update({"exp": expire, "token_type": "refresh"})
    return jwt.encode(to_encode, secret_key, algorithm=algorithm)


def decode_token(
    token: str,
    secret_key: str,
    algorithm: str = "HS256",
    expected_token_type: str = "access",
) -> dict:
    """Decode and validate a JWT.

    Raises
    ------
    jwt.ExpiredSignatureError
        If the token has expired.
    jwt.InvalidTokenError
        If the token is malformed or signature is invalid.
    ValueError
        If token_type in the payload does not match *expected_token_type*.
    """
    payload: dict = jwt.decode(token, secret_key, algorithms=[algorithm])
    if payload.get("token_type") != expected_token_type:
        raise ValueError(f"Expected token_type={expected_token_type!r}, got {payload.get('token_type')!r}")
    return payload


def generate_password_reset_token(
    data: dict,
    secret_key: str,
    algorithm: str = "HS256",
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived password-reset JWT (defaults to 15 min)."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire, "token_type": "password_reset"})
    return jwt.encode(to_encode, secret_key, algorithm=algorithm)


# ---------------------------------------------------------------------------
# OTP / token helpers
# ---------------------------------------------------------------------------

def generate_otp() -> int:
    """Return a 6-digit random OTP."""
    return random.randint(100000, 999999)


def token_alphanum(size: int) -> str:
    """Return a random lowercase-alphanumeric string of *size* characters."""
    chars = string.ascii_lowercase + string.digits
    return "".join(random.choice(chars) for _ in range(size))  # noqa: S311


def create_hash(token: str) -> str:
    """MD5-hash *token* with a static salt prefix (legacy compat)."""
    salted = ("ps:" + token).encode("utf-8")
    return hashlib.md5(salted).hexdigest()  # noqa: S324
