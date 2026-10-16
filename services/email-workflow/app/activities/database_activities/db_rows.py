"""SQL builders for the no-SQL row activities (insert / update / delete rows).

Table and column names are validated against a strict identifier pattern
and quoted by the target dialect; every value is a bind parameter.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Dialect
from sqlalchemy.sql.elements import TextClause

from app.activities.database_activities.utils import (
    DbActivityError,
    quote_column,
    quote_table,
)

ON_CONFLICT_MODES = {"error", "ignore", "update"}

# PostgreSQL allows 65535 bind parameters per statement; stay well below.
MAX_PARAMS_PER_STATEMENT = 30000
MAX_ROWS_PER_STATEMENT = 1000


def build_insert_statements(
    table: Any,
    rows: list[Any],
    dialect: Dialect,
    *,
    on_conflict: str = "error",
    conflict_columns: list[str] | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    """Build chunked multi-row INSERT statements for *rows* (list of dicts)."""
    if not rows:
        raise DbActivityError("'rows' must contain at least one row")
    if not all(isinstance(row, dict) and row for row in rows):
        raise DbActivityError("Every item in 'rows' must be a non-empty object")

    mode = (on_conflict or "error").strip().lower()
    if mode not in ON_CONFLICT_MODES:
        raise DbActivityError(
            f"Unsupported on_conflict '{on_conflict}'. Use one of {sorted(ON_CONFLICT_MODES)}"
        )
    conflict_columns = conflict_columns or []
    if mode == "update" and not conflict_columns:
        raise DbActivityError("on_conflict 'update' requires 'conflict_columns'")

    # Column order: first appearance across all rows; missing keys insert NULL.
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)

    table_sql = quote_table(table, dialect)
    column_sql = [quote_column(c, dialect) for c in columns]
    conflict_sql = [quote_column(c, dialect) for c in conflict_columns]

    suffix = ""
    if mode == "ignore":
        target = f" ({', '.join(conflict_sql)})" if conflict_sql else ""
        suffix = f" ON CONFLICT{target} DO NOTHING"
    elif mode == "update":
        update_cols = [c for c, name in zip(column_sql, columns, strict=True)
                       if name not in conflict_columns]
        if update_cols:
            assignments = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
            suffix = f" ON CONFLICT ({', '.join(conflict_sql)}) DO UPDATE SET {assignments}"
        else:
            suffix = f" ON CONFLICT ({', '.join(conflict_sql)}) DO NOTHING"

    chunk_size = max(1, min(MAX_ROWS_PER_STATEMENT, MAX_PARAMS_PER_STATEMENT // len(columns)))
    statements: list[tuple[str, dict[str, Any]]] = []

    for start in range(0, len(rows), chunk_size):
        chunk = rows[start:start + chunk_size]
        params: dict[str, Any] = {}
        values_sql: list[str] = []
        for r_idx, row in enumerate(chunk):
            placeholders = []
            for c_idx, name in enumerate(columns):
                key = f"r{r_idx}_c{c_idx}"
                params[key] = row.get(name)
                placeholders.append(f":{key}")
            values_sql.append(f"({', '.join(placeholders)})")

        sql = (
            f"INSERT INTO {table_sql} ({', '.join(column_sql)}) "
            f"VALUES {', '.join(values_sql)}{suffix}"
        )
        statements.append((sql, params))

    return statements


def build_where(
    where: dict[str, Any],
    dialect: Dialect,
) -> tuple[str, dict[str, Any], list[str]]:
    """Build an AND-ed equality WHERE clause.

    ``None`` becomes ``IS NULL`` and a list becomes ``IN (...)``.
    Returns ``(sql, params, expanding_param_names)``.
    """
    if not where:
        raise DbActivityError(
            "'where' must contain at least one condition. Use db_execute to "
            "change every row of a table"
        )

    parts: list[str] = []
    params: dict[str, Any] = {}
    expanding: list[str] = []

    for idx, (name, value) in enumerate(where.items()):
        column = quote_column(name, dialect)
        key = f"w{idx}"
        if value is None:
            parts.append(f"{column} IS NULL")
        elif isinstance(value, (list, tuple)):
            if not value:
                raise DbActivityError(f"'where.{name}' list must not be empty")
            parts.append(f"{column} IN :{key}")
            params[key] = list(value)
            expanding.append(key)
        else:
            parts.append(f"{column} = :{key}")
            params[key] = value

    return " AND ".join(parts), params, expanding


def _with_expanding(sql: str, expanding: list[str]) -> TextClause:
    clause = text(sql)
    if expanding:
        clause = clause.bindparams(*(bindparam(name, expanding=True) for name in expanding))
    return clause


def build_update_statement(
    table: Any,
    values: dict[str, Any],
    where: dict[str, Any],
    dialect: Dialect,
) -> tuple[TextClause, dict[str, Any]]:
    if not values:
        raise DbActivityError("'values' must contain at least one column to set")

    table_sql = quote_table(table, dialect)
    assignments: list[str] = []
    params: dict[str, Any] = {}
    for idx, (name, value) in enumerate(values.items()):
        key = f"v{idx}"
        assignments.append(f"{quote_column(name, dialect)} = :{key}")
        params[key] = value

    where_sql, where_params, expanding = build_where(where, dialect)
    sql = f"UPDATE {table_sql} SET {', '.join(assignments)} WHERE {where_sql}"
    return _with_expanding(sql, expanding), {**params, **where_params}


def build_delete_statement(
    table: Any,
    where: dict[str, Any],
    dialect: Dialect,
) -> tuple[TextClause, dict[str, Any]]:
    table_sql = quote_table(table, dialect)
    where_sql, where_params, expanding = build_where(where, dialect)
    sql = f"DELETE FROM {table_sql} WHERE {where_sql}"
    return _with_expanding(sql, expanding), where_params
