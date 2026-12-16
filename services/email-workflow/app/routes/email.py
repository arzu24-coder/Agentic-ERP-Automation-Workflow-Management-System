"""Email workflow routes for workflow-service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.security import encrypt

from app.clients.email_sender import verify_smtp
from app.connectors.email.base import EmailConnectorError
from app.db.session import get_db
from app.models.email import EmailConnection
from app.schemas.email import EmailConnectionCreate, EmailConnectionOut, VerifyResult
from app.services.email_receives import get_connector

router = APIRouter(tags=["Email Workflow"])


async def verify_connection(connection: EmailConnection) -> VerifyResult:
    """Check that IMAP and SMTP both accept the connection's credentials.

    The connection's ``app_password`` must already be encrypted (the connectors
    decrypt it internally).
    """
    try:
        imap_ok, imap_err = await get_connector(connection.provider or "", connection).verify_login()
    except EmailConnectorError as exc:
        imap_ok, imap_err = False, str(exc)

    smtp_ok, smtp_err = await verify_smtp(connection)
    return VerifyResult(imap_ok=imap_ok, smtp_ok=smtp_ok, error=imap_err or smtp_err)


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
    """POST create a new email connection.

    When an ``app_password`` is supplied it is verified against the provider's
    IMAP + SMTP servers first; only on success is the connection stored (with the
    password encrypted at rest). A bad credential returns ``400`` and saves nothing.
    """
    connection = EmailConnection(
        owner_email=payload.owner_email,
        connection_name=payload.connection_name,
        email_address=payload.email_address,
        provider=payload.provider,
        app_password=encrypt(payload.app_password) if payload.app_password else None,
    )

    if connection.app_password:
        result = await verify_connection(connection)
        if not (result.imap_ok and result.smtp_ok):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Email login failed: {result.error}",
            )

    db.add(connection)
    await db.commit()
    await db.refresh(connection)
    return connection


@router.post("/{connection_id}/verify", response_model=VerifyResult)
async def verify_email_connection(
    connection_id: int,
    db: AsyncSession = Depends(get_db),
) -> VerifyResult:
    """POST re-check an existing connection's IMAP + SMTP login."""
    connection = await db.get(EmailConnection, connection_id)
    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email connection {connection_id!r} not found",
        )
    if not connection.app_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection has no stored app_password to verify",
        )
    return await verify_connection(connection)
