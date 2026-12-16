"""AgenticWorkflow ORM model.

Stores team member workflows created and assigned by the Project Manager.
Stores the active working canvas in workflow_json (nullable initially).
When published, immutable version snapshots are archived in published_workflows.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, TYPE_CHECKING

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.users import User

JSONType = JSON().with_variant(JSONB(), "postgresql")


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
    # Nullable: workflows imported from another project's published version are unassigned.
    assigned_to: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    workflow_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True, default=None)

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
    assigned_user: Mapped[User | None] = relationship("User", foreign_keys=[assigned_to], lazy="selectin")
