"""Execution-tracking ORM models for workflow-service.

``WorkflowExecution`` tracks one Temporal ``DynamicWorkflow`` run.
``ActivityExecution`` tracks one node within that run so the UI can show
per-activity status (e.g. "Invoice Extraction COMPLETED", "Send Email
FAILED").
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

JSONType = JSON().with_variant(JSONB(), "postgresql")


class WorkflowExecution(Base):
    """One durable Temporal run of a workflow's ``DynamicWorkflow``."""

    __tablename__ = "workflow_executions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    execution_key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    workflow_id: Mapped[int | None] = mapped_column(ForeignKey("phase3_workflows.id"), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    published_workflow_id: Mapped[int | None] = mapped_column(
        ForeignKey("published_workflows.id", ondelete="SET NULL"), nullable=True, index=True
    )
    published_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    workflow_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schedule_id: Mapped[int | None] = mapped_column(
        ForeignKey("workflow_schedules.id", ondelete="SET NULL"), nullable=True, index=True
    )

    temporal_workflow_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    temporal_run_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING")
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    schedule = relationship("WorkflowSchedule", back_populates="executions", lazy="selectin")


class ActivityExecution(Base):
    """One node's execution within a ``WorkflowExecution``."""

    __tablename__ = "activity_executions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    execution_id: Mapped[int] = mapped_column(
        ForeignKey("workflow_executions.id"), nullable=False, index=True
    )
    node_id: Mapped[str] = mapped_column(String(100), nullable=False)
    activity_key: Mapped[str] = mapped_column(String(100), nullable=False)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING")
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
