"""Project ORM model for workflow-service.

Represents a project workspace used to organize workflows and collaborate
with team members.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.models.users import User
    from app.models.workflow import Workflow


class Project(Base):
    """A project workspace to organize workflows and collaborate."""

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("user_id", "project_name", "version_name", name="uq_projects_user_name_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    project_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    version_name: Mapped[str] = mapped_column(String(100), nullable=False, default="v1.0")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    project_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="ACTIVE")

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped[User | None] = relationship(
        "User",
        foreign_keys=[user_id],
        lazy="selectin",
    )

    workflows: Mapped[list[Workflow]] = relationship(
        "Workflow",
        back_populates="project",
        lazy="selectin",
    )

    @property
    def workflow_count(self) -> int:
        """Return the number of workflows linked to this project."""
        try:
            return len(self.workflows) if self.workflows is not None else 0
        except Exception:
            return 0

    @property
    def project_owner(self) -> str | None:
        """Alias for created_by matching frontend UI label 'Project Owner'."""
        if self.user is not None and getattr(self.user, "full_name", None):
            return self.user.full_name
        return self.created_by

    @property
    def total_workflows(self) -> int:
        """Alias for workflow_count matching frontend UI label 'Total Workflows'."""
        return self.workflow_count
