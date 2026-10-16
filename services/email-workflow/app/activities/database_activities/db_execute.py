"""Run a write SQL statement (INSERT / UPDATE / DELETE) against a connection.

Values must be passed through ``params`` and referenced as ``:name``::

    query:  UPDATE orders SET status = :status WHERE id = :id RETURNING id
    params: {"status": "done", "id": 42}

DDL (CREATE / DROP / ALTER / TRUNCATE ...) is rejected unless
``allow_ddl`` is true. Multiple statements per node are never allowed.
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
    parse_bool,
    parse_json_arg,
    require_sql,
)
from app.clients import db_client


class DbExecuteActivity(BaseActivity):
    """Execute a parameterized write statement and return rows affected."""

    activity_key = "db_execute"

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
            allow_ddl = parse_bool(payload.get("allow_ddl"))
            if kind == "multi":
                raise DbActivityError("Only one SQL statement is allowed per db_execute node")
            if kind == "ddl" and not allow_ddl:
                raise DbActivityError(
                    "DDL statements (CREATE, DROP, ALTER, TRUNCATE, ...) are blocked. "
                    "Set 'allow_ddl' to true to run them"
                )
            if kind not in ("write", "ddl", "read"):
                raise DbActivityError(
                    "db_execute only runs INSERT, UPDATE, DELETE (or DDL with allow_ddl)"
                )
            params = parse_json_arg(payload.get("params"), "params", dict) or {}
            timeout = db_client.clamp_timeout(payload.get("timeout"))

            connection = await load_connection(payload)
            engine = engine_for(connection, payload)
        except (DbActivityError, db_client.DbClientError) as exc:
            return error_result(str(exc), self.activity_key)

        try:
            data = await db_client.run_write(
                engine,
                [(sql, params)],
                timeout_seconds=timeout,
            )
        except Exception as exc:
            return error_result(
                f"Statement failed: {db_client.safe_error(exc)}", self.activity_key
            )

        return build_result(
            True,
            data={**data, "statement_type": kind},
            activity_key=self.activity_key,
        )
