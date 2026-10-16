"""Run a read-only SQL query (SELECT / WITH) against a database connection.

Values must be passed through ``params`` and referenced as ``:name`` in the
query — they are sent as bind parameters, never pasted into the SQL::

    query:  SELECT id, status FROM orders WHERE status = :status
    params: {"status": "pending"}

The query runs in a READ ONLY transaction with a statement timeout and
returns at most ``max_rows`` rows (``truncated`` tells if more existed).
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.activities.database_activities.utils import (
    DbActivityError,
    classify_sql,
    engine_for,
    error_result,
    load_connection,
    parse_json_arg,
    require_sql,
)
from app.clients import db_client


class DbQueryActivity(BaseActivity):
    """Execute a parameterized read-only query and return the rows."""

    activity_key = "db_query"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        try:
            sql = require_sql(payload)
            kind = classify_sql(sql)
            if kind == "multi":
                raise DbActivityError("Only one SQL statement is allowed per db_query node")
            if kind != "read":
                raise DbActivityError(
                    "db_query only runs SELECT / WITH queries. Use db_execute for "
                    "INSERT, UPDATE or DELETE"
                )
            params = parse_json_arg(payload.get("params"), "params", dict) or {}
            max_rows = db_client.clamp_max_rows(payload.get("max_rows"))
            timeout = db_client.clamp_timeout(payload.get("timeout"))

            connection = await load_connection(payload)
            engine = engine_for(connection, payload)
        except (DbActivityError, db_client.DbClientError) as exc:
            return error_result(str(exc), self.activity_key)

        try:
            data = await db_client.run_select(
                engine,
                sql,
                params,
                max_rows=max_rows,
                timeout_seconds=timeout,
            )
        except Exception as exc:
            return error_result(f"Query failed: {db_client.safe_error(exc)}", self.activity_key)

        return build_result(True, data=data, activity_key=self.activity_key)
