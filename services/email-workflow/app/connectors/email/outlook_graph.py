from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from app.connectors.email.microsoft_graph import MicrosoftGraphClient


class OutlookProviderError(RuntimeError):
    """Base Outlook provider error."""


class OutlookFolderNotFoundError(OutlookProviderError):
    """Raised when the requested Outlook folder cannot be found."""


class OutlookEmailProvider:
    """
    Microsoft Graph implementation for Outlook mailbox operations.

    This provider is used ONLY by outlook_email_receive.
    """

    def __init__(
        self,
        client: MicrosoftGraphClient,
        user_email: str,
    ) -> None:
        if not user_email:
            raise ValueError(
                "Outlook mailbox email is required"
            )

        self.client = client
        self.user_email = quote(
            user_email,
            safe="@._-",
        )

    async def resolve_folder(
        self,
        folder_name: str,
    ) -> dict[str, Any]:
        """
        Resolve a mail folder by display name.

        Handles pagination.
        """

        next_url: str | None = (
            f"/users/{self.user_email}/mailFolders"
        )

        params: dict[str, Any] = {
            "$top": 100,
            "$select": "id,displayName,parentFolderId,childFolderCount",
        }

        while next_url:
            data = await self.client.get_json(
                next_url,
                params=params,
            )

            for folder in data.get("value", []):
                display_name = str(
                    folder.get("displayName", "")
                ).strip()

                if (
                    display_name.casefold()
                    == folder_name.strip().casefold()
                ):
                    return folder

            next_url = data.get("@odata.nextLink")

            params = {}

        raise OutlookFolderNotFoundError(
            f"Outlook folder {folder_name!r} was not found"
        )

    async def list_messages(
        self,
        folder_id: str,
        criteria: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        Search messages in an Outlook folder.

        Results are sorted newest-first.
        """

        params: dict[str, Any] = {
            "$top": min(
                int(criteria.get("max_messages", 50)),
                100,
            ),
            "$orderby": "receivedDateTime desc",
            "$select": (
                "id,"
                "subject,"
                "from,"
                "toRecipients,"
                "receivedDateTime,"
                "hasAttachments,"
                "isRead"
            ),
        }

        filters: list[str] = []

        from_email = criteria.get("from_email")

        if from_email:
            filters.append(
                "from/emailAddress/address eq "
                f"'{self._odata_escape(str(from_email))}'"
            )

        has_attachments = criteria.get(
            "has_attachments"
        )

        if has_attachments is not None:
            filters.append(
                "hasAttachments eq "
                f"{str(bool(has_attachments)).lower()}"
            )

        is_read = criteria.get("is_read")

        if is_read is not None:
            filters.append(
                "isRead eq "
                f"{str(bool(is_read)).lower()}"
            )

        received_after = criteria.get(
            "received_after"
        )

        if received_after:
            filters.append(
                "receivedDateTime ge "
                f"{self._format_graph_datetime(received_after)}"
            )

        received_before = criteria.get(
            "received_before"
        )

        if received_before:
            filters.append(
                "receivedDateTime le "
                f"{self._format_graph_datetime(received_before)}"
            )

        if filters:
            params["$filter"] = " and ".join(filters)

        messages: list[dict[str, Any]] = []

        next_url: str | None = (
            f"/users/{self.user_email}"
            f"/mailFolders/{quote(folder_id, safe='')}"
            f"/messages"
        )

        max_messages = int(
            criteria.get("max_messages", 50)
        )

        while next_url and len(messages) < max_messages:
            data = await self.client.get_json(
                next_url,
                params=params,
            )

            values = data.get("value", [])

            if not isinstance(values, list):
                break

            messages.extend(values)

            if len(messages) >= max_messages:
                messages = messages[:max_messages]
                break

            next_url = data.get("@odata.nextLink")

            params = {}

        subject_contains = (
            criteria.get("subject_contains")
            or ""
        ).strip().casefold()

        if subject_contains:
            messages = [
                message
                for message in messages
                if subject_contains
                in str(
                    message.get("subject") or ""
                ).casefold()
            ]

        messages.sort(
            key=lambda item: (
                item.get("receivedDateTime")
                or ""
            ),
            reverse=True,
        )

        return messages

    async def attachments(
        self,
        message_id: str,
    ) -> list[dict[str, Any]]:
        """
        Get all attachments for a message.

        Handles Graph pagination.
        """

        encoded_message_id = quote(
            message_id,
            safe="",
        )

        next_url: str | None = (
            f"/users/{self.user_email}"
            f"/messages/{encoded_message_id}"
            f"/attachments"
        )

        params: dict[str, Any] = {
            "$top": 100,
        }

        attachments: list[dict[str, Any]] = []

        while next_url:
            data = await self.client.get_json(
                next_url,
                params=params,
            )

            values = data.get("value", [])

            if isinstance(values, list):
                attachments.extend(values)

            next_url = data.get("@odata.nextLink")

            params = {}

        return attachments

    async def download(
        self,
        message_id: str,
        attachment_id: str,
    ):
        encoded_message_id = quote(
            message_id,
            safe="",
        )

        encoded_attachment_id = quote(
            attachment_id,
            safe="",
        )

        path = (
            f"/users/{self.user_email}"
            f"/messages/{encoded_message_id}"
            f"/attachments/{encoded_attachment_id}"
            f"/$value"
        )

        return self.client.stream(path)

    @staticmethod
    def _odata_escape(value: str) -> str:
        return value.replace("'", "''")

    @staticmethod
    def _format_graph_datetime(
        value: datetime,
    ) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)

        value = value.astimezone(UTC)

        return (
            value.isoformat()
            .replace("+00:00", "Z")
        )


def parse_received_at(
    value: str | None,
) -> datetime | None:
    if not value:
        return None

    normalized = value.replace(
        "Z",
        "+00:00",
    )

    parsed = datetime.fromisoformat(
        normalized
    )

    if parsed.tzinfo is None:
        parsed = parsed.replace(
            tzinfo=UTC
        )

    return parsed.astimezone(UTC)