"""The single generic Temporal workflow that runs ANY workflow_json graph.

There is no ``InvoiceWorkflow``/``EmailWorkflow`` — ``DynamicWorkflow`` reads
``workflow_definition["nodes"]``/``["edges"]`` at runtime and dispatches each
node through the generic ``execute_activity`` Temporal activity, which in
turn resolves the concrete activity via the Activity Registry.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    # Pure, dependency-free graph utilities — safe inside the workflow sandbox.
    from app.services.graph import compute_execution_order


@workflow.defn(name="DynamicWorkflow")
class DynamicWorkflow:
    """Generic, activity-agnostic workflow. Execution order comes from edges."""

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        execution_id = payload["execution_id"]
        workflow_definition = payload["workflow_definition"]
        nodes = {node["id"]: node for node in workflow_definition["nodes"]}
        order = compute_execution_order(workflow_definition)

        workflow.logger.info(f"[WORKFLOW] starting workflow_id={payload.get('workflow_id')} nodes={order}")

        await workflow.execute_activity(
            "mark_execution_started",
            execution_id,
            schedule_to_close_timeout=timedelta(seconds=30),
        )

        context: dict[str, Any] = {}
        try:
            for node_id in order:
                node = nodes[node_id]
                data = node.get("data", {}) or {}
                workflow.logger.info(f"[WORKFLOW] executing node: {node_id}")

                result = await workflow.execute_activity(
                    "execute_activity",
                    {
                        "execution_id": execution_id,
                        "node_id": node_id,
                        "activity_key": node.get("type"),
                        "input_data": data.get("input", {}) or {},
                        "config": data.get("config", {}) or {},
                        "context": context,
                    },
                    schedule_to_close_timeout=timedelta(minutes=5),
                )
                context[node_id] = result

                if not result.get("success"):
                    raise ApplicationError(
                        f"Node '{node_id}' ({node.get('type')}) failed: {result.get('error')}",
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
                schedule_to_close_timeout=timedelta(seconds=30),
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
            schedule_to_close_timeout=timedelta(seconds=30),
        )

        workflow.logger.info("[WORKFLOW] workflow completed")
        return context
