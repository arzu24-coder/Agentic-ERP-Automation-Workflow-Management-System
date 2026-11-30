"""Published API routes for workflow-service.

Provides dedicated endpoints for viewing and copying published workflow configurations:
- GET /published-api/projects/{project_id}
- GET /published-api/{project_id}
- GET /published-api/projects/{project_id}/workflows

Returns the exact format matching the frontend 'Published API' modal.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.agentic_workflow import ProjectPublishedApiResponse
from app.services import agentic_workflow as agentic_service

router = APIRouter(tags=["Published API"])


@router.get(
    "/projects/{project_id}",
    response_model=ProjectPublishedApiResponse,
    summary="View Published API for project",
)
async def get_published_api_details(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> ProjectPublishedApiResponse:
    return await agentic_service.get_project_published_api_details(db, project_id)
