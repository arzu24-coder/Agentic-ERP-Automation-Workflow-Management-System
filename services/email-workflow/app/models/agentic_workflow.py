"""AgenticWorkflow ORM model.

Stores team member workflows created and assigned by the Project Manager.
Notice: Does NOT store workflow_json here; all canvas graphs (drafts & published)
are versioned and stored in published_workflows table.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.published_workflow import PublishedWorkflow
    from app.models.users import User


class AgenticWorkflow(Base):
    """A workflow workspace item created under a project and assigned to a team member."""

    __tablename__ = "agentic_workflows"
    __table_args__ = (
        UniqueConstraint("project_id", "workflow_name", name="uq_agentic_workflows_project_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    assigned_to: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="DRAFT")
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="v1.0.0")

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    project: Mapped[Project] = relationship("Project", foreign_keys=[project_id], lazy="selectin")
    assigned_user: Mapped[User] = relationship("User", foreign_keys=[assigned_to], lazy="selectin")
