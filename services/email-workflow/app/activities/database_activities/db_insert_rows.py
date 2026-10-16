"""Insert rows into a table without writing SQL.

    table:            public.orders
    rows:             {{fetch_node.data.rows}}   (list of objects)
    on_conflict:      error | ignore | update
    conflict_columns: ["id"]                     (required for update)

All rows are inserted in one transaction — if any chunk fails, nothing is
inserted.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.activities.database_activities.db_rows import build_insert_statements
from app.activities.database_activities.utils import (
    DbActivityError,
    engine_for,
    error_result,
    load_connection,
    parse_columns,
    parse_json_arg,
)
from app.clients import db_client


class DbInsertRowsActivity(BaseActivity):
    """Insert a list of objects into a table."""

    activity_key = "db_insert_rows"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        try:
            rows = parse_json_arg(payload.get("rows"), "rows", (list, dict))
            if isinstance(rows, dict):
                rows = [rows]
            timeout = db_client.clamp_timeout(payload.get("timeout"))

            connection = await load_connection(payload)
            engine = engine_for(connection, payload)

            statements = build_insert_statements(
                payload.get("table"),
                rows or [],
                engine.dialect,
                on_conflict=str(payload.get("on_conflict") or "error"),
                conflict_columns=parse_columns(
                    payload.get("conflict_columns"), "conflict_columns"
                ),
            )
        except (DbActivityError, db_client.DbClientError) as exc:
            return error_result(str(exc), self.activity_key)

        try:
            result = await db_client.run_write(
                engine,
                statements,
                timeout_seconds=timeout,
            )
        except Exception as exc:
            return error_result(f"Insert failed: {db_client.safe_error(exc)}", self.activity_key)

        return build_result(
            True,
            data={
                "inserted_count": result["rows_affected"],
                "input_count": len(rows or []),
            },
            activity_key=self.activity_key,
        )
