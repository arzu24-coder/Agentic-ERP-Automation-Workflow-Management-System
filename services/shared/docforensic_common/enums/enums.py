"""Shared enumerations used across services.

Extracted from old_mono_app/db/enums.py — typos fixed:
  - UserStatus.DELETED  was 'delated'  → now 'deleted'
  - DocumentStatus.PROCESSED  was 'proccessed'  → now 'processed'
"""

from __future__ import annotations

from enum import Enum


class UserStatus(Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    PENDING = "pending"
    DELETED = "deleted"  # was 'delated' in monolith

    def __str__(self) -> str:
        return self.value


class TokenStatus(Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"

    def __str__(self) -> str:
        return self.value


class DocumentStatus(Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    DELETED = "deleted"
    PENDING = "pending"
    REJECTED = "rejected"
    APPROVED = "approved"
    PROCESSED = "processed"  # was 'proccessed' in monolith
    CLASSIFIED = "classified"

    def __str__(self) -> str:
        return self.value


class AccountType(Enum):
    BASIC = "basic"
    PREMIUM = "premium"
    ENTERPRISE = "enterprise"
    TRIAL = "trial"
    FREE = "free"

    def __str__(self) -> str:
        return self.value


class UserType(Enum):
    ADMIN = "admin"
    USER = "common"
    CLIENT = "client"
    SUPERUSER = "superuser"

    def __str__(self) -> str:
        return self.value
