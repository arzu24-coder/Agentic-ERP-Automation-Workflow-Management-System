
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.auth.jwt import get_password_hash

from app.models.users import User
from app.schemas.users import UserCreate


async def create_user(
    db: AsyncSession,
    payload: UserCreate,
) -> User:

    # Check whether email already exists
    result = await db.execute(
        select(User).where(User.email == payload.email)
    )

    existing_user = result.scalar_one_or_none()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User with this email already exists",
        )

    # Hash password
    hashed_password = get_password_hash(payload.password)

    # Create user object
    user = User(
        full_name=payload.full_name,
        email=payload.email,
        password=hashed_password,
        is_active=True,
    )

    try:
        db.add(user)

        await db.commit()
        await db.refresh(user)

        return user

    except IntegrityError:
        await db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User with this email already exists",
        )

async def get_all_users(
    db: AsyncSession,
):
    result = await db.execute(
        select(User).order_by(User.id)
    )

    return result.scalars().all()


async def get_user_by_id(
    db: AsyncSession,
    user_id: int,
):
    result = await db.execute(
        select(User).where(User.id == user_id)
    )

    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with ID {user_id} not found",
        )

    return user