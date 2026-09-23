"""Generic Temporal workflow."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ApplicationError


with workflow.unsafe.imports_passed_through():
    from app.services.graph import (
        EMAIL_ACTIVITY_KEYS,
        S3_ACTIVITY_KEYS,
        compute_execution_order,
        find_email_connection_node,
        find_email_receive_node,
        find_s3_connection_node,
    )


@workflow.defn(name="DynamicWorkflow")
class DynamicWorkflow:

    @workflow.run
    async def run(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:

        execution_id = payload["execution_id"]

        workflow_definition = payload[
            "workflow_definition"
        ]

        nodes = {
            node["id"]: node
            for node in workflow_definition["nodes"]
        }

        order = compute_execution_order(
            workflow_definition
        )

        workflow.logger.info(
            f"[WORKFLOW] starting "
            f"workflow_id={payload.get('workflow_id')} "
            f"nodes={order}"
        )

        await workflow.execute_activity(
            "mark_execution_started",
            execution_id,
            schedule_to_close_timeout=timedelta(
                seconds=30
            ),
        )

        context: dict[str, Any] = {}

        try:
            for node_id in order:

                node = nodes[node_id]

                data = node.get(
                    "data",
                    {},
                ) or {}

                activity_key = (
                    node.get("activity_key")
                    or node.get("type")
                )

                workflow.logger.info(
                    f"[WORKFLOW] executing node: "
                    f"{node_id}"
                )

                email_connection_node_id = None
                if activity_key in EMAIL_ACTIVITY_KEYS:
                    email_connection_node_id = (
                        find_email_connection_node(
                            workflow_definition,
                            node_id,
                        )
                    )

                email_receive_node_id = None
                if activity_key in (
                    "email_reply",
                    "email_forward",
                    "email_move",
                    "email_delete",
                    "email_mark_read",
                ):
                    email_receive_node_id = (
                        find_email_receive_node(
                            workflow_definition,
                            node_id,
                        )
                    )

                s3_connection_node_id = None
                if activity_key in S3_ACTIVITY_KEYS:
                    s3_connection_node_id = (
                        find_s3_connection_node(
                            workflow_definition,
                            node_id,
                        )
                    )

                # Build input/config from the workflow node.
                #
                # Frontend workflow nodes currently store their
                # values inside:
                #
                # data.fields = [
                #     {"label": "...", "value": "..."},
                #     ...
                # ]
                #
                # Keep support for the existing input/config structure
                # (both on ``data`` and at the node top level) so older
                # workflows continue working.

                input_data = dict(data.get("input") or {})
                if isinstance(node.get("input"), dict):
                    input_data.update(node["input"])

                config = dict(data.get("config") or {})
                if isinstance(node.get("config"), dict):
                    config.update(node["config"])

                # Convert frontend fields into a dictionary.
                fields = data.get("fields") or []

                if fields:
                    field_values = {
                        field.get("label"): field.get("value")
                        for field in fields
                        if field.get("label")
                    }

                    # Fields should be treated as activity input.
                    input_data = {
                        **field_values,
                        **input_data,
                    }

                    config = {
                        **field_values,
                        **config,
                    }

                result = await workflow.execute_activity(
                    "execute_activity",
                    {
                        "execution_id": execution_id,
                        "node_id": node_id,
                        "activity_key": activity_key,
                        "input_data": input_data,
                        "config": config,
                        "context": context,
                        "email_connection_node_id": (
                            email_connection_node_id
                        ),
                        "email_receive_node_id": (
                            email_receive_node_id
                        ),
                        "s3_connection_node_id": (
                            s3_connection_node_id
                        ),
                    },
                    schedule_to_close_timeout=timedelta(
                        minutes=5
                    ),
                )

                context[node_id] = result

                if not result.get("success"):
                    raise ApplicationError(
                        f"Node '{node_id}' "
                        f"({activity_key}) failed: "
                        f"{result.get('error')}",
                        non_retryable=True,
                    )

        except Exception as exc:

            await workflow.execute_activity(
                "mark_execution_finished",
                {
                    "execution_id": execution_id,
                    "status": "FAILED",
                    "output_data": context,
                    "error": str(exc),
                },
                schedule_to_close_timeout=timedelta(
                    seconds=30
                ),
            )

            raise

        await workflow.execute_activity(
            "mark_execution_finished",
            {
                "execution_id": execution_id,
                "status": "COMPLETED",
                "output_data": context,
                "error": None,
            },
            schedule_to_close_timeout=timedelta(
                seconds=30
            ),
        )

        workflow.logger.info(
            "[WORKFLOW] workflow completed"
        )

        return context