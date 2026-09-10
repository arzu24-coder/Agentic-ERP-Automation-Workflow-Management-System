"""Symmetric encryption for secrets at rest (Fernet).

Used to encrypt sensitive values — e.g. mailbox app passwords stored on
``EmailConnection`` — before they are written to the database, and to decrypt
them in memory at the moment they are needed.

The key comes from ``ENCRYPTION_KEY`` (see ``BaseAppSettings.encryption_key``).
It must be a url-safe base64-encoded 32-byte key, i.e. the output of
``cryptography.fernet.Fernet.generate_key()``. If it is missing or invalid,
``encrypt``/``decrypt`` raise ``EncryptionKeyError`` rather than silently
storing plaintext.
"""

from __future__ import annotations

import os
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from docforensic_common.config.settings import BaseAppSettings


class EncryptionKeyError(RuntimeError):
    """Raised when ENCRYPTION_KEY is not configured or is not a valid Fernet key."""


class DecryptionError(RuntimeError):
    """Raised when a value cannot be decrypted with the configured key."""


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    try:
        key = getattr(BaseAppSettings(), "encryption_key", None) or os.getenv("ENCRYPTION_KEY")
    except Exception:
        key = os.getenv("ENCRYPTION_KEY")

    if not key:
        raise EncryptionKeyError(
            "ENCRYPTION_KEY is not set. Generate one with "
            "`python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\"` and set it in the environment."
        )
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:
        raise EncryptionKeyError(f"ENCRYPTION_KEY is not a valid Fernet key: {exc}") from exc


def encrypt(plaintext: str) -> str:
    """Encrypt a string and return url-safe base64 ciphertext."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    """Decrypt ciphertext produced by :func:`encrypt`."""
    try:
        return _fernet().decrypt(token.encode() if isinstance(token, str) else token).decode()
    except InvalidToken as exc:
        raise DecryptionError(
            "Could not decrypt value — the ENCRYPTION_KEY may have changed."
        ) from exc
