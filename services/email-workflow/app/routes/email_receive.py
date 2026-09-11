"""Direct mailbox-read routes for the email_receive capability."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.email import EmailConnection
from app.schemas.email_receives import (
    EmailReceiveRequest,
)
from app.services.email_receives import (
    receive_emails,
)


router = APIRouter(
    tags=["Email Receive"]
)


@router.post(
    "/",
    status_code=status.HTTP_200_OK,
)
async def receive_email_messages(
    payload: EmailReceiveRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:

    """Read matching messages from a configured mailbox."""

    connection = await db.get(
        EmailConnection,
        payload.connection_id,
    )

    if connection is None:

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Email connection "
                f"{payload.connection_id!r} not found"
            ),
        )

    provider = (
        payload.provider
        or connection.provider
    )

    if not provider:

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "A provider is required "
                "in the request or email connection"
            ),
        )

    # ---------------------------------------------------------
    # Build internal search dictionary.
    # ---------------------------------------------------------

    search = {
        "subject_contains": payload.subject_contains,
        "from_email": payload.from_email,
        "has_attachment": payload.has_attachment,
    }

    search = {
        key: value
        for key, value in search.items()
        if value is not None
    }

    # ---------------------------------------------------------
    # Build internal attachment dictionary.
    # ---------------------------------------------------------

    attachment = {
        "download": payload.download_attachment,
        "file_type": payload.attachment_file_type,
        "filename_contains": (
            payload.attachment_filename_contains
        ),
    }

    try:

        messages = await receive_emails(
            connection=connection,
            provider=provider,
            folder=payload.folder,
            search=search,
            attachment=attachment,
        )

    except Exception as exc:

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"Failed to receive email: {exc}"
            ),
        ) from exc

    # Keep existing API response unchanged.
    return {
        "messages": messages,
        "count": len(messages),
    }