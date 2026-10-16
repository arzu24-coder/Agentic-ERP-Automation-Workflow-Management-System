"""Database connection ORM model for workflow-service.

A ``DbConnection`` row stores the credentials a ``db_connection`` workflow
node verified, so downstream ``db_*`` activities can reuse them by
``connection_id``. The password is stored Fernet-encrypted and never
returned by any activity output.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

# Portable JSON type: JSONB on PostgreSQL, plain JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class DbConnection(Base):
    __tablename__ = "db_connections"
    __table_args__ = (
        UniqueConstraint(
            "owner_email",
            "connection_name",
            "db_type",
            "host",
            "database",
            name="uq_db_connections_identity",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    owner_email: Mapped[str | None] = mapped_column(
        String(255),
        index=True,
        nullable=True,
        default="default@tdf.com",
    )

    connection_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    db_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="postgresql",
    )

    host: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    port: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=5432,
    )

    database: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    username: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    password_encrypted: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    ssl_mode: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
    )

    options: Mapped[dict[str, Any] | None] = mapped_column(
        JSONType,
        nullable=True,
        default=None,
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
