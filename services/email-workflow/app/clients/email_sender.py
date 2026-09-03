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
from typing import TYPE_CHECKING, Any

from app.config import logger, settings

if TYPE_CHECKING:
    from app.models.email import EmailConnection


def _as_recipient_header(value: str | list[str] | None) -> str | None:
    """Normalize a str / list of addresses into a single header string."""
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    cleaned = [str(item).strip() for item in value if str(item).strip()]
    return ", ".join(cleaned) or None


async def send_email(
    *,
    to: str | list[str],
    subject: str,
    body: str,
    connection: EmailConnection | None = None,
    cc: str | list[str] | None = None,
    extra_headers: dict[str, str] | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> str:
    """Send an email and return a message id. Never raises secrets into logs.

    ``attachments`` items are ``{"filename", "content_type", "content": bytes}``.
    ``extra_headers`` is applied verbatim (e.g. ``In-Reply-To`` / ``References``
    for threaded replies).
    """
    host = settings.smtp_host
    port = settings.smtp_port
    username = settings.smtp_username
    password = settings.smtp_password
    sender = (connection.email_address if connection else None) or settings.smtp_from or username
    use_tls = settings.smtp_use_tls

    to_header = _as_recipient_header(to) or ""
    cc_header = _as_recipient_header(cc)

    message_id = f"<{uuid.uuid4()}@workflow-service>"

    if not host:
        logger.info(
            "email send simulated (no SMTP host configured)",
            to=to_header,
            message_id=message_id,
        )
        return message_id

    def _send_blocking() -> None:
        message = EmailMessage()
        message["From"] = sender or "workflow-service@local"
        message["To"] = to_header
        if cc_header:
            message["Cc"] = cc_header
        message["Subject"] = subject
        message["Message-ID"] = message_id
        for header, header_value in (extra_headers or {}).items():
            if header_value:
                message[header] = header_value
        message.set_content(body or "")

        for attachment in attachments or []:
            content = attachment.get("content") or b""
            content_type = str(attachment.get("content_type") or "application/octet-stream")
            maintype, _, subtype = content_type.partition("/")
            message.add_attachment(
                content,
                maintype=maintype or "application",
                subtype=subtype or "octet-stream",
                filename=attachment.get("filename") or "attachment",
            )

        with smtplib.SMTP(host, port, timeout=10) as server:
            if use_tls:
                server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(message)

    await asyncio.to_thread(_send_blocking)
    logger.info("email sent", to=to_header, message_id=message_id)
    return message_id
