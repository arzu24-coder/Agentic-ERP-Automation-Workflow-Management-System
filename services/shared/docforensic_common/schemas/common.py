"""Shared Pydantic response schemas used across all services.

Extracted from old_mono_app/db/schemas.py — only the common/generic
schemas that multiple services need. Service-specific schemas stay local.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ErrorMessage(BaseModel):
    """Standard error response body."""

    model_config = ConfigDict(from_attributes=True)

    detail: str
    message: str | None = None


class SuccessMessage(BaseModel):
    """Generic success response body."""

    model_config = ConfigDict(from_attributes=True)

    detail: str
    message: str | None = None
    data: Any = None


class BaseOutput(BaseModel):
    """Wrapper used by many endpoints for uniform responses."""

    model_config = ConfigDict(from_attributes=True)

    status: str = "success"
    message: str | None = None
    data: Any = None


class UnauthorizedOutput(BaseModel):
    """401 response body."""

    model_config = ConfigDict(from_attributes=True)

    detail: str = "Unauthorized"


class PaginatedResponse(BaseModel):
    """Pagination wrapper."""

    model_config = ConfigDict(from_attributes=True)

    items: list[Any] = []
    total: int = 0
    page: int = 1
    page_size: int = 20
    pages: int = 0


class HealthResponse(BaseModel):
    """Health-check response."""

    status: str = "ok"
    service: str = ""
    version: str = ""
