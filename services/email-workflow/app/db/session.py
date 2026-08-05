"""Database engine, session factory, and ``get_db`` dependency for workflow-service."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncGenerator

from docforensic_common.db.base import create_engine_and_session
from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

# ── Engine + session factory ──────────────────────────────────────────────

engine, SessionLocal = create_engine_and_session(settings.database_url)


# ── Raw session (public schema) ──────────────────────────────────────────


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        try:
            await session.execute(text("SET search_path TO public"))
            yield session
        finally:
            with contextlib.suppress(Exception):
                await session.execute(text("SET search_path TO public"))


# ── Unified ``get_db`` — tenant-aware when header present ────────────────


async def get_db(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AsyncGenerator[AsyncSession, None]:
    """Yield a DB session, switching to the tenant schema when available."""
    tenant_schema: str | None = getattr(request.state, "tenant_schema", None)

    if tenant_schema:
        result = await session.execute(
            text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema"),
            {"schema": tenant_schema},
        )
        if not result.scalar():
            from fastapi import HTTPException, status

            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
        await session.execute(text(f'SET search_path TO "{tenant_schema}"'))

    try:
        yield session
    finally:
        if tenant_schema:
            with contextlib.suppress(Exception):
                await session.execute(text("SET search_path TO public"))
