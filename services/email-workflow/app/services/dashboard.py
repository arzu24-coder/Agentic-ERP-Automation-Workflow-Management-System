"""Business logic for dashboard summary counts."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import InternalServerErrorException

from app.config import logger
from app.models.agentic_workflow import AgenticWorkflow
from app.models.project import Project
from app.models.users import User
from app.schemas.dashboard import DashboardCountsOut


async def get_dashboard_counts(db: AsyncSession) -> DashboardCountsOut:
    """Return total workflows, projects, users and active (unpublished) projects."""
    try:
        stmt = select(
            select(func.count(AgenticWorkflow.id)).scalar_subquery().label("total_workflows"),
            select(func.count(Project.id)).scalar_subquery().label("total_projects"),
            select(func.count(User.id)).scalar_subquery().label("total_users"),
            # A project moves from ACTIVE to PUBLISHED when its main workflow is published.
            select(func.count(Project.id))
            .where(Project.status == "ACTIVE")
            .scalar_subquery()
            .label("total_active_projects"),
        )
        row = (await db.execute(stmt)).one()
    except SQLAlchemyError:
        logger.exception("Database error while retrieving dashboard counts")
        raise InternalServerErrorException(
            message="Unable to retrieve dashboard counts",
            detail="An error occurred while calculating dashboard counts.",
        )

    return DashboardCountsOut(
        total_workflows=row.total_workflows or 0,
        total_projects=row.total_projects or 0,
        total_users=row.total_users or 0,
        total_active_projects=row.total_active_projects or 0,
    )
