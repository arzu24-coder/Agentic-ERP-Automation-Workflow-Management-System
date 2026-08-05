"""Activity ORM model for workflow-service.

Corresponds to the table created directly in PostgreSQL:

    CREATE TABLE activities (
        id              SERIAL PRIMARY KEY,
        activity_name   VARCHAR(255) NOT NULL,
        get_url         TEXT NOT NULL,
        post_url        TEXT NOT NULL
    );
"""

from __future__ import annotations

from docforensic_common.db.base import Base
from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class Activity(Base):
    """A workflow activity with its associated GET and POST URLs."""

    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    activity_name: Mapped[str] = mapped_column(String(255), nullable=False)
    get_url: Mapped[str] = mapped_column(Text, nullable=False)
    post_url: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[list | None] = mapped_column(JSON, nullable=True)
