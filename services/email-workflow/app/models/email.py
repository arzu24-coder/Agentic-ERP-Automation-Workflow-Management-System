"""Email connection ORM model for workflow-service."""

from __future__ import annotations

from datetime import datetime

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column


class EmailConnection(Base):
    """A stored email connection identity used by the workflow engine."""

    __tablename__ = "email_connections"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    owner_email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    connection_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_address: Mapped[str] = mapped_column(String(255), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)  # e.g. "gmail", "outlook"

    # Fernet-encrypted mailbox app password (ciphertext). Never returned by the API.
    # Column added manually: ALTER TABLE email_connections ADD COLUMN app_password VARCHAR(500);
    app_password: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )
