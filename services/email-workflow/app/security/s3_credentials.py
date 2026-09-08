"""S3 credential encryption, decryption and masking utilities."""

from __future__ import annotations

import base64
import hashlib
import os
from cryptography.fernet import Fernet


def _resolve_fernet_key() -> bytes:
    """Resolve a valid 32-byte urlsafe base64-encoded Fernet key."""
    raw_key = os.environ.get("S3_CREDENTIAL_ENCRYPTION_KEY") or os.environ.get(
        "EMAIL_CREDENTIAL_ENCRYPTION_KEY"
    )
    if raw_key:
        try:
            cleaned = raw_key.strip().encode()
            # Validate key can be used by Fernet
            Fernet(cleaned)
            return cleaned
        except Exception:
            # Fallback to deriving valid Fernet key
            digest = hashlib.sha256(raw_key.encode()).digest()
            return base64.urlsafe_b64encode(digest)

    # Fallback to general secret key or default
    fallback = os.environ.get("SECRET_KEY", "default-insecure-s3-credential-key-32b")
    digest = hashlib.sha256(fallback.encode()).digest()
    return base64.urlsafe_b64encode(digest)


def get_s3_cipher() -> Fernet:
    """Return configured Fernet cipher for S3 credentials."""
    return Fernet(_resolve_fernet_key())


def encrypt_s3_secret(secret: str) -> str:
    """Encrypt plain-text AWS secret or access key."""
    if not secret:
        return ""
    return get_s3_cipher().encrypt(secret.strip().encode()).decode()


def decrypt_s3_secret(encrypted_secret: str) -> str:
    """Decrypt encrypted AWS secret or access key."""
    if not encrypted_secret:
        return ""
    return get_s3_cipher().decrypt(encrypted_secret.encode()).decode()


def mask_access_key_id(access_key_id: str) -> str:
    """Mask AWS Access Key ID for safe display in UI/API responses."""
    if not access_key_id:
        return ""
    key = access_key_id.strip()
    if len(key) <= 8:
        return f"{key[:2]}****{key[-2:]}" if len(key) >= 4 else "****"
    return f"{key[:4]}****{key[-4:]}"
