from abc import ABC, abstractmethod
from typing import Any


class EmailConnectorError(RuntimeError):
    """Raised when a mailbox cannot be opened or queried."""


class EmailConnector(ABC):

    @abstractmethod
    async def list_messages(
        self,
        folder: str,
        search: dict[str, Any],
    ) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    async def get_attachments(
        self,
        message_id: str,
    ) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    async def download_attachment(
        self,
        message_id: str,
        attachment_id: str,
        destination: str,
    ) -> str:
        ...

    async def get_attachment_content(
        self,
        message_id: str,
        attachment_id: str,
    ) -> bytes:
        """
        Retrieve attachment content without saving locally.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement "
            "get_attachment_content"
        )