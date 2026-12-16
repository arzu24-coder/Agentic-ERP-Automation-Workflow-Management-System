"""Workflow schedule ORM model for workflow-service.

Tracks advanced scheduled workflows executed by Temporal's Schedule API.
Supports ONCE and RECURRING schedules with calendar date ranges,
weekday selections, multiple time slots, retry policies, and email notifications.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from docforensic_common.db.base import Base
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

JSONType = JSON().with_variant(JSONB(), "postgresql")


class WorkflowSchedule(Base):
    """An advanced alarm-based / recurring schedule for a workflow."""

    __tablename__ = "workflow_schedules"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    schedule_name: Mapped[str] = mapped_column(String(255), nullable=False)
    workflow_id: Mapped[int] = mapped_column(
        ForeignKey("phase3_workflows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workflow_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    schedule_type: Mapped[str] = mapped_column(String(50), nullable=False)  # ONCE, RECURRING
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    no_end_date: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    selected_days: Mapped[list[str] | None] = mapped_column(JSONType, nullable=True)  # ["MONDAY", "WEDNESDAY", ...]
    time_slots: Mapped[list[str]] = mapped_column(JSONType, nullable=False)  # ["09:00", "18:00"]
    timezone: Mapped[str] = mapped_column(String(100), nullable=False, default="Asia/Kolkata")

    # Retry configuration
    automatic_retry: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)

    # Notification configuration
    notification_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notify_on_success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notify_on_failure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    input_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="ACTIVE")  # ACTIVE, PAUSED, COMPLETED, CANCELLED
    temporal_schedule_id: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)

    last_execution_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_execution_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    workflow = relationship("Workflow", backref="schedules", lazy="selectin")
    executions = relationship("WorkflowExecution", back_populates="schedule", lazy="selectin")
