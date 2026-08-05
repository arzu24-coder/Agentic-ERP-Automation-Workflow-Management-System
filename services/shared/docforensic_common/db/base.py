"""Database engine factory, declarative base, and session helpers.

Extracted from old_mono_app/db/session.py — modernised to use
SQLAlchemy 2.0 ``DeclarativeBase`` and accept a *database_url* argument
so each service can point at its own database.

Usage in a service::

    from docforensic_common.db.base import create_engine_and_session, Base

    engine, SessionLocal = create_engine_and_session(settings.database_url)

    # FastAPI dependency
    async def get_session():
        async with SessionLocal() as session:
            await session.execute(text("SET search_path TO public"))
            yield session
"""

from __future__ import annotations

from typing import AsyncGenerator

from fastapi import HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


# ---------------------------------------------------------------------------
# Declarative base — all service models inherit from this
# ---------------------------------------------------------------------------

class Base(DeclarativeBase):
    """Shared declarative base for all services."""
    pass


# ---------------------------------------------------------------------------
# Engine + session factory
# ---------------------------------------------------------------------------

def create_engine_and_session(
    database_url: str,
    *,
    echo: bool = False,
    pool_size: int = 25,
    max_overflow: int = 25,
    pool_pre_ping: bool = True,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Return ``(engine, SessionLocal)`` for the given *database_url*.

    Parameters match the monolith's ``create_async_engine`` call so each
    service can simply pass ``settings.database_url``.
    """
    engine = create_async_engine(
        database_url,
        echo=echo,
        future=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=pool_pre_ping,
    )
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    return engine, session_factory


# ---------------------------------------------------------------------------
# Public-schema session dependency (per-service helper)
# ---------------------------------------------------------------------------

def get_session_dependency(session_factory: async_sessionmaker[AsyncSession]):
    """Return a FastAPI dependency that yields an ``AsyncSession``.

    The session's ``search_path`` is set to ``public`` (the default schema).

    Usage::

        engine, SessionLocal = create_engine_and_session(settings.database_url)
        get_session = get_session_dependency(SessionLocal)

        @router.get("/items")
        async def list_items(db: AsyncSession = Depends(get_session)):
            ...
    """

    async def _get_session() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            try:
                await session.execute(text("SET search_path TO public"))
                yield session
            finally:
                try:
                    await session.execute(text("SET search_path TO public"))
                except Exception:
                    pass

    return _get_session


# ---------------------------------------------------------------------------
# Tenant-aware session dependency
# ---------------------------------------------------------------------------

def get_tenant_db_dependency(session_factory: async_sessionmaker[AsyncSession]):
    """Return a FastAPI dependency that switches to the tenant schema.

    Reads ``request.state.tenant_schema`` (set by ``TenantMiddleware``),
    validates the schema exists in ``information_schema``, and sets
    ``search_path`` accordingly.

    Usage::

        get_session = get_session_dependency(SessionLocal)
        get_tenant_db = get_tenant_db_dependency(SessionLocal)

        @router.get("/tenant-items")
        async def list_tenant_items(
            request: Request,
            db: AsyncSession = Depends(get_tenant_db),
        ):
            ...
    """

    async def _get_tenant_db(
        request: Request,
    ) -> AsyncGenerator[AsyncSession, None]:
        tenant_schema: str | None = getattr(request.state, "tenant_schema", None)

        if not tenant_schema:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tenant schema not provided",
            )
        print(f"Switching to tenant schema: {tenant_schema}")

        async with session_factory() as db:
            # Validate tenant schema exists
            result = await db.execute(
                text(
                    "SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema"
                ),
                {"schema": tenant_schema},
            )
            if not result.scalar():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"Tenant schema '{tenant_schema}' does not exist. "
                        "Check the X-Tenant-Schema value (case-sensitive) "
                        "or call GET /auth/tenants for the list."
                    ),
                )

            # Switch search_path (safe — validated by TenantMiddleware regex)
            await db.execute(text(f'SET search_path TO "{tenant_schema}"'))

            try:
                yield db
            finally:
                try:
                    await db.execute(text("SET search_path TO public"))
                except Exception:
                    pass

    return _get_tenant_db
