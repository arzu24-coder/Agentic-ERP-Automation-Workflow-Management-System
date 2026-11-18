"""Project ORM model for workflow-service.

Represents a project workspace used to organize workflows and collaborate
with team members.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.models.workflow import Workflow


class Project(Base):
    """A project workspace to organize workflows and collaborate."""

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("project_name", "version_name", name="uq_projects_name_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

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
