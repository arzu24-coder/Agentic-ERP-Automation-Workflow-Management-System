"""Email connection workflow activity.

Establishes the mailbox identity every downstream email activity needs.
The workflow node supplies the *real* connection fields — it never takes a
bare ``connection_id``:

    connection_name   (required)  human label for the connection
    email_address     (required)  the mailbox address
    provider          (required)  "gmail" | "outlook" | "office365"
    app_password      (required)  mailbox app password (plaintext in;
                                  stored Fernet-encrypted, never returned)
    owner_email       (optional)  defaults to email_address

The app password is verified against the provider's IMAP **and** SMTP
servers before anything is persisted — a bad credential fails the node
and writes nothing.

If a connection with the **same identity** already exists
(``email_address`` + ``connection_name`` + ``provider`` +
``owner_email`` all match) it is reused — only its stored password is
refreshed from the supplied one. Anything else inserts a new row. The
output exposes ``connection_id`` + ``provider`` so the executor can
inject them into downstream email activities.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from docforensic_common.security import encrypt

from app.activities.base import BaseActivity, build_result
from app.clients.email_sender import verify_smtp
from app.connectors.email.base import EmailConnectorError
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector

REQUIRED_FIELDS = ("connection_name", "email_address", "provider", "app_password")


class EmailConnectionActivity(BaseActivity):
    """Create (or reuse) an email connection from real credential fields."""

    activity_key = "email_connection"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        # User properties panel in UI sets config values; they override input_data defaults.
        payload = {**input_data, **config}

        connection_name = payload.get("connection_name")
        email_address = payload.get("email_address")
        provider = payload.get("provider")
        app_password = payload.get("app_password")
        owner_email = payload.get("owner_email") or email_address

        missing = [name for name in REQUIRED_FIELDS if not payload.get(name)]
        if missing:
            return build_result(
                False,
                error=(
                    "email_connection requires "
                    f"{', '.join(repr(m) for m in missing)}"
                ),
                activity_key=self.activity_key,
            )

        encrypted_password = encrypt(app_password)

        # Verify the credential before persisting anything.
        probe = EmailConnection(
            owner_email=owner_email,
            connection_name=connection_name,
            email_address=email_address,
            provider=provider,
            app_password=encrypted_password,
        )
        ok, error = await self._verify(provider, probe)
        if not ok:
            return build_result(
                False,
                error=f"Email login failed: {error}",
                activity_key=self.activity_key,
            )

        try:
            async with SessionLocal() as db:
                existing = await db.scalar(
                    select(EmailConnection)
                    .where(
                        EmailConnection.email_address == email_address,
                        EmailConnection.connection_name == connection_name,
                        EmailConnection.provider == provider,
                        EmailConnection.owner_email == owner_email,
                    )
                    .order_by(EmailConnection.id.desc())
                )

                if existing is not None:
                    # Identity already matches — only refresh the password.
                    existing.app_password = encrypted_password
                    connection = existing
                else:
                    connection = EmailConnection(
                        owner_email=owner_email,
                        connection_name=connection_name,
                        email_address=email_address,
                        provider=provider,
                        app_password=encrypted_password,
                    )
                    db.add(connection)

                await db.commit()
                await db.refresh(connection)

                return build_result(
                    True,
                    data={
                        "connection_id": connection.id,
                        "owner_email": connection.owner_email,
                        "connection_name": connection.connection_name,
                        "email_address": connection.email_address,
                        "provider": connection.provider,
                        "reused": existing is not None,
                    },
                    activity_key=self.activity_key,
                )

        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to store email connection: {exc}",
                activity_key=self.activity_key,
            )

    @staticmethod
    async def _verify(
        provider: str,
        connection: EmailConnection,
    ) -> tuple[bool, str | None]:
        """Check the app password against the provider's IMAP + SMTP."""
        try:
            imap_ok, imap_err = await get_connector(
                provider or "", connection
            ).verify_login()
        except EmailConnectorError as exc:
            imap_ok, imap_err = False, str(exc)

        smtp_ok, smtp_err = await verify_smtp(connection)

        if imap_ok and smtp_ok:
            return True, None
        return False, imap_err or smtp_err or "unknown error"
