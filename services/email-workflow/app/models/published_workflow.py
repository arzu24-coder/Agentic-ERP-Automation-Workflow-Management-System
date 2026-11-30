"""PublishedWorkflow ORM model.

Stores both working drafts (status='DRAFT') and immutable published versions (status='PUBLISHED').
Also holds the Project Manager's Master Main Workflow pipeline.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, TYPE_CHECKING

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

if TYPE_CHECKING:
    from app.models.project import Project

JSONType = JSON().with_variant(JSONB(), "postgresql")


class PublishedWorkflow(Base):
    """Workflow canvas definition storing draft snapshots and immutable published versions."""

    __tablename__ = "published_workflows"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )
    workflow_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    referenced_workflows: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="DRAFT", index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="v1.0.0")

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    release_comments: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    project: Mapped[Project] = relationship("Project", foreign_keys=[project_id], lazy="selectin")
