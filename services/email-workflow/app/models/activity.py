"""Activity catalog ORM model for workflow-service.

An ``Activity`` row is a generic, reusable definition of something a
dynamic workflow node can execute (e.g. ``invoice_extraction``,
``email_send``). The actual execution logic lives in the code-level
Activity Registry (``app/services/registry.py``) — this table is the
catalog used by the UI/API to discover what is available and to store
JSON-schema metadata for each activity's input/output/config shape.
Workflow activity catalog ORM model for workflow-service."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from docforensic_common.db.base import Base
from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

# Portable JSON type: JSONB on PostgreSQL, plain JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class WorkflowActivity(Base):
    """A catalog entry describing an activity type usable in workflow JSON."""

    __tablename__ = "workflow_activities"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    activity_key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    activity_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0")
    executor_type: Mapped[str] = mapped_column(String(50), nullable=False, default="temporal")

    input_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    output_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    config_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )






class Activity(Base):
    """A workflow activity with its associated GET and POST URLs."""

    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    activity_name: Mapped[str] = mapped_column(String(255), nullable=False)
    get_url: Mapped[str] = mapped_column(Text, nullable=False)
    post_url: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[list | None] = mapped_column(JSON, nullable=True)


