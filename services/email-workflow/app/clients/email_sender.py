"""SMTP email delivery for the ``email_send`` activity.

Uses stdlib ``smtplib`` (wrapped in a thread since it's blocking) so no new
runtime dependency is required. Per-connection SMTP overrides (stored on
``EmailConnection``) take priority over the service-wide SMTP settings.

If no SMTP host is configured anywhere (typical for local/dev without real
mail infra), the send is *simulated*: it is logged and a message id is
returned so the workflow can still complete end-to-end. Wire this to a real
SMTP provider (or the notification-service event bus) before going to
production.
"""

from __future__ import annotations

import asyncio
import smtplib
import uuid
from email.message import EmailMessage
from typing import TYPE_CHECKING

from app.config import logger, settings

if TYPE_CHECKING:
    from app.models.email import EmailConnection


async def send_email(
    *,
    to: str,
    subject: str,
    body: str,
    connection: EmailConnection | None = None,
) -> str:
    """Send an email and return a message id. Never raises secrets into logs."""
    host = (connection.smtp_host if connection else None) or settings.smtp_host
    port = (connection.smtp_port if connection else None) or settings.smtp_port
    username = (connection.smtp_username if connection else None) or settings.smtp_username
    password = (connection.smtp_password if connection else None) or settings.smtp_password
    sender = (connection.email_address if connection else None) or settings.smtp_from or username
    use_tls = (
        connection.smtp_use_tls
        if connection and connection.smtp_use_tls is not None
        else settings.smtp_use_tls
    )

    message_id = f"<{uuid.uuid4()}@workflow-service>"

    if not host:
        logger.info("email send simulated (no SMTP host configured)", to=to, message_id=message_id)
        return message_id

    def _send_blocking() -> None:
        message = EmailMessage()
        message["From"] = sender or "workflow-service@local"
        message["To"] = to
        message["Subject"] = subject
        message["Message-ID"] = message_id
        message.set_content(body or "")

        with smtplib.SMTP(host, port, timeout=10) as server:
            if use_tls:
                server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(message)

    await asyncio.to_thread(_send_blocking)
    logger.info("email sent", to=to, message_id=message_id)
    return message_id
