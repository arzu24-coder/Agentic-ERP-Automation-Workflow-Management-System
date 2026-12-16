"""Shared helpers for the ``db_*`` workflow activities."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.engine import Dialect
from sqlalchemy.ext.asyncio import AsyncEngine

from app.activities.base import build_result
from app.clients import db_client
from app.db.session import SessionLocal
from app.models.db_connection import DbConnection

READ_KEYWORDS = {"SELECT", "WITH", "VALUES", "TABLE", "SHOW", "EXPLAIN"}
WRITE_KEYWORDS = {"INSERT", "UPDATE", "DELETE", "MERGE"}
DDL_KEYWORDS = {"CREATE", "DROP", "ALTER", "TRUNCATE", "GRANT", "REVOKE", "COMMENT", "RENAME"}

_IDENTIFIER_PART = r"[A-Za-z_][A-Za-z0-9_]*"
_IDENTIFIER_RE = re.compile(rf"^{_IDENTIFIER_PART}(\.{_IDENTIFIER_PART})?$")
_COLUMN_RE = re.compile(rf"^{_IDENTIFIER_PART}$")
_DOLLAR_TAG_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$")


class DbActivityError(ValueError):
    """Invalid node input for a db_* activity (reported as the node error)."""


# ---------------------------------------------------------------------------
# SQL inspection
# ---------------------------------------------------------------------------


def strip_sql(sql: str) -> str:
    """Remove comments and the *contents* of string literals / quoted names.

    The result is only used to classify the statement and to count ``;``
    separators — it is never executed.
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            end = sql.find("\n", i)
            i = n if end == -1 else end
            continue
        if ch == "/" and nxt == "*":
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            out.append(" ")
            continue
        if ch in ("'", '"'):
            end = i + 1
            while end < n:
                if sql[end] == ch:
                    if end + 1 < n and sql[end + 1] == ch:  # escaped '' or ""
                        end += 2
                        continue
                    break
                end += 1
            out.append(ch + ch)
            i = end + 1
            continue
        if ch == "$":
            tag = _DOLLAR_TAG_RE.match(sql, i)
            if tag:
                end = sql.find(tag.group(0), tag.end())
                out.append("''")
                i = n if end == -1 else end + len(tag.group(0))
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def classify_sql(sql: str) -> str:
    """Return ``read`` | ``write`` | ``ddl`` | ``multi`` | ``other`` for *sql*."""
    stripped = strip_sql(sql).strip().rstrip(";").strip()
    if not stripped:
        return "other"
    if ";" in stripped:
        return "multi"
    first = re.match(r"[\s(]*([A-Za-z]+)", stripped)
    keyword = first.group(1).upper() if first else ""
    if keyword in READ_KEYWORDS:
        return "read"
    if keyword in WRITE_KEYWORDS:
        return "write"
    if keyword in DDL_KEYWORDS:
        return "ddl"
    return "other"


def require_sql(payload: dict[str, Any]) -> str:
    sql = payload.get("query")
    if not isinstance(sql, str) or not sql.strip():
        raise DbActivityError("'query' is required")
    return sql.strip().rstrip(";").strip()


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------


def quote_table(name: Any, dialect: Dialect) -> str:
    """Validate ``table`` or ``schema.table`` and quote it for *dialect*."""
    value = str(name or "").strip()
    if not _IDENTIFIER_RE.match(value):
        raise DbActivityError(
            f"Invalid table name {name!r}. Use letters, digits and underscores, "
            "optionally as 'schema.table'"
        )
    preparer = dialect.identifier_preparer
    return ".".join(preparer.quote(part) for part in value.split("."))


def quote_column(name: Any, dialect: Dialect) -> str:
    value = str(name or "").strip()
    if not _COLUMN_RE.match(value):
        raise DbActivityError(
            f"Invalid column name {name!r}. Use letters, digits and underscores"
        )
    return dialect.identifier_preparer.quote(value)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def parse_json_arg(value: Any, name: str, expected: type | tuple[type, ...]) -> Any:
    """Accept a dict/list directly or as a JSON string (UI text fields)."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise DbActivityError(f"'{name}' must be valid JSON: {exc.msg}") from exc
    if not isinstance(value, expected):
        names = (
            " or ".join(t.__name__ for t in expected)
            if isinstance(expected, tuple)
            else expected.__name__
        )
        raise DbActivityError(f"'{name}' must be a {names}")
    return value


def parse_bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def parse_columns(value: Any, name: str) -> list[str]:
    """Accept ``["a", "b"]``, ``'["a","b"]'`` or ``"a, b"``."""
    if value is None or value == "":
        return []
    if isinstance(value, str) and not value.strip().startswith("["):
        return [part.strip() for part in value.split(",") if part.strip()]
    columns = parse_json_arg(value, name, list)
    return [str(c).strip() for c in columns or [] if str(c).strip()]


# ---------------------------------------------------------------------------
# Connection resolution
# ---------------------------------------------------------------------------


async def load_connection(payload: dict[str, Any]) -> DbConnection:
    """Load the saved connection referenced by ``connection_id``.

    ``connection_id`` is normally injected by the executor from the nearest
    upstream ``db_connection`` node; it may also be set explicitly.
    """
    connection_id = payload.get("connection_id")
    if connection_id in (None, ""):
        raise DbActivityError(
            "No database connection. Add an upstream 'db_connection' node "
            "or set 'connection_id'"
        )
    try:
        conn_id_int = int(connection_id)
    except (TypeError, ValueError) as exc:
        raise DbActivityError("'connection_id' must be a valid integer") from exc

    async with SessionLocal() as db:
        connection = await db.get(DbConnection, conn_id_int)

    if connection is None:
        raise DbActivityError(f"Database connection {conn_id_int!r} not found")
    return connection


def engine_for(connection: DbConnection, payload: dict[str, Any]) -> AsyncEngine:
    """Return the engine for the node's ``database`` (default: the connection's)."""
    database = payload.get("database")
    database = str(database).strip() if database not in (None, "") else None
    if db_client.is_platform_database(
        connection.host, connection.port, database or connection.database
    ):
        raise DbActivityError("Access to the workflow platform database is not allowed")
    return db_client.get_engine(connection, database)


def error_result(error: str, activity_key: str) -> dict[str, Any]:
    return build_result(False, error=error, activity_key=activity_key)
