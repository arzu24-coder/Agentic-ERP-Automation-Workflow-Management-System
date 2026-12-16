"""Pydantic schemas for dashboard summary counts."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DashboardCountsOut(BaseModel):
    """Summary counts shown on the dashboard."""

    total_workflows: int = Field(0, description="Total number of workflows")
    total_projects: int = Field(0, description="Total number of projects")
    total_users: int = Field(0, description="Total number of users")
    total_active_projects: int = Field(
        0, description="Projects with status ACTIVE (not yet published)"
    )
