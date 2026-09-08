"""S3 connection routes for workflow-service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.s3 import S3Connection
from app.schemas.s3 import (
    S3ConnectionCreate,
    S3ConnectionOut,
    S3ConnectionUpdate,
)
from app.security.s3_credentials import (
    decrypt_s3_secret,
    encrypt_s3_secret,
    mask_access_key_id,
)

router = APIRouter(tags=["S3 Connections"])


def _to_out_dto(connection: S3Connection) -> S3ConnectionOut:
    """Format ORM model into safe response schema with masked access key."""
    try:
        raw_access_key = decrypt_s3_secret(connection.access_key_id_encrypted)
    except Exception:
        raw_access_key = ""

    return S3ConnectionOut(
        id=connection.id,
        bucket_name=connection.bucket_name,
        region=connection.region,
        access_key_id_masked=mask_access_key_id(raw_access_key),
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


@router.get("/", response_model=list[S3ConnectionOut])
async def list_s3_connections(
    db: AsyncSession = Depends(get_db),
) -> list[S3ConnectionOut]:
    """List all stored S3 connections."""
    result = await db.execute(select(S3Connection).order_by(S3Connection.id))
    connections = result.scalars().all()
    return [_to_out_dto(c) for c in connections]


@router.get("/{connection_id}", response_model=S3ConnectionOut)
async def get_s3_connection(
    connection_id: int,
    db: AsyncSession = Depends(get_db),
) -> S3ConnectionOut:
    """Get a single S3 connection by ID."""
    connection = await db.get(S3Connection, connection_id)
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"S3 connection {connection_id} not found",
        )
    return _to_out_dto(connection)


@router.post(
    "/",
    response_model=S3ConnectionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_s3_connection(
    payload: S3ConnectionCreate,
    db: AsyncSession = Depends(get_db),
) -> S3ConnectionOut:
    """Create a new S3 connection with encrypted credentials."""
    clean_access_key = payload.access_key_id.strip()
    clean_secret_key = payload.secret_access_key.strip()

    connection = S3Connection(
        # owner_email="default@tdf.com",
        # connection_name=payload.bucket_name,
        bucket_name=payload.bucket_name,
        region=payload.region,
        access_key_id_encrypted=encrypt_s3_secret(clean_access_key),
        secret_access_key_encrypted=encrypt_s3_secret(clean_secret_key),
    )

    db.add(connection)
    await db.commit()
    await db.refresh(connection)

    return _to_out_dto(connection)


@router.put("/{connection_id}", response_model=S3ConnectionOut)
async def update_s3_connection(
    connection_id: int,
    payload: S3ConnectionUpdate,
    db: AsyncSession = Depends(get_db),
) -> S3ConnectionOut:
    """Update an existing S3 connection."""
    connection = await db.get(S3Connection, connection_id)
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"S3 connection {connection_id} not found",
        )

    if payload.bucket_name is not None:
        connection.bucket_name = payload.bucket_name
        connection.connection_name = payload.bucket_name
    if payload.region is not None:
        connection.region = payload.region
    if payload.access_key_id is not None:
        connection.access_key_id_encrypted = encrypt_s3_secret(payload.access_key_id.strip())
    if payload.secret_access_key is not None:
        connection.secret_access_key_encrypted = encrypt_s3_secret(payload.secret_access_key.strip())

    await db.commit()
    await db.refresh(connection)
    return _to_out_dto(connection)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_s3_connection(
    connection_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete an S3 connection by ID."""
    connection = await db.get(S3Connection, connection_id)
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"S3 connection {connection_id} not found",
        )
    await db.delete(connection)
    await db.commit()
