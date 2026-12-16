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

from docforensic_common.security import decrypt

from app.config import logger, settings

if TYPE_CHECKING:
    from app.models.email import EmailConnection

# Provider SMTP endpoints (host, port). Host/port are a pure function of the
# provider, so they are not stored per-connection.
SMTP_DEFAULTS: dict[str, tuple[str, int]] = {
    "gmail": ("smtp.gmail.com", 587),
}


def _resolve_smtp(connection: "EmailConnection | None") -> tuple[str | None, int, str | None, str | None, bool]:
    """Return (host, port, username, password, use_tls) for a connection.

    Per-connection credentials win; otherwise fall back to the service-wide
    ``settings.smtp_*`` (dev / simulate).
    """
    if connection is not None and connection.app_password and (connection.provider or "").lower() in SMTP_DEFAULTS:
        host, port = SMTP_DEFAULTS[connection.provider.lower()]
        return host, port, connection.email_address, decrypt(connection.app_password), True
    return (
        settings.smtp_host,
        settings.smtp_port,
        settings.smtp_username,
        settings.smtp_password,
        settings.smtp_use_tls,
    )


async def verify_smtp(connection: "EmailConnection") -> tuple[bool, str | None]:
    """Attempt an SMTP login for *connection*. Returns (ok, error)."""
    host, port, username, password, use_tls = _resolve_smtp(connection)
    if not host:
        return False, "No SMTP host configured"

    def _check() -> None:
        with smtplib.SMTP(host, port, timeout=120) as server:
            if use_tls:
                server.starttls()
            if username and password:
                server.login(username, password)

    try:
        await asyncio.to_thread(_check)
        return True, None
    except Exception as exc:  # noqa: BLE001 - surfaced to the caller as a message
        return False, str(exc)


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
    bcc: str | list[str] | None = None,
    headers: dict[str, str] | None = None,
    html: str | None = None,
    attachments: list[tuple[str, str, bytes]] | None = None,
    return_mime: bool = False,
) -> str | tuple[str, bytes]:
    """Send an email and return a message id. Never raises secrets into logs.

    ``attachments`` is a list of ``(filename, content_type, data)`` tuples.
    ``headers`` are extra RFC822 headers (e.g. ``In-Reply-To``/``References``).
    When ``return_mime`` is true, returns ``(message_id, raw_bytes)`` so the
    caller can ``APPEND`` the exact sent message to a Sent folder.
    """
    host, port, username, password, use_tls = _resolve_smtp(connection)
    sender = (connection.email_address if connection else None) or settings.smtp_from or username

    to_header = _as_recipient_header(to) or ""
    cc_header = _as_recipient_header(cc)
    bcc_header = _as_recipient_header(bcc)

    # All recipients must receive the email.
    # BCC must not be included in MIME headers.
    envelope_recipients = [
        address.strip()
        for group in (to_header, cc_header, bcc_header)
        if group
        for address in group.split(",")
        if address.strip()
    ]

    message_id = f"<{uuid.uuid4()}@workflow-service>"

    def _build_message() -> EmailMessage:
        message = EmailMessage()
        message["From"] = sender or "workflow-service@local"
        message["To"] = to_header
        if cc_header:
            message["Cc"] = cc_header
        message["Subject"] = subject
        message["Message-ID"] = message_id
        for key, value in (headers or {}).items():
            if value:
                message[key] = value
        message.set_content(body or "")
        if html:
            message.add_alternative(html, subtype="html")
        for filename, content_type, data in attachments or []:
            maintype, _, subtype = content_type.partition("/")
            message.add_attachment(
                data,
                maintype=maintype or "application",
                subtype=subtype or "octet-stream",
                filename=filename,
            )
        return message

    if not host:
        logger.info("email send simulated (no SMTP host configured)", to=to_header, message_id=message_id)
        if return_mime:
            return message_id, _build_message().as_bytes()
        return message_id

    message = _build_message()

    def _send_blocking() -> None:
        with smtplib.SMTP(host, port, timeout=120) as server:
            if use_tls:
                server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(message, to_addrs=envelope_recipients,)

    await asyncio.to_thread(_send_blocking)
    logger.info("email sent", to=to_header, message_id=message_id)
    if return_mime:
        return message_id, message.as_bytes()
    return message_id
