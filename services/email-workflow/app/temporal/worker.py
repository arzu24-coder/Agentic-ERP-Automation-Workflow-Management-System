"""Temporal worker entry point for workflow-service.

Run with::

    python -m app.temporal.worker

Registers the single ``DynamicWorkflow`` plus the generic activity
dispatcher and execution-tracking activities.
"""

from __future__ import annotations

import asyncio

from temporalio.worker import Worker

from app.config import logger, settings
from app.temporal.activities import execute_activity, mark_execution_finished, mark_execution_started
from app.temporal.client import get_temporal_client
from app.temporal.workflows import DynamicWorkflow


async def main() -> None:
    client = await get_temporal_client()
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[DynamicWorkflow],
        activities=[execute_activity, mark_execution_started, mark_execution_finished],
    )
    logger.info("temporal worker starting", task_queue=settings.temporal_task_queue)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
