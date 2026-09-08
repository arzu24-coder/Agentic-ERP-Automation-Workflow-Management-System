"""S3 connection ORM model for workflow-service."""

from __future__ import annotations

from datetime import datetime

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column


class S3Connection(Base):
    __tablename__ = "s3_connections"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    owner_email: Mapped[str | None] = mapped_column(
        String(255),
        index=True,
        nullable=True,
        default="default@tdf.com",
    )

    connection_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
    )

    bucket_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    region: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="us-east-1",
    )

    access_key_id_encrypted: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    secret_access_key_encrypted: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=True,
    )

    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )
