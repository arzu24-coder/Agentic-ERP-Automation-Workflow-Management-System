from pydantic import BaseModel, Field


class EmailSearchConfig(BaseModel):
    subject_contains: str | None = None
    from_email: str | None = None
    has_attachment: bool = True


class EmailAttachmentConfig(BaseModel):
    download: bool = True
    file_type: str = "any"
    filename_contains: str | None = None


class EmailReceiveConfig(BaseModel):
    connection_id: int
    provider: str
    folder: str = "INBOX"

    search: EmailSearchConfig = Field(default_factory=EmailSearchConfig)

    attachment: EmailAttachmentConfig = Field(default_factory=EmailAttachmentConfig)


class EmailReceiveRequest(BaseModel):
    """Request body for directly reading a mailbox over HTTP."""

    connection_id: int
    provider: str | None = None
    folder: str = "INBOX"
    search: EmailSearchConfig = Field(default_factory=EmailSearchConfig)
    attachment: EmailAttachmentConfig = Field(default_factory=EmailAttachmentConfig)
    attachment_directory: str = "./data/email-attachments"
