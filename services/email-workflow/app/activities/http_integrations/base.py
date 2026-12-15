"""Shared input/output types for HTTP integrations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class IntegrationRequest:
    """Everything the HTTP activity has already prepared (auth headers included)."""

    url: str
    headers: dict[str, str]
    params: dict[str, str]
    timeout_seconds: float
    verify_ssl: bool
    follow_redirects: bool
    # Removes secrets (tokens, passwords) from error text before it is returned or logged.
    sanitize: Callable[[str], str] = lambda msg: msg


@dataclass
class IntegrationResult:
    """Outcome of an integration; http_request.py turns it into the standard HTTP result."""

    success: bool
    url: str
    data: Any = None
    error: str | None = None
    status_code: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
