"""Tenant middleware — reads X-Tenant-Schema header and sets request.state.

Preserved as-is from old_mono_app/middleware/tenant.py with minor typing.
"""

from __future__ import annotations

import re

from fastapi import HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware

TENANT_HEADER = "X-Tenant-Schema"


class TenantMiddleware(BaseHTTPMiddleware):
    """Starlette middleware that extracts and validates the tenant schema header."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        schema = request.headers.get(TENANT_HEADER)

        if not schema:
            request.state.tenant_schema = None
            return await call_next(request)

        schema = schema.lower()

        # Security: reject anything that isn't a valid SQL identifier
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", schema):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid tenant schema name",
            )

        request.state.tenant_schema = schema
        return await call_next(request)
