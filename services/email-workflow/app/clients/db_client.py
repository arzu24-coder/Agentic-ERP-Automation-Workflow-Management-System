"""Shared client for user-supplied SQL databases (``db_*`` workflow activities).

Everything that touches a *target* database goes through here so the
safety rules live in one place:

* values are always sent as bind parameters (``sqlalchemy.text``),
* every statement runs inside a transaction with a statement timeout,
* SELECTs run in a READ ONLY transaction and are capped at ``max_rows``,
* results are converted to JSON-safe values (Temporal payloads / JSONB),
* the password is never echoed back in error messages.

Engines are cached per ``(connection, database, password, event loop)``
so repeated nodes reuse one small pool instead of reconnecting.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as dt
import decimal
import hashlib
import uuid
from typing import Any

from docforensic_common.security import decrypt
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.config import settings
from app.models.db_connection import DbConnection

DB_TYPE_ALIASES: dict[str, str] = {
    "postgresql": "postgresql",
    "postgres": "postgresql",
    "psql": "postgresql",
    "pg": "postgresql",
}

SUPPORTED_DB_TYPES = {"postgresql"}

DRIVERS: dict[str, str] = {
    "postgresql": "postgresql+asyncpg",
}

DEFAULT_PORTS: dict[str, int] = {
    "postgresql": 5432,
}

SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}

DEFAULT_TIMEOUT_SECONDS = 30
MAX_TIMEOUT_SECONDS = 300
DEFAULT_MAX_ROWS = 1000
MAX_ROWS_LIMIT = 10000

_ENGINE_CACHE: dict[tuple[Any, ...], AsyncEngine] = {}


class DbClientError(Exception):
    """Raised for invalid connection settings or failed database calls."""


# ---------------------------------------------------------------------------
# Connection settings
# ---------------------------------------------------------------------------


def normalize_db_type(value: Any) -> str:
    """Map user input (``postgres``, ``psql`` ...) to a supported db_type."""
    raw = str(value or "postgresql").strip().lower()
    db_type = DB_TYPE_ALIASES.get(raw, raw)
    if db_type not in SUPPORTED_DB_TYPES:
        raise DbClientError(
            f"Unsupported db_type '{value}'. Supported: {sorted(SUPPORTED_DB_TYPES)}"
        )
    return db_type


def default_port(db_type: str) -> int:
    return DEFAULT_PORTS.get(db_type, 5432)


def build_url(conn: DbConnection, database: str | None = None) -> URL:
    """Build the SQLAlchemy URL for *conn*, optionally overriding the database."""
    db_type = normalize_db_type(conn.db_type)
    return URL.create(
        DRIVERS[db_type],
        username=conn.username,
        password=decrypt(conn.password_encrypted),
        host=conn.host,
        port=int(conn.port or default_port(db_type)),
        database=database or conn.database,
    )


def _connect_args(conn: DbConnection) -> dict[str, Any]:
    args: dict[str, Any] = {}
    if conn.ssl_mode:
        ssl_mode = str(conn.ssl_mode).strip().lower()
        if ssl_mode not in SSL_MODES:
            raise DbClientError(
                f"Unsupported ssl_mode '{conn.ssl_mode}'. Supported: {sorted(SSL_MODES)}"
            )
        args["ssl"] = ssl_mode
    return args


def create_engine_for(conn: DbConnection, database: str | None = None) -> AsyncEngine:
    """Create a new (uncached) engine — used to verify unsaved credentials."""
    return create_async_engine(
        build_url(conn, database),
        connect_args=_connect_args(conn),
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def get_engine(conn: DbConnection, database: str | None = None) -> AsyncEngine:
    """Return a cached engine for a saved connection."""
    password_hash = hashlib.sha256(
        (conn.password_encrypted or "").encode()
    ).hexdigest()
    key = (
        conn.id,
        database or conn.database,
        password_hash,
        id(asyncio.get_running_loop()),
    )
    engine = _ENGINE_CACHE.get(key)
    if engine is None:
        engine = create_engine_for(conn, database)
        _ENGINE_CACHE[key] = engine
    return engine


async def dispose_connection(connection_id: int) -> None:
    """Drop cached engines for *connection_id* (e.g. after a password change)."""
    for key in [k for k in _ENGINE_CACHE if k[0] == connection_id]:
        engine = _ENGINE_CACHE.pop(key)
        with contextlib.suppress(Exception):
            await engine.dispose()


def is_platform_database(host: str, port: int, database: str) -> bool:
    """True when the target is the workflow-service's own database.

    Workflows must not read or modify the platform's internal tables
    (connections, executions, ...). This is a best-effort guard; the real
    protection is giving the target connection a least-privilege role.
    """
    platform = make_url(settings.database_url)
    return (
        (host or "").strip().lower() == (platform.host or "").lower()
        and int(port or 5432) == int(platform.port or 5432)
        and (database or "").strip() == (platform.database or "")
    )


# ---------------------------------------------------------------------------
# Execution helpers
# ---------------------------------------------------------------------------


def clamp_timeout(value: Any) -> int:
    try:
        seconds = int(float(value)) if value not in (None, "") else DEFAULT_TIMEOUT_SECONDS
    except (TypeError, ValueError) as exc:
        raise DbClientError(f"'timeout' must be a number of seconds, got {value!r}") from exc
    return max(1, min(seconds, MAX_TIMEOUT_SECONDS))


def clamp_max_rows(value: Any) -> int:
    try:
        rows = int(value) if value not in (None, "") else DEFAULT_MAX_ROWS
    except (TypeError, ValueError) as exc:
        raise DbClientError(f"'max_rows' must be an integer, got {value!r}") from exc
    return max(1, min(rows, MAX_ROWS_LIMIT))


async def _prepare_transaction(
    connection: AsyncConnection,
    *,
    read_only: bool,
    timeout_seconds: int,
) -> None:
    """Apply READ ONLY + statement_timeout to the current transaction."""
    if connection.dialect.name != "postgresql":
        return
    if read_only:
        await connection.execute(text("SET TRANSACTION READ ONLY"))
    # timeout_seconds is a clamped int, safe to format.
    await connection.execute(
        text(f"SET LOCAL statement_timeout = {int(timeout_seconds) * 1000}")
    )


async def verify(engine: AsyncEngine, timeout_seconds: int = 10) -> str | None:
    """Run ``SELECT 1`` (and fetch the server version on PostgreSQL)."""
    async with engine.connect() as connection, connection.begin():
        await _prepare_transaction(
            connection, read_only=True, timeout_seconds=timeout_seconds
        )
        await connection.execute(text("SELECT 1"))
        if connection.dialect.name == "postgresql":
            return (await connection.execute(text("SHOW server_version"))).scalar()
    return None


async def run_select(
    engine: AsyncEngine,
    sql: str,
    params: dict[str, Any],
    *,
    max_rows: int,
    timeout_seconds: int,
) -> dict[str, Any]:
    """Run a read-only query and return up to *max_rows* rows."""
    async with engine.connect() as connection, connection.begin():
        await _prepare_transaction(
            connection, read_only=True, timeout_seconds=timeout_seconds
        )
        result = await connection.execute(text(sql), params)
        columns = list(result.keys())
        fetched = result.fetchmany(max_rows + 1)

    truncated = len(fetched) > max_rows
    rows = [
        {col: to_json_safe(value) for col, value in zip(columns, row, strict=False)}
        for row in fetched[:max_rows]
    ]
    return {
        "rows": rows,
        "row_count": len(rows),
        "columns": columns,
        "truncated": truncated,
        "first_row": rows[0] if rows else None,
    }


async def run_write(
    engine: AsyncEngine,
    statements: list[tuple[Any, dict[str, Any]]],
    *,
    timeout_seconds: int,
    max_returning_rows: int = DEFAULT_MAX_ROWS,
) -> dict[str, Any]:
    """Run one or more write statements in a single transaction.

    *statements* is a list of ``(sql_or_clause, params)``. A failure in any
    statement rolls back the whole transaction.
    """
    rows_affected = 0
    returning: list[dict[str, Any]] = []

    async with engine.connect() as connection, connection.begin():
        await _prepare_transaction(
            connection, read_only=False, timeout_seconds=timeout_seconds
        )
        for statement, params in statements:
            clause = text(statement) if isinstance(statement, str) else statement
            result = await connection.execute(clause, params)
            if result.returns_rows:
                columns = list(result.keys())
                for row in result.fetchmany(max_returning_rows - len(returning)):
                    returning.append(
                        {c: to_json_safe(v) for c, v in zip(columns, row, strict=False)}
                    )
            if result.rowcount is not None and result.rowcount >= 0:
                rows_affected += result.rowcount

    return {
        "rows_affected": rows_affected,
        "returning": returning,
    }


# ---------------------------------------------------------------------------
# Serialization / error helpers
# ---------------------------------------------------------------------------


def to_json_safe(value: Any) -> Any:
    """Convert DB driver values into JSON-serializable equivalents."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, decimal.Decimal):
        # Keep integers integral; otherwise use float (JSON has no decimal type).
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dict):
        return {str(k): to_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_json_safe(v) for v in value]
    return str(value)


def safe_error(exc: BaseException, *secrets: str | None) -> str:
    """Render *exc* as a message with any secret values masked out."""
    message = str(getattr(exc, "orig", None) or exc).strip() or exc.__class__.__name__
    for secret in secrets:
        if secret:
            message = message.replace(secret, "****")
    return message
