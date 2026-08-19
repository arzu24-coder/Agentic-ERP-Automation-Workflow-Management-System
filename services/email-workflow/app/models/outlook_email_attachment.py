from __future__ import annotations

from datetime import datetime

from docforensic_common.db.base import Base
from sqlalchemy import (
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column


class OutlookEmailAttachment(Base):
    """
    Metadata for attachments received through
    the isolated outlook_email_receive activity.
    """

    __tablename__ = "outlook_email_attachments"

    __table_args__ = (
        UniqueConstraint(
            "message_id",
            "attachment_id",
            name="uq_outlook_message_attachment",
        ),
        Index(
            "ix_outlook_attachment_status",
            "download_status",
        ),
        Index(
            "ix_outlook_attachment_received_at",
            "received_at",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    message_id: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    attachment_id: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    folder: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    sender: Mapped[str | None] = mapped_column(
        String(320),
        nullable=True,
    )

    recipient: Mapped[str | None] = mapped_column(
        String(320),
        nullable=True,
    )

    subject: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True,
    )

    received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    attachment_name: Mapped[str] = mapped_column(
        String(1000),
        nullable=False,
    )

    attachment_content_type: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    attachment_size: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    local_file_path: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    download_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="PENDING",
    )

    downloaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )