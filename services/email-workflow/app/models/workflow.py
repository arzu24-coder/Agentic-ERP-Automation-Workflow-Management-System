"""Workflow ORM model for workflow-service.

Deliberately generic: a workflow is just a name + an arbitrary
``workflow_json`` graph (nodes/edges). It must NOT depend on any specific
activity (e.g. email) — node-level configuration (such as an email
connection id) lives inside ``workflow_json`` itself.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from docforensic_common.db.base import Base
from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

JSONType = JSON().with_variant(JSONB(), "postgresql")


class Workflow(Base):
    """A named, ownable, generic workflow definition."""

    __tablename__ = "phase3_workflows"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    
    workflow_name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="DRAFT")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
