"""Masking helpers for secrets shown in API responses / logs."""

from __future__ import annotations


def mask_secret(secret: str) -> str:
    """Mask a secret (e.g. an AWS Access Key ID) for safe display.

    Keeps the first and last few characters and replaces the middle with
    ``****``. Short values are masked more aggressively.
    """
    if not secret:
        return ""
    value = secret.strip()
    if len(value) <= 8:
        return f"{value[:2]}****{value[-2:]}" if len(value) >= 4 else "****"
    return f"{value[:4]}****{value[-4:]}"
