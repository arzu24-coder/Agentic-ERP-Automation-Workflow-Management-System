"""Notification service for scheduled workflow executions.

Sends optional outcome emails without blocking workflow execution.
"""

from __future__ import annotations

from typing import Any

from app.clients.email_sender import send_email
from app.config import logger
from app.models.workflow_schedule import WorkflowSchedule


async def send_schedule_notification(
    *,
    schedule: WorkflowSchedule,
    execution_status: str,  # "COMPLETED" or "FAILED"
    execution_key: str,
    error_message: str | None = None,
    output_data: dict[str, Any] | None = None,
) -> bool:
    """Send an execution notification email if configured on the schedule.

    This function never raises an exception — failures are logged separately
    to guarantee workflow durability and non-blocking execution.
    """
    if not schedule.notification_email:
        return False

    recipient = schedule.notification_email.strip()
    if not recipient:
        return False

    should_send = False
    if execution_status == "COMPLETED" and schedule.notify_on_success:
        should_send = True
    elif execution_status == "FAILED" and schedule.notify_on_failure:
        should_send = True

    if not should_send:
        return False

    subject = f"[{execution_status}] Workflow Schedule: {schedule.schedule_name}"
    
    body_lines = [
        f"Workflow Schedule Notification",
        f"------------------------------",
        f"Schedule: {schedule.schedule_name} (ID: {schedule.id})",
        f"Workflow ID: {schedule.workflow_id} (Version: {schedule.workflow_version})",
        f"Execution Key: {execution_key}",
        f"Status: {execution_status}",
        f"Timezone: {schedule.timezone}",
    ]

    if error_message:
        body_lines.append(f"Error Details: {error_message}")

    body_text = "\n".join(body_lines)

    try:
        logger.info(
            "[NOTIFICATION] Sending scheduled workflow notification email",
            schedule_id=schedule.id,
            to=recipient,
            status=execution_status,
        )
        await send_email(
            to=recipient,
            subject=subject,
            body=body_text,
        )
        return True
    except Exception as exc:
        logger.error(
            "[NOTIFICATION] Failed to deliver notification email (non-blocking)",
            schedule_id=schedule.id,
            to=recipient,
            error=str(exc),
        )
        return False
