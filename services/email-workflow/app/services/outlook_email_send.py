"""Business service for sending Outlook email through Microsoft Graph."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.config import Settings
from app.connectors.email.microsoft_graph import (
    MicrosoftGraphClient,
)
from app.services.outlook_auth import (
    OutlookAuthService,
)


class OutlookEmailSendService:
    """
    Send email through Microsoft Graph.

    This service is intentionally isolated from the generic SMTP
    ``email_send`` implementation.

    Responsibilities:

    - authenticate with Microsoft Entra ID
    - build Microsoft Graph sendMail payload
    - send the request to Microsoft Graph
    """

    def __init__(
        self,
        settings: Settings,
    ) -> None:
        self.settings = settings

    async def run(
        self,
        *,
        mailbox_email: str,
        recipients: list[str],
        subject: str,
        body: str,
        body_content_type: str = "Text",
        save_to_sent_items: bool = True,
    ) -> dict[str, Any]:
        """
        Send an email using:

        POST /users/{mailbox}/sendMail
        """

        if not mailbox_email:
            raise ValueError(
                "Outlook mailbox email is required"
            )

        if not recipients:
            raise ValueError(
                "At least one recipient is required"
            )

        auth_service = OutlookAuthService(
            self.settings
        )

        access_token = (
            await auth_service.get_access_token()
        )

        graph_client = MicrosoftGraphClient(
            base_url=(
                self.settings.outlook_graph_base_url
            ),
            access_token=access_token,
            timeout=(
                self.settings
                .outlook_graph_timeout_seconds
            ),
            max_retries=(
                self.settings
                .outlook_graph_max_retries
            ),
        )

        encoded_mailbox = quote(
            mailbox_email,
            safe="@._-",
        )

        payload = {
            "message": {
                "subject": subject,
                "body": {
                    "contentType": (
                        body_content_type
                    ),
                    "content": body,
                },
                "toRecipients": [
                    {
                        "emailAddress": {
                            "address": recipient,
                        }
                    }
                    for recipient in recipients
                ],
            },
            "saveToSentItems": save_to_sent_items,
        }

        response = await graph_client.request(
            "POST",
            f"/users/{encoded_mailbox}/sendMail",
            json=payload,
        )

        return {
            "status_code": response.status_code,
            "mailbox": mailbox_email,
            "recipients": recipients,
            "subject": subject,
            "save_to_sent_items": (
                save_to_sent_items
            ),
        }