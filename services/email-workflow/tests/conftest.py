"""Shared test fixtures for workflow-service.

Uses aiosqlite as an in-memory SQLite back-end so tests don't need a
running PostgreSQL instance.  The ``get_db`` dependency is overridden to
inject the test session.
"""

from __future__ import annotations

import datetime
from collections.abc import AsyncGenerator

import jwt
import pytest
from docforensic_common.db.base import Base
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Re-import models so they are registered on Base.metadata
import app.models  # noqa: F401

# ── Constants ─────────────────────────────────────────────────────────────

TEST_SECRET = "test-secret-key-storage-service"
TEST_ALGORITHM = "HS256"
TEST_USER_EMAIL = "storageuser@test.com"
SQLITE_URL = "sqlite+aiosqlite:///:memory:"


# ── Database fixtures ─────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
async def _engine():
    """Create a session-scoped aiosqlite engine and tables."""
    engine = create_async_engine(SQLITE_URL, echo=False)

    # SQLite doesn't support SET search_path; disable schema switching
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()


@pytest.fixture()
async def db_session(_engine) -> AsyncGenerator[AsyncSession, None]:
    """Yield a per-test transactional session that rolls back after the test."""
    session_factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
        # Rollback any uncommitted changes
        await session.rollback()


@pytest.fixture()
async def clean_tables(_engine):
    """Truncate all tables before each test for isolation."""
    async with _engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())


# ── App / client fixtures ─────────────────────────────────────────────────


@pytest.fixture()
def test_app(_engine, clean_tables):
    """Return the FastAPI app with overridden DB dependency and JWT settings."""
    from app.db.session import get_db, get_session
    from app.main import app

    session_factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)

    async def _override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = _override_get_db
    app.dependency_overrides[get_db] = _override_get_db

    # JWT settings
    app.state.jwt_secret_key = TEST_SECRET
    app.state.jwt_algorithm = TEST_ALGORITHM

    yield app

    app.dependency_overrides.clear()


@pytest.fixture()
async def client(test_app):
    """Async HTTP test client."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    """Return Authorization headers with a valid test JWT."""
    payload = {
        "sub": TEST_USER_EMAIL,
        "email": TEST_USER_EMAIL,
        "token_type": "access",
        "exp": datetime.datetime.now(tz=datetime.UTC) + datetime.timedelta(hours=1),
    }
    token = jwt.encode(payload, TEST_SECRET, algorithm=TEST_ALGORITHM)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def other_user_headers() -> dict[str, str]:
    """Headers for a different user — useful for isolation tests."""
    payload = {
        "sub": "other@test.com",
        "email": "other@test.com",
        "token_type": "access",
        "exp": datetime.datetime.now(tz=datetime.UTC) + datetime.timedelta(hours=1),
    }
    token = jwt.encode(payload, TEST_SECRET, algorithm=TEST_ALGORITHM)
    return {"Authorization": f"Bearer {token}"}
