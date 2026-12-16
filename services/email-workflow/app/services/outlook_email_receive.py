from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import logger, settings
from app.connectors.email.microsoft_graph import (
    MicrosoftGraphClient,
    MicrosoftGraphError,
)
from app.connectors.email.outlook_graph import (
    OutlookEmailProvider,
    OutlookFolderNotFoundError,
    parse_received_at,
)
from app.models.outlook_email_attachment import (
    OutlookEmailAttachment,
)
from app.schemas.outlook_email_receive import (
    SUPPORTED_ATTACHMENT_EXTENSIONS,
    OutlookEmailReceiveRequest,
)
from app.services.outlook_auth import (
    OutlookAuthService,
)
from app.services.outlook_storage import (
    OutlookAttachmentStorage,
)


class OutlookEmailReceiveError(RuntimeError):
    """Base error for outlook_email_receive."""


class OutlookEmailNotFoundError(
    OutlookEmailReceiveError
):
    """Raised when no matching Outlook email is found."""


class OutlookAttachmentError(
    OutlookEmailReceiveError
):
    """Raised when an attachment cannot be processed."""


class OutlookEmailReceiveService:
    """
    Complete business orchestration for outlook_email_receive.

    Flow:

        Authentication
            ↓
        Folder resolution
            ↓
        Message search
            ↓
        Message selection
            ↓
        Attachment retrieval
            ↓
        Duplicate check
            ↓
        Download
            ↓
        Local storage
            ↓
        Database persistence
    """

    async def run(
        self,
        payload: dict[str, Any],
        db: AsyncSession,
        mailbox_email: str | None = None,
    ) -> dict[str, Any]:

        request = OutlookEmailReceiveRequest.model_validate(
            {
                **payload,
                "connection_id": payload.get(
                    "connection_id"
                )
                ,
            }
        )

        mailbox = (
            mailbox_email
            or settings.outlook_user_email
        )

        if not mailbox:
            raise OutlookEmailReceiveError(
                "Outlook mailbox email is not configured"
            )

        logger.info(
            "Starting outlook_email_receive",
            folder=request.folder,
            mailbox=mailbox,
        )

        auth_service = OutlookAuthService(
            settings
        )

        token = await auth_service.get_access_token()

        graph_client = MicrosoftGraphClient(
            base_url=settings.outlook_graph_base_url,
            access_token=token,
            timeout=settings.outlook_graph_timeout_seconds,
            max_retries=settings.outlook_graph_max_retries,
        )

        provider = OutlookEmailProvider(
            client=graph_client,
            user_email=mailbox,
        )

        folder = await self._resolve_folder(
            provider,
            request.folder,
        )

        folder_id = folder["id"]

        logger.info(
            "Outlook folder resolved",
            folder=request.folder,
            folder_id=folder_id,
        )

        criteria = request.model_dump(
            by_alias=False
        )

        messages = await provider.list_messages(
            folder_id,
            criteria,
        )

        if not messages:
            raise OutlookEmailNotFoundError(
                "No Outlook email matched the configured criteria"
            )

        if request.process_all_matching_messages:
            selected_messages = messages
        else:
            selected_messages = messages[:1]

        storage = OutlookAttachmentStorage(
            settings.outlook_attachment_storage_path
        )

        result_messages: list[dict[str, Any]] = []

        downloaded_count = 0
        skipped_count = 0

        for message in selected_messages:
            result = self._message_data(
                message
            )

            logger.info(
                "Processing Outlook message",
                message_id=message.get("id"),
                subject=message.get("subject"),
            )

            attachments = await provider.attachments(
                        message["id"]
                    )

            for attachment in attachments:
                if not request.download_attachments:
                    skipped_count += 1

                    result["attachments"].append(
                        self._attachment_data(
                            attachment,
                            local_path=None,
                            downloaded=False,
                        )
                    )

                    continue

                if attachment.get(
                    "@odata.type"
                ) not in (
                    None,
                    "#microsoft.graph.fileAttachment",
                ):
                    skipped_count += 1
                    continue

                if attachment.get("isInline"):
                    skipped_count += 1
                    continue

                if not self._supported(
                    attachment,
                    request.supported_extensions,
                ):
                    skipped_count += 1
                    continue

                attachment_size = attachment.get(
                    "size"
                )

                if (
                    attachment_size is not None
                    and int(attachment_size)
                    > request.max_attachment_size_bytes
                ):
                    raise OutlookAttachmentError(
                        f"Attachment {attachment.get('name')!r} "
                        f"exceeds maximum allowed size"
                    )

                existing = await self._get_attachment_record(
                    db=db,
                    message_id=message["id"],
                    attachment_id=attachment["id"],
                )

                if (
                    existing
                    and existing.download_status
                    == "DOWNLOADED"
                    and existing.local_file_path
                ):
                    normalized_attachment = (
                        self._attachment_data(
                            attachment,
                            existing.local_file_path,
                            True,
                        )
                    )

                    result["attachments"].append(
                        normalized_attachment
                    )

                    downloaded_count += 1

                    continue

                if existing is None:
                    existing = (
                        await self._create_attachment_record(
                            db=db,
                            message=message,
                            folder_name=request.folder,
                            attachment=attachment,
                        )
                    )

                existing.download_status = "PENDING"

                destination = storage.path_for(
                    filename=attachment.get(
                        "name",
                        "attachment",
                    ),
                    message_id=message["id"],
                    attachment_id=attachment["id"],
                    received_at=result["received_at"],
                )

                try:
                    bytes_written = (
                        await storage.save_stream(
                            provider.download(
                                message["id"],
                                attachment["id"],
                            ),
                            destination,
                            request.max_attachment_size_bytes,
                        )
                    )

                    existing.local_file_path = str(
                        destination
                    )

                    existing.attachment_size = (
                        bytes_written
                    )

                    existing.download_status = (
                        "DOWNLOADED"
                    )

                    existing.downloaded_at = (
                        datetime.now(UTC)
                    )

                    await db.flush()

                    downloaded_count += 1

                    result["attachments"].append(
                        self._attachment_data(
                            attachment,
                            str(destination),
                            True,
                        )
                    )

                    logger.info(
                        "Outlook attachment downloaded",
                        message_id=message["id"],
                        attachment_id=attachment["id"],
                        path=str(destination),
                        bytes=bytes_written,
                    )

                except Exception:
                    existing.download_status = (
                        "FAILED"
                    )

                    await db.flush()

                    raise

            result_messages.append(
                result
            )

        await db.commit()

        logger.info(
            "outlook_email_receive completed",
            messages=len(result_messages),
            downloaded_attachments=downloaded_count,
            skipped_attachments=skipped_count,
        )

        return {
            "activity": "outlook_email_receive",
            "provider": "outlook",
            "folder": request.folder,
            "count": len(result_messages),
            "downloaded_attachments": downloaded_count,
            "skipped_attachments": skipped_count,
            "messages": result_messages,
        }

    async def _resolve_folder(
        self,
        provider: OutlookEmailProvider,
        folder_name: str,
    ) -> dict[str, Any]:

        try:
            return await provider.resolve_folder(
                folder_name
            )

        except OutlookFolderNotFoundError:
            raise

    @staticmethod
    async def _get_attachment_record(
        db: AsyncSession,
        message_id: str,
        attachment_id: str,
    ) -> OutlookEmailAttachment | None:

        result = await db.execute(
            select(
                OutlookEmailAttachment
            ).where(
                OutlookEmailAttachment.message_id
                == message_id,
                OutlookEmailAttachment.attachment_id
                == attachment_id,
            )
        )

        return result.scalar_one_or_none()

    async def _create_attachment_record(
        self,
        db: AsyncSession,
        message: dict[str, Any],
        folder_name: str,
        attachment: dict[str, Any],
    ) -> OutlookEmailAttachment:

        message_data = self._message_data(
            message
        )

        record = OutlookEmailAttachment(
            message_id=message["id"],
            attachment_id=attachment["id"],
            folder=folder_name,
            sender=message_data["from"],
            recipient=message_data["to"],
            subject=message_data["subject"],
            received_at=message_data["received_at"],
            attachment_name=attachment.get(
                "name",
                "attachment",
            ),
            attachment_content_type=attachment.get(
                "contentType"
            ),
            attachment_size=attachment.get(
                "size"
            ),
            download_status="PENDING",
        )

        db.add(record)

        try:
            await db.flush()

        except IntegrityError:
            await db.rollback()

            existing = (
                await self._get_attachment_record(
                    db,
                    message["id"],
                    attachment["id"],
                )
            )

            if existing:
                return existing

            raise

        return record

    @staticmethod
    def _supported(
        attachment: dict[str, Any],
        extensions: set[str] | frozenset[str],
    ) -> bool:

        normalized_extensions = {
            str(item).lower()
            if str(item).startswith(".")
            else f".{str(item).lower()}"
            for item in extensions
        }

        filename = str(
            attachment.get("name")
            or ""
        ).lower()

        return any(
            filename.endswith(extension)
            for extension in normalized_extensions
        )

    @staticmethod
    def _message_data(
        message: dict[str, Any],
    ) -> dict[str, Any]:

        sender = (
            message.get("from")
            or {}
        ).get(
            "emailAddress",
            {}
        ).get(
            "address"
        )

        recipients = (
            message.get("toRecipients")
            or []
        )

        recipient = None

        if recipients:
            recipient = (
                recipients[0]
                .get("emailAddress")
                or {}
            ).get(
                "address"
            )

        return {
            "message_id": message.get(
                "id"
            ),
            "from": sender,
            "to": recipient,
            "subject": message.get(
                "subject"
            ),
            "received_at": parse_received_at(
                message.get(
                    "receivedDateTime"
                )
            ),
            "attachments": [],
        }

    @staticmethod
    def _attachment_data(
        attachment: dict[str, Any],
        local_path: str | None,
        downloaded: bool,
    ) -> dict[str, Any]:

        return {
            "attachment_id": attachment.get(
                "id"
            ),
            "filename": attachment.get(
                "name"
            ),
            "content_type": attachment.get(
                "contentType"
            ),
            "size": attachment.get(
                "size"
            ),
            "downloaded": downloaded,
            "local_path": local_path,
        }