"""Shared helpers for the Gmail workflow activities.

Every ``gmail_*`` activity resolves an ``EmailConnection`` (provider must be
``gmail``), builds the IMAP connector through the provider-neutral factory
(:func:`app.services.email_receives.get_connector`), and then either acts on an
explicit ``folder`` + ``uid`` or searches for the single newest match.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.connectors.email.base import EmailConnector
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class GmailConnectionError(RuntimeError):
    """Raised when the workflow's email connection is missing or not Gmail."""


async def get_gmail_connector(connection_id: int) -> EmailConnector:
    """Load the connection, assert it is a Gmail connection, return a connector."""
    async with SessionLocal() as db:
        connection = await db.get(EmailConnection, connection_id)

    if connection is None:
        raise GmailConnectionError(f"Email connection {connection_id!r} not found")

    if (connection.provider or "").casefold() != "gmail":
        raise GmailConnectionError(
            "The selected email connection is not a Gmail connection"
        )

    return get_connector("gmail", connection)


def build_criteria(source: Any) -> dict[str, Any]:
    """Collect IMAP search criteria from a validated request model."""

    def norm_date(value: Any) -> Any:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, (date, str)) or value is None:
            return value
        return str(value)

    return {
        "subject_contains": getattr(source, "subject_contains", None),
        "from_email": getattr(source, "from_email", None),
        "since": norm_date(getattr(source, "since", None)),
        "before": norm_date(getattr(source, "before", None)),
        "unseen": getattr(source, "unseen", None),
        "has_attachment": getattr(source, "has_attachment", None),
    }


async def resolve_uid(
    connector: EmailConnector,
    folder: str,
    uid: str | None,
    criteria: dict[str, Any],
) -> str | None:
    """Return an explicit uid, or the newest message matching ``criteria``."""
    if uid:
        return uid
    rows = await connector.search_messages(folder=folder, criteria=criteria, limit=1)
    return rows[0]["uid"] if rows else None
