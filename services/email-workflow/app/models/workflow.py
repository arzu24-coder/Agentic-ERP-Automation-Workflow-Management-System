"""Workflow ORM model for workflow-service."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class Workflow(Base):
    """A named, ownable workflow definition."""

    __tablename__ = "workflows"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    workflow_name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    email_connection_id: Mapped[int] = mapped_column(
        ForeignKey("email_connections.id"), nullable=False
    )
    workflow_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="INACTIVE")

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )