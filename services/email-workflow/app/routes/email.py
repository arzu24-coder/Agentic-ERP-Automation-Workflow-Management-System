"""Email workflow routes for workflow-service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.email import EmailConnection
from app.schemas.email import EmailConnectionCreate, EmailConnectionOut

router = APIRouter(tags=["Email Workflow"])


@router.get("/hello")
async def hello_email_workflow() -> dict:
    """GET endpoint returning the email-workflow greeting."""
    return {"message": "Hello Email workflow"}


@router.get("/", response_model=list[EmailConnectionOut])
async def list_email_connections(
    db: AsyncSession = Depends(get_db),
) -> list[EmailConnection]:
    """GET all stored email connections."""
    result = await db.execute(select(EmailConnection).order_by(EmailConnection.id))
    return list(result.scalars().all())


@router.post("/", response_model=EmailConnectionOut, status_code=status.HTTP_201_CREATED)
async def create_email_connection(
    payload: EmailConnectionCreate,
    db: AsyncSession = Depends(get_db),
) -> EmailConnection:
    """POST create a new email connection."""
    connection = EmailConnection(
        owner_email=payload.owner_email,
        connection_name=payload.connection_name,
        email_address=payload.email_address,
        provider=payload.provider,
    )
    db.add(connection)
    await db.commit()
    await db.refresh(connection)
    return connection
