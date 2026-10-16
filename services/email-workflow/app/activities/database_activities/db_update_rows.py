"""Update rows in a table without writing SQL.

    table:  public.orders
    values: {"status": "done"}
    where:  {"id": 42}            (equality; null -> IS NULL; list -> IN)

``where`` must not be empty — use ``db_execute`` to update every row.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.activities.database_activities.db_rows import build_update_statement
from app.activities.database_activities.utils import (
    DbActivityError,
    engine_for,
    error_result,
    load_connection,
    parse_json_arg,
)
from app.clients import db_client


class DbUpdateRowsActivity(BaseActivity):
    """Update the rows matching ``where`` with ``values``."""

    activity_key = "db_update_rows"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        try:
            values = parse_json_arg(payload.get("values"), "values", dict) or {}
            where = parse_json_arg(payload.get("where"), "where", dict) or {}
            timeout = db_client.clamp_timeout(payload.get("timeout"))

            connection = await load_connection(payload)
            engine = engine_for(connection, payload)

            statement = build_update_statement(
                payload.get("table"), values, where, engine.dialect
            )
        except (DbActivityError, db_client.DbClientError) as exc:
            return error_result(str(exc), self.activity_key)

        try:
            result = await db_client.run_write(
                engine,
                [statement],
                timeout_seconds=timeout,
            )
        except Exception as exc:
            return error_result(f"Update failed: {db_client.safe_error(exc)}", self.activity_key)

        return build_result(
            True,
            data={"rows_affected": result["rows_affected"]},
            activity_key=self.activity_key,
        )
