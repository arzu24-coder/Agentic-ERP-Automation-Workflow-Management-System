from __future__ import annotations
from pydantic import BaseModel, Field


class EmailSearchConfig(BaseModel):
    subject_contains: str | None = None
    from_email: str | None = None
    has_attachment: bool | None = None


class EmailAttachmentConfig(BaseModel):
    download: bool = True
    file_type: str = "any"
    filename_contains: str | None = None


class EmailReceiveConfig(BaseModel):
    
    folder: str = "INBOX"

    subject_contains: str | None = None
    from_email: str | None = None
    has_attachment: bool | None = None

    download_attachment: bool = True
    attachment_file_type: str = "any"
    attachment_filename_contains: str | None = None

class EmailReceiveRequest(BaseModel):
    """Request body for directly reading a mailbox over HTTP."""

    connection_id: int

    provider: str | None = None

    folder: str = "INBOX"

    subject_contains: str | None = None
    from_email: str | None = None
    has_attachment: bool | None = None

    download_attachment: bool = True
    attachment_file_type: str = "any"
    attachment_filename_contains: str | None = None
