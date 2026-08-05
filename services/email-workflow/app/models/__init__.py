"""Workflow-service ORM models."""

from docforensic_common.db.base import Base

from app.models.activity import Activity
from app.models.email import EmailConnection

__all__ = ["Base", "Activity", "EmailConnection"]
